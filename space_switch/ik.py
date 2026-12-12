"""Temporary IK between World Transform empties. The root, the end and a pole are empties you brush; the joints in between
follow a hidden temporary armature solved by Blender's own IK, built as CloudRig builds its IK: every frame the IK bones
start from the original shape (keyed, lengths in their scale Y), so nothing moves until root, end or pole move.
Each middle joint's empty follows a bone keyed to it (its own keys stay as they were: removing the IK gives them back).
One link per chain (kind 'IK'): its empty is the armature, its target the pole."""
import math

import bpy
from mathutils import Matrix, Vector

from ..properties import display_size, file_settings
from .. import pose_keeper
from .fk import follows, loop_text, planned_empties, stand_ins
from .setup import aimed, collection, link_of, sample, scene_frames, switch_name


def ik_links():
    return [link for link in file_settings().space_switch_links if link.kind == 'IK' and link.empty and link.target]


def chain_empties(link):
    """[root, middle joints in order, end] of an IK link's chain (read from the armature's constraints)."""
    arm = link.empty
    root = next((c.target for c in arm.constraints if c.type == 'COPY_LOCATION'), None)
    end = next((c.target for b in arm.pose.bones for c in b.constraints if c.type == 'IK'), None)
    middles = sorted(((c.subtarget, o) for o in bpy.context.scene.objects for c in o.constraints
                      if getattr(c, "target", None) == arm), key=lambda found: int(found[0][1:]))
    return [o for o in (root, *(o for _, o in middles), end) if o]


def chain_of(empty):
    """The IK link whose chain holds this empty, or None."""
    return next((link for link in ik_links() if empty in chain_empties(link)), None)


def key_frames(obj):
    import math
    action = obj.animation_data and obj.animation_data.action
    return range(math.floor(action.frame_range[0]), math.ceil(action.frame_range[1]) + 1) if action else ()


def offset(point, start, axis):
    """The part of point - start that is off the line along axis."""
    v = point - start
    return v - axis * v.dot(axis)


def bends(points, span, side):
    """{frame: (root, root-end axis, root-end distance, bend direction)}: the bend direction is the chain's bulge off
    the root-end line; on a frame where the chain is straight it is kept from the frame before (at first: `side`)."""
    out, last = {}, Vector(side)
    for f in span:
        p = points[f]
        axis = (p[-1] - p[0]).normalized()
        bulge = max((offset(m, p[0], axis) for m in p[1:-1]), key=lambda v: v.length)
        reach = sum((b - a).length for a, b in zip(p, p[1:]))
        last = bulge.normalized() if bulge.length > 1e-4 * reach else last
        toward = offset(last, Vector(), axis)
        toward = toward.normalized() if toward.length > 1e-8 else axis.orthogonal().normalized()
        out[f] = (p[0], axis, (p[-1] - p[0]).length, toward)
    return out


