"""Temporary IK between World Transform empties. The root, the end and a pole are empties you brush; the joints in
between follow a hidden temporary armature solved by Blender's own IK, built as CloudRig builds its IK: every frame
the IK bones start from the original shape (keyed, lengths in their scale Y), so nothing moves until root, end or
pole move. Each middle joint's empty follows a bone keyed to it (its own keys stay as they were: removing the IK
gives them back). One link per chain (kind 'IK'): its empty is the armature, its target the pole."""
import math
from itertools import pairwise
from typing import NamedTuple

import bpy
from mathutils import Matrix, Vector

from .. import pose_keeper
from ..properties import display_size, file_settings
from .fk import follows, frames_for, loop_text, planned_empties, stand_ins
from .setup import (
    aimed,
    collection,
    constraints_toward,
    link_of,
    remove_constraints,
    sample,
    switch_name,
)

TOO_CLOSE = "two neighboring joints are on the same place on some frame: no bone between them"
POLE_ANGLES = (0.0, 1.5707963, -1.5707963, 3.1415927)


# ---- reading chains

def ik_links():
    links = [link for link in file_settings().space_switch_links if link.kind == 'IK' and link.empty and link.target]
    return links


def joint_followers(arm):
    """[(bone name, object)] of the objects that follow a bone of the armature."""
    for obj in bpy.context.scene.objects:
        for c in obj.constraints:
            if getattr(c, "target", None) == arm:
                yield c.subtarget, obj


def chain_empties(link):
    """[root, middle joints in order, end] of an IK link's chain (read from the armature's constraints)."""
    arm = link.empty
    root = next((c.target for c in arm.constraints if c.type == 'COPY_LOCATION'), None)
    end = next((c.target for b in arm.pose.bones for c in b.constraints if c.type == 'IK'), None)

    def joint_number(found):
        return int(found[0][1:])  # "J3" -> 3

    middles = [obj for _, obj in sorted(joint_followers(arm), key=joint_number)]
    return [o for o in (root, *middles, end) if o]


def chain_of(empty):
    """The IK link whose chain holds this empty, or None."""
    found = next((link for link in ik_links() if empty in chain_empties(link)), None)
    return found


# ---- the geometry of the bend and the pole

def offset(point, start, axis):
    """What of point - start is across the unit axis (Vector.project would divide by the axis length again)."""
    v = point - start
    return v - axis * v.dot(axis)


class Bend(NamedTuple):
    """The chain's bend on one frame."""
    root: Vector
    axis: Vector  # root -> end, unit
    length: float  # root -> end
    toward: Vector  # unit, across the axis: the side the chain bulges to


def chain_bulge(p, axis):
    """The joint offset from the root-end line that is largest."""
    offsets = (offset(m, p[0], axis) for m in p[1:-1])
    return max(offsets, key=lambda v: v.length)


def bends(points, span, side):
    """{frame: Bend}: the bend direction is the chain's bulge off the root-end line; on a frame where the chain is
    straight it is kept from the frame before (at first: `side`)."""
    found, last = {}, Vector(side)
    for f in span:
        p = points[f]
        axis = (p[-1] - p[0]).normalized()
        bulge = chain_bulge(p, axis)
        reach = sum((b - a).length for a, b in pairwise(p))
        last = bulge.normalized() if bulge.length > 1e-4 * reach else last
        toward = offset(last, Vector(), axis)
        toward = toward.normalized() if toward.length > 1e-8 else axis.orthogonal().normalized()
        found[f] = Bend(p[0], axis, (p[-1] - p[0]).length, toward)
    return found


def pole_points(points, span, released, frame):
    """{frame: pole}. The pole can only be on the chain's bend side, in the plane of its bend (anywhere else the IK
    would turn the chain at once): on `frame` it is the place there nearest to `released` (where the drag let go), at
    least the longest segment away from the root-end line; on every other frame it keeps that place relative to the
    chain (along the root-end line in proportion, off it at the same distance). Where the chain is straight on
    `frame`, the release decides the bend side."""
    p = points[frame]
    side = offset(released - p[len(p) // 2], Vector(), (p[-1] - p[0]).normalized())
    bend = bends(points, span, side)
    now = bend[frame]
    along = (released - now.root).dot(now.axis) / now.length if now.length > 1e-9 else 0.0
    longest = max((b - a).length for a, b in pairwise(p))
    away = max((released - now.root).dot(now.toward), longest)

    def pole_of(b):
        on_line = b.root + b.axis * (along * b.length)
        return on_line + b.toward * away

    poles = {f: pole_of(b) for f, b in bend.items()}
    return poles


# ---- building

def add_ik_bones(bones, rest, side):
    """N connected bones B1.. along `rest`, Z toward `side`."""
    for i in range(1, len(rest)):
        b = bones.new(f"B{i}")
        b.head, b.tail = rest[i - 1], rest[i]
        b.align_roll(side)
        b.inherit_scale = 'NONE'  # each keeps its own length (scale Y)
        if i > 1:
            b.parent, b.use_connect = bones[f"B{i - 1}"], True


def add_joint_bones(bones, rest):
    """One J bone per middle joint on B(i)."""
    for i in range(1, len(rest) - 1):
        j = bones.new(f"J{i}")
        j.head, j.tail = rest[i], rest[i] + (rest[i] - rest[i - 1]).normalized() * 0.1
        j.parent, j.inherit_scale = bones[f"B{i}"], 'NONE'


def new_armature(scene, name, rest, side):
    arm = bpy.data.objects.new(name, bpy.data.armatures.new(name))
    collection(scene).objects.link(arm)
    active = bpy.context.view_layer.objects.active
    bpy.context.view_layer.objects.active = arm
    bpy.ops.object.mode_set(mode='EDIT')
    add_ik_bones(arm.data.edit_bones, rest, side)
    add_joint_bones(arm.data.edit_bones, rest)
    bpy.ops.object.mode_set(mode='OBJECT')
    bpy.context.view_layer.objects.active = active
    return arm


def keyed_pole(scene, name, points):
    pole = bpy.data.objects.new(name, None)
    pole.empty_display_type, pole.empty_display_size = 'SPHERE', display_size((1.0, 1.0, 1.0))  # a place, no direction
    pole.show_in_front = True
    collection(scene).objects.link(pole)
    for f, p in points.items():
        pole.location = p
        pole.keyframe_insert("location", frame=f)
    return pole


def bone_matrix(head, tail, pole, scale_y):
    """World matrix of a bone from head to tail, Z toward the pole, scaled along Y."""
    y = (tail - head).normalized()
    toward = pole - head
    z = toward - y * toward.dot(y)
    z = z.normalized() if z.length > 1e-8 else y.orthogonal().normalized()
    m = Matrix((y.cross(z), y, z)).transposed().to_4x4() @ Matrix.Diagonal((1.0, scale_y, 1.0, 1.0))
    m.translation = head
    return m


def key_bone(context, pose_bone, world, arm, frame, paths):
    """Give the bone this world matrix and key it."""
    pose_bone.matrix = arm.matrix_world.inverted() @ world
    context.view_layer.update()
    for path in paths:
        pose_bone.keyframe_insert(path, frame=frame)


class Chain(NamedTuple):
    """What is being built: the joint empties' motion, the armature and the pole."""
    empties: list
    worlds: dict  # frame -> world matrix per joint
    points: dict  # frame -> joint location per joint
    span: list  # frames
    poles: dict  # frame -> pole location
    arm: object
    rest: list

    def joints(self):
        return range(1, len(self.empties) - 1)  # the middle ones


def key_rest_shape(context, chain):
    """Every frame the IK starts from the original shape; the J bones hold the middle joints."""
    n = len(chain.empties) - 1
    rest_length = [(chain.rest[i + 1] - chain.rest[i]).length for i in range(n)]
    arm = chain.arm
    for f in chain.span:
        context.scene.frame_set(f)
        p = chain.points[f]
        for i in range(n):
            stretch = (p[i + 1] - p[i]).length / rest_length[i]
            world = bone_matrix(p[i], p[i + 1], chain.poles[f], stretch)
            key_bone(context, arm.pose.bones[f"B{i + 1}"], world, arm, f, ("rotation_quaternion", "scale"))
        for i in chain.joints():
            paths = ("location", "rotation_quaternion", "scale")
            key_bone(context, arm.pose.bones[f"J{i}"], chain.worlds[f][i], arm, f, paths)


def tail_world(arm, i):
    return arm.matrix_world @ arm.pose.bones[f"B{i}"].tail


def set_pole_angle(context, chain, ik):
    """The quarter turn that puts the joints nearest to where they were."""
    probe = chain.span[::max(1, len(chain.span) // 6)]

    def miss(angle):
        ik.pole_angle = angle
        total = 0.0
        for f in probe:
            context.scene.frame_set(f)
            total += sum((tail_world(chain.arm, i) - chain.points[f][i]).length for i in chain.joints())
        return total

    ik.pole_angle = min(POLE_ANGLES, key=miss)


def add_ik_constraint(chain, pole):
    n = len(chain.empties) - 1
    ik = chain.arm.pose.bones[f"B{n}"].constraints.new('IK')
    ik.target, ik.pole_target, ik.chain_count = chain.empties[-1], pole, n
    ik.use_tail, ik.use_stretch = True, False
    return ik


def untwist_pole(context, chain, pole):
    """CloudRig: the twist the solve still gives about the root-end axis, turned back on the pole."""
    for f in chain.span:
        context.scene.frame_set(f)
        p = chain.points[f]
        axis = (p[-1] - p[0]).normalized()
        k = max(chain.joints(), key=lambda i: offset(p[i], p[0], axis).length)  # the joint farthest off the axis
        solved = offset(tail_world(chain.arm, k), p[0], axis)
        wanted = offset(p[k], p[0], axis)
        if solved.length <= 1e-6 or wanted.length <= 1e-6:
            continue
        # atan2, not Vector.angle: its acos in single precision reads small turns as 0
        turn = Matrix.Rotation(math.atan2(axis.dot(solved.cross(wanted)), solved.dot(wanted)), 4, axis)
        pole.location = p[0] + (turn @ (chain.poles[f] - p[0]).to_4d()).to_3d()
        pole.keyframe_insert("location", frame=f)


def follow_joint_bones(chain):
    for i, empty in enumerate(chain.empties[1:-1], 1):
        c = empty.constraints.new('COPY_TRANSFORMS')
        c.target, c.subtarget = chain.arm, f"J{i}"


# ---- making a chain

def has_no_bone(a, b):
    return (b - a).length < 1e-5


def joints_apart(context, objects):
    """Why these objects cannot be an IK chain, read before any empty is made (nothing is changed when the IK is
    refused: an operator that changed data and reports it did nothing confuses Undo), or None."""
    scene, stand = context.scene, stand_ins(objects)
    joints = [stand[o] for o in objects]
    span = frames_for(scene, joints)
    hand = pose_keeper.remember(scene)
    worlds = sample(context, joints, span)
    pose_keeper.put_back(hand)
    close = any(has_no_bone(a.translation, b.translation) for f in span for a, b in pairwise(worlds[f]))
    return TOO_CLOSE if close else None


def ik_loop(objects):
    """The loop an IK over these objects would make, or None: its armature follows the root and the end, the middle
    joints' empties follow the armature, so a root or end that follows a middle joint loops."""
    node, planned = planned_empties(objects)
    armature = "the IK's armature"
    planned[armature] = {node[objects[0]], node[objects[-1]]}
    for o in objects[1:-1]:
        planned.setdefault(node[o], set()).add(armature)
    for o in objects[1:-1]:
        path = follows(armature, node[o], planned, {})
        if path:
            return [node[o], *path]
    return None


def chain_refusal(context, objects):
    """Why these objects cannot be an IK chain (read before anything is made), or None."""
    found = ik_loop(objects)
    why = loop_text(found) if found else joints_apart(context, objects)
    return why


def owner_name(root_empty):
    """The name of the object / bone the root empty carries (the empty's own where it carries none)."""
    link = link_of(root_empty)
    held = aimed(link) if link else []
    return held[0][0].name if held else root_empty.name


def rest_of(points, span):
    """The joint locations of the most bent frame, from its root."""
    def bend(f):
        p = points[f]
        axis = (p[-1] - p[0]).normalized()
        return max(offset(m, p[0], axis).length for m in p[1:-1])

    first = max(span, key=bend)
    return first, [p - points[first][0] for p in points[first]]


def build_chain(context, empties, worlds, points, span, released):
    """The armature, the pole and the constraints; returns (armature, pole)."""
    scene = context.scene
    current = scene.frame_current
    poles = pole_points(points, span, released, min(span, key=lambda f: abs(f - current)))
    first, rest = rest_of(points, span)
    owner = owner_name(empties[0])
    middle = points[first][(len(empties) - 1) // 2]
    arm = new_armature(scene, switch_name('IK', owner), rest, (poles[first] - middle).normalized())
    arm.constraints.new('COPY_LOCATION').target = empties[0]
    pole = keyed_pole(scene, f"IK Pole {owner}", poles)
    chain = Chain(empties, worlds, points, span, poles, arm, rest)
    key_rest_shape(context, chain)
    set_pole_angle(context, chain, add_ik_constraint(chain, pole))
    untwist_pole(context, chain, pole)
    follow_joint_bones(chain)
    arm.hide_select = True
    arm.hide_set(True)
    return arm, pole


def make_chain(context, empties, released):
    """IK over World Transform empties [root, middles.., end]; released: where the drag let go (world, on the current
    frame): the pole goes to the nearest place that changes nothing (pole_points). Returns (link, largest change of
    what is shown) or (None, why)."""
    scene = context.scene
    span = frames_for(scene, empties)
    current = scene.frame_current
    hand = [posed for posed in pose_keeper.remember(scene) if posed[0] not in empties]
    worlds = sample(context, empties, span)
    points = {f: [m.translation.copy() for m in worlds[f]] for f in span}
    if any(has_no_bone(a, b) for f in span for a, b in pairwise(points[f])):
        pose_keeper.put_back(hand)
        return None, TOO_CLOSE
    arm, pole = build_chain(context, empties, worlds, points, span, released)
    link = file_settings().space_switch_links.add()
    link.empty, link.target, link.kind = arm, pole, 'IK'
    after = sample(context, empties, span)
    scene.frame_set(current)
    pose_keeper.put_back(hand)
    moved = max((a.translation - b.translation).length for f in span for a, b in zip(worlds[f], after[f]))
    return link, moved


# ---- removing

def remove_object(obj):
    """Delete an object with its action and, for an armature, its data."""
    action = obj.animation_data and obj.animation_data.action
    data = obj.data if obj.type == 'ARMATURE' else None
    bpy.data.objects.remove(obj)
    if action and not action.users:
        bpy.data.actions.remove(action)
    if data and not data.users:
        bpy.data.armatures.remove(data)


def remove_chain(scene, link):
    """Take an IK chain away without baking: the middle joints' empties go back to their own keys (the motion before
    the IK), the armature, the pole and the link go."""
    arm, pole = link.empty, link.target
    for obj in scene.objects if arm else ():
        remove_constraints(obj, constraints_toward(obj, arm))
    links = file_settings().space_switch_links  # found by its armature: other removals may have moved it
    links.remove(next(i for i, candidate in enumerate(links) if candidate.kind == 'IK' and candidate.empty == arm))
    for obj in (arm, pole):
        if obj:
            remove_object(obj)