def pole_points(points, span, released, frame):
    """{frame: pole}. The pole can only be on the chain's bend side, in the plane of its bend (anywhere else the IK
    would turn the chain at once): on `frame` it is the place there nearest to `released` (where the drag let go), at
    least the longest segment away from the root-end line; on every other frame it keeps that place relative to the
    chain (along the root-end line in proportion, off it at the same distance). Where the chain is straight on
    `frame`, the release decides the bend side."""
    p = points[frame]
    side = offset(released - p[len(p) // 2], Vector(), (p[-1] - p[0]).normalized())
    bend = bends(points, span, side)
    root, axis, length, toward = bend[frame]
    along = (released - root).dot(axis) / length if length > 1e-9 else 0.0
    away = max((released - root).dot(toward), max((b - a).length for a, b in zip(p, p[1:])))
    return {f: a + u * (along * d) + b * away for f, (a, u, d, b) in bend.items()}


def new_armature(scene, name, rest, side):
    """N connected bones B1.. along `rest` (armature space), Z toward `side`; one J bone per middle joint on B(i)."""
    arm = bpy.data.objects.new(name, bpy.data.armatures.new(name))
    collection(scene).objects.link(arm)
    active = bpy.context.view_layer.objects.active
    bpy.context.view_layer.objects.active = arm
    bpy.ops.object.mode_set(mode='EDIT')
    bones = arm.data.edit_bones
    for i in range(1, len(rest)):
        b = bones.new(f"B{i}")
        b.head, b.tail = rest[i - 1], rest[i]
        b.align_roll(side)
        b.inherit_scale = 'NONE'  # each keeps its own length (scale Y)
        if i > 1:
            b.parent, b.use_connect = bones[f"B{i - 1}"], True
    for i in range(1, len(rest) - 1):
        j = bones.new(f"J{i}")
        j.head, j.tail = rest[i], rest[i] + (rest[i] - rest[i - 1]).normalized() * 0.1
        j.parent, j.inherit_scale = bones[f"B{i}"], 'NONE'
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


def joints_apart(context, objects):
    """Why these objects cannot be an IK chain, read before any empty is made (nothing is changed when the IK is
    refused: an operator that changed data and reports it did nothing confuses Undo), or None."""
    scene, stand = context.scene, stand_ins(objects)
    joints = [stand[o] for o in objects]
    span = sorted({*scene_frames(scene), *(f for o in joints for f in key_frames(o))})
    hand = pose_keeper.remember(scene)
    worlds = sample(context, joints, span)
    pose_keeper.put_back(hand)
    close = any((b.translation - a.translation).length < 1e-5 for f in span for a, b in zip(worlds[f], worlds[f][1:]))
    return "two neighboring joints are on the same place on some frame: no bone between them" if close else None


def ik_loop(objects):
    """The loop an IK over these objects would make, or None: its armature follows the root and the end, the middle
    joints' empties follow the armature, so a root or end that follows a middle joint loops."""
    node, planned = planned_empties(objects)
    armature = "the IK's armature"
    planned[armature] = {node[objects[0]], node[objects[-1]]}
    for o in objects[1:-1]:
        planned.setdefault(node[o], set()).add(armature)
    return next((loop for o in objects[1:-1] if (path := follows(armature, node[o], planned, {}))
                 for loop in [[node[o], *path]]), None)


def chain_refusal(context, objects):
    """Why these objects cannot be an IK chain (read before anything is made), or None."""
    found = ik_loop(objects)
    return loop_text(found) if found else joints_apart(context, objects)


def make_chain(context, empties, released):
    """IK over World Transform empties [root, middles.., end]; released: where the drag let go (world, on the current
    frame): the pole goes to the nearest place that changes nothing (pole_points). Returns (link, largest change of
    what is shown) or (None, why)."""
    scene, n = context.scene, len(empties) - 1
    span = sorted({*scene_frames(scene), *(f for e in empties for f in key_frames(e))})
    current = scene.frame_current
    hand = [posed for posed in pose_keeper.remember(scene) if posed[0] not in empties]
    worlds = sample(context, empties, span)
    points = {f: [m.translation.copy() for m in worlds[f]] for f in span}
    lengths = {f: [(p[i + 1] - p[i]).length for i in range(n)] for f, p in points.items()}
    if min(min(ls) for ls in lengths.values()) < 1e-5:
        pose_keeper.put_back(hand)
        return None, "two neighboring joints are on the same place on some frame: no bone between them"
    poles = pole_points(points, span, released, min(span, key=lambda f: abs(f - current)))

    def bend(f):
        p = points[f]
        return max(offset(m, p[0], (p[-1] - p[0]).normalized()).length for m in p[1:-1])

    first = max(span, key=bend)  # the rest: the most bent frame
    rest = [p - points[first][0] for p in points[first]]
    root = link_of(empties[0])  # the name comes from the root's object / bone
    owner = (aimed(root)[0][0] if root and aimed(root) else empties[0]).name
    arm = new_armature(scene, switch_name('IK', owner), rest, (poles[first] - points[first][n // 2]).normalized())
    follow_root = arm.constraints.new('COPY_LOCATION')
    follow_root.target = empties[0]
    pole = keyed_pole(scene, f"IK Pole {owner}", poles)
    rest_length = [(rest[i + 1] - rest[i]).length for i in range(n)]
    for f in span:  # every frame the IK starts from the original shape; the J bones hold the middle joints
        scene.frame_set(f)
        p = points[f]
        for i in range(n):
            pose_bone = arm.pose.bones[f"B{i + 1}"]
            pose_bone.matrix = arm.matrix_world.inverted() @ bone_matrix(p[i], p[i + 1], poles[f],
                                                                         lengths[f][i] / rest_length[i])
            context.view_layer.update()
            for path in ("rotation_quaternion", "scale"):
                pose_bone.keyframe_insert(path, frame=f)
        for i in range(1, n):
            jb = arm.pose.bones[f"J{i}"]
            jb.matrix = arm.matrix_world.inverted() @ worlds[f][i]
            context.view_layer.update()
            for path in ("location", "rotation_quaternion", "scale"):
                jb.keyframe_insert(path, frame=f)
    ik = arm.pose.bones[f"B{n}"].constraints.new('IK')
    ik.target, ik.pole_target, ik.chain_count, ik.use_tail, ik.use_stretch = empties[-1], pole, n, True, False
    probe = span[::max(1, len(span) // 6)]

    def miss(angle):
        ik.pole_angle = angle
        total = 0.0
        for f in probe:
            scene.frame_set(f)
            total += sum(((arm.matrix_world @ arm.pose.bones[f"B{i}"].tail) - points[f][i]).length for i in range(1, n))
        return total

    ik.pole_angle = min((0.0, 1.5707963, -1.5707963, 3.1415927), key=miss)
    for f in span:  # CloudRig: the twist the solve still gives about the root-end axis, turned back on the pole
        scene.frame_set(f)
        p = points[f]
        axis = (p[-1] - p[0]).normalized()
        k = max(range(1, n), key=lambda i: offset(p[i], p[0], axis).length)  # the joint farthest off the axis
        solved = offset(arm.matrix_world @ arm.pose.bones[f"B{k}"].tail, p[0], axis)
        wanted = offset(p[k], p[0], axis)
        if solved.length > 1e-6 and wanted.length > 1e-6:
            # atan2, not Vector.angle: its acos in single precision reads small turns as 0
            turn = Matrix.Rotation(math.atan2(axis.dot(solved.cross(wanted)), solved.dot(wanted)), 4, axis)
            pole.location = p[0] + (turn @ (poles[f] - p[0]).to_4d()).to_3d()
            pole.keyframe_insert("location", frame=f)
    for i, e in enumerate(empties[1:-1], 1):
        c = e.constraints.new('COPY_TRANSFORMS')
        c.target, c.subtarget = arm, f"J{i}"
    arm.hide_select = True
    arm.hide_set(True)
    link = file_settings().space_switch_links.add()
    link.empty, link.target, link.kind = arm, pole, 'IK'
    after = sample(context, empties, span)
    scene.frame_set(current)
    pose_keeper.put_back(hand)
    moved = max((a.translation - b.translation).length for f in span for a, b in zip(worlds[f], after[f]))
    return link, moved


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
    for o in scene.objects:
        for c in [c for c in o.constraints if arm and getattr(c, "target", None) == arm]:
            o.constraints.remove(c)
    links = file_settings().space_switch_links  # found by its armature: other removals may have moved it
    links.remove(next(i for i, candidate in enumerate(links) if candidate.kind == 'IK' and candidate.empty == arm))
    for obj in (arm, pole):
        if obj:
            remove_object(obj)
