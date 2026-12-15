"""Bake Back: key what the Space Switches give (Aim: rotation, World Location: location, World Transform: both and
scale) on every frame, then remove their constraints and empties."""
import math
from typing import ClassVar, NamedTuple

import bpy
from mathutils import Matrix, Vector

from .. import pose_keeper
from ..properties import file_settings
from .ik import remove_chain
from .kinds import kind_of, unexpected
from .setup import (
    COLLECTION,
    aimed,
    cannot_key,
    depth,
    has_shear,
    holders,
    key_frames,
    link_of,
    matrix_pairs,
    own_constraints,
    owner_of,
    remove_constraints,
    rotation_path,
    sample,
    scene_frames,
    set_rotation,
    world_matrix,
    worst_change,
    worst_move,
)

# rotation_path -> the value that turns nothing
NO_ROTATION = {'rotation_quaternion': (1, 0, 0, 0), 'rotation_axis_angle': (0, 0, 1, 0)}


# ---- from a world matrix back to channels
# Not bpy_extras.anim_utils.bake_action (Object > Animation > Bake Action): keeping the parent, it works out an
# object's channels from parent⁻¹ × world only, so one with a parent inverse, delta transforms or a bone parent moves.

def baked_paths(target, parts):
    """The channels to key; a connected bone has no location of its own."""
    connected = isinstance(target, bpy.types.PoseBone) and target.bone.use_connect
    paths = (('rotation', rotation_path(target)), ('location', None if connected else "location"), ('scale', "scale"))
    return [p for part, p in paths if part in parts and p]


def parent_space(obj):
    """What turns the object's own values into world space: everything above its basis. Read with a neutral
    location and scale: its own are about to be overwritten, a huge one costs float32 precision and a zero scale
    cannot be inverted."""
    location, scale = obj.location.copy(), obj.scale.copy()
    obj.location = (0.0, 0.0, 0.0)
    obj.scale = [math.copysign(1.0, s) for s in scale]  # set_scale() keeps the signs
    bpy.context.view_layer.update()
    space = obj.matrix_world @ obj.matrix_basis.inverted_safe()
    obj.location, obj.scale = location, scale
    return space


def basis_for(target, wanted):
    """The matrix_basis that gives world matrix `wanted` under the current parents."""
    if isinstance(target, bpy.types.PoseBone):
        obj = target.id_data
        local = obj.convert_space(pose_bone=target, matrix=obj.matrix_world.inverted() @ wanted,
                                  from_space='POSE', to_space='LOCAL')
        return local
    basis = parent_space(target).inverted() @ wanted
    return basis


def delta_rotation(target):
    """An object's delta rotation as a matrix (Blender applies it before the rotation property, whatever the rotation
    mode; a bone has none): the basis with the rotation set to nothing, without the scale."""
    if isinstance(target, bpy.types.PoseBone):
        return Matrix.Identity(3)
    path = rotation_path(target)
    saved = getattr(target, path)
    saved = saved.copy() if hasattr(saved, "copy") else tuple(saved)
    setattr(target, path, NO_ROTATION.get(path, (0, 0, 0)))
    held = target.matrix_basis.to_3x3() @ Matrix.Diagonal(total_scale(target)).inverted_safe()
    setattr(target, path, saved)
    return held


def total_scale(target):
    """The scale a basis matrix carries: the scale property (times the delta scale for an object)."""
    if isinstance(target, bpy.types.PoseBone):
        return Vector(target.scale)
    scale = Vector(s * d for s, d in zip(target.scale, target.delta_scale))
    return scale


def without_delta(scale, delta):
    return scale / delta if delta else scale


def set_scale(target, basis):
    """Write the scale a basis matrix holds, keeping the signs of the target's own."""
    signs = enumerate(total_scale(target))
    scale = [math.copysign(basis.col[i].to_3d().length, s) for i, s in signs]
    if not isinstance(target, bpy.types.PoseBone):
        scale = list(map(without_delta, scale, target.delta_scale))
    target.scale = scale


def local_rotation(target, basis):
    """The rotation (a quaternion) a basis matrix holds: with the target's own scale taken out (a negative one too,
    which would mirror a rotation read straight from the matrix) and an object's delta rotation."""
    rotation = basis.to_3x3() @ Matrix.Diagonal(total_scale(target)).inverted_safe()
    turn = (delta_rotation(target).inverted_safe() @ rotation).to_quaternion()
    return turn


def aimed_rotation(target, wanted, basis, axis):
    """The rotation (a quaternion for the target's basis) that points the target's local `axis` (index, sign) where the
    aimed world matrix `wanted` points it. With shear no location / rotation / scale can give `wanted` itself: the aimed
    axis stays exact and the other two are what a rotation can express (the shear is what is left over)."""
    index, sign = axis
    direction = wanted.to_3x3().col[index] * sign
    if isinstance(target, bpy.types.PoseBone):  # in armature space
        direction = target.id_data.matrix_world.to_3x3().inverted_safe() @ direction
        pose = target.matrix
    else:
        pose = target.matrix_world
    frame = pose.to_3x3() @ target.matrix_basis.to_3x3().inverted_safe()  # what the basis acts in (parent, rest)
    local = (frame.inverted_safe() @ direction).normalized()
    start = local_rotation(target, basis)
    unit = Vector()
    unit[index] = sign
    return (start @ unit).rotation_difference(local) @ start


def aim_angle(a, b, axis):
    """Degrees between the aimed axis (index, sign) of two matrices."""
    index, sign = axis
    first, second = (m.to_3x3().col[index] * sign for m in (a, b))
    return math.degrees(first.angle(second, 0.0))


def worst_aim(wanted, after, targets, axes):
    """Largest angle in degrees between the aimed axis of the aimed world matrices and of the baked ones (None: no
    Aim)."""
    aiming = [(i, axes[t]) for i, t in enumerate(targets) if t in axes]
    angles = (aim_angle(wanted[f][i], after[f][i], axis) for f in wanted for i, axis in aiming)
    return max(angles, default=None)


# ---- removing what was baked

def aims_at(holder, empty):
    is_aimed = any(getattr(c, "target", None) == empty for c in holder.constraints)
    return is_aimed


def remove_empty_collections():
    for c in [c for c in bpy.data.collections if c.name.startswith(COLLECTION) and not c.objects]:
        bpy.data.collections.remove(c)  # also when the empty was already out of it (deleted from the scene)


def remove_empty(scene, empty):
    """Delete the aim empty, its action, empty Space Switching collections; returns who else was still aiming at it."""
    users = [obj.name for obj in scene.objects if any(aims_at(holder, empty) for holder in holders(obj))]
    action = empty.animation_data and empty.animation_data.action
    bpy.data.objects.remove(empty)
    if action and not action.users:
        bpy.data.actions.remove(action)
    remove_empty_collections()
    return users


def drop_stale():
    """Forget links whose empty or target was deleted."""
    links = file_settings().space_switch_links
    for i in reversed(range(len(links))):
        if not (links[i].empty and links[i].target):
            links.remove(i)


def all_links():
    """Every Space Switch of the scene that still has its empty and target: Bake Back takes them all in one go: that
    gives what is shown whatever is stacked or linked."""
    links = [link for link in file_settings().space_switch_links if link.empty and link.target]
    return links


# ---- Bake Back

class Result(NamedTuple):
    names: list  # objects baked on
    count: int  # targets baked
    turned: float  # worst axis angle difference, degrees
    moved: float  # worst location difference
    aimed: object  # worst difference of the aimed axis, degrees (None: no Aim)
    warnings: list


def skipped_text(holder, why):
    return f"{holder.name}: not only a Space Switch's constraints ({why}), skipped"


def only_expected(link, held):
    usable = held and not any(unexpected(link, constraints) for _, constraints in held)
    return usable


def readable_links(links):
    """([(link, held)] that can be baked, warnings about the constraints that are not only ours)."""
    checked = [(link, aimed(link)) for link in links]
    reasons = ((holder, unexpected(link, constraints)) for link, held in checked for holder, constraints in held)
    warnings = [skipped_text(holder, why) for holder, why in reasons if why]
    good = [(link, held) for link, held in checked if only_expected(link, held)]
    return good, warnings


def what_they_give(good):
    """(target -> what its Space Switches give ('rotation' / 'location' / 'scale'), target -> aimed axis)."""
    parts, axes = {}, {}
    for link, held in good:
        kind = kind_of(link)
        for holder, constraints in held:
            parts.setdefault(holder, set()).update(kind.parts)
            axis = kind.axis(constraints)
            if axis:
                axes[holder] = axis
    return parts, axes


def remove_their_constraints(good):
    for _, held in good:
        for holder, constraints in held:
            remove_constraints(holder, constraints)


def set_from_matrix(target, wanted, parts, axis, previous):
    """Give the target's channels the world matrix `wanted`; returns the rotation written (or previous)."""
    basis = basis_for(target, wanted)
    if 'scale' in parts:  # before the rotation, which is read with the scale taken out
        set_scale(target, basis)
    if 'rotation' in parts:
        sheared = axis and has_shear(wanted)
        turn = aimed_rotation(target, wanted, basis, axis) if sheared else local_rotation(target, basis)
        previous = set_rotation(target, turn, previous)
    if 'location' in parts:  # an object's basis includes its delta location
        delta = Vector() if isinstance(target, bpy.types.PoseBone) else target.delta_location
        target.location = basis.translation - delta
    return previous


def key_targets(context, targets, wanted, frames, parts, axes, hand):
    """hand: pose_keeper.remember() of the current frame, for what it shows un-keyed beside the targets."""
    previous = {}
    current = context.scene.frame_current
    for f in frames:
        context.scene.frame_set(f)
        if f == current:  # a parent moved by hand and not keyed stays where it is
            pose_keeper.put_back(hand)
            context.view_layer.update()
        for i, t in enumerate(targets):  # parents first: a child's basis needs the parent already turned
            previous[i] = set_from_matrix(t, wanted[f][i], parts[t], axes.get(t), previous.get(i))
            context.view_layer.update()
            for path in baked_paths(t, parts[t]):
                # twice: replacing a key moves it by (new - old); over a huge old value the first leaves float32 rubble
                t.keyframe_insert(path, frame=f)
                t.keyframe_insert(path, frame=f)


def baked_values(targets, parts):
    values = [(t, path, tuple(getattr(t, path))) for t in targets for path in baked_paths(t, parts[t])]
    return values


def remove_switches(scene, links, good, going):
    """The baked empties and every IK chain; returns warnings about who was still aiming at an empty, leaving out
    those whose names are in `going`: they are removed too."""
    chains = [link.empty for link in links if link.kind == 'IK' and link.empty]  # before any link goes
    warnings = []
    for link, _ in good:
        users = [name for name in remove_empty(scene, link.empty) if name not in going]
        if users:
            warnings.append(f"also aimed at the removed empty: {', '.join(users)}")
    for arm in chains:
        remove_chain(scene, link_of(arm))
    drop_stale()
    return warnings


def removed_objects(links, good):
    """What goes away with the Space Switches: the empties, and the armatures and poles of IK chains."""
    ik_parts = {o for link in links if link.kind == 'IK' for o in (link.empty, link.target) if o}
    return {link.empty for link, _ in good} | ik_parts


def differs(turned, moved):
    return turned > 0.01 or moved > 1e-4


def differs_text(target):
    names = ", ".join(c.name for c in own_constraints(target))
    why = f"{names} of its own is still on it and takes over" if names else (
        "its keys cannot give it: a driver, an F-Curve modifier, a muted or locked F-Curve, an NLA or blend setting, "
        "or shear")
    return (f"{target.name}: {why}: the result differs from what was shown. "
            f"Nothing of yours was removed; Ctrl+Z undoes this Bake Back")


def differing(shown, got, targets):
    """The targets that do not show what they did (location, axis directions or axis lengths)."""
    def one(i):
        before, after = only(shown, [i]), only(got, [i])
        lengths = (abs(a.col[c].length - b.col[c].length) for a, b in matrix_pairs(before, after) for c in range(3))
        stretched = max(lengths) > 1e-4
        return differs(worst_change(before, after), worst_move(before, after)) or stretched

    found = [t for i, t in enumerate(targets) if one(i)]
    return found


def only(samples, indices):
    """The sample() result for these targets only."""

    def chosen(matrices):
        return [matrices[i] for i in indices]

    return {f: chosen(matrices) for f, matrices in samples.items()}


def bake_back(context, links):
    """Returns a Result."""
    scene = context.scene
    good, warnings = readable_links(links)
    parts, axes = what_they_give(good)
    targets = sorted(parts, key=depth)
    names = list(dict.fromkeys(owner_of(t).name for t in targets))  # read now: an owner may be an empty removed below
    if not targets:
        return Result([], 0, 0.0, 0.0, None, warnings)
    # what the targets are turned to does not depend on the empties' keys: every frame that plays or holds a key
    held = (f for t in targets for f in key_frames(t.id_data))
    frames = {*scene_frames(scene), *held}
    current = scene.frame_current
    whole = not scene.frame_subframe  # no keys between frames
    on_screen = [world_matrix(t) for t in targets]  # before any frame change: un-keyed edits are still there
    hand = pose_keeper.remember(scene)
    if whole:
        frames.add(current)
    frames = sorted(frames)
    wanted = sample(context, targets, frames)
    if whole:
        wanted[current] = on_screen
    remove_their_constraints(good)
    key_targets(context, targets, wanted, frames, parts, axes, hand if whole else [])
    scene.frame_set(current)
    after = sample(context, targets, frames)
    baked = baked_values(targets, parts)
    pose_keeper.put_back(hand)  # un-keyed edits back; the baked targets keep their new rotation / location
    for t, path, value in baked:
        setattr(t, path, value)
    if whole:  # the current frame is compared as it is on screen, not as its keys alone give it
        context.view_layer.update()
        after[current] = [world_matrix(t) for t in targets]
    # what is compared with what was shown: only what stays (an empty that carries another Space Switch goes as well)
    gone = removed_objects(links, good)
    stays = [i for i, t in enumerate(targets) if owner_of(t) not in gone]
    going = {o.name for o in gone}  # read before they are removed
    warnings += remove_switches(scene, links, good, going)
    kept = [targets[i] for i in stays]
    shown, got = only(wanted, stays), only(after, stays)
    turned, moved = (worst_change(shown, got), worst_move(shown, got)) if stays else (0.0, 0.0)
    warnings += map(differs_text, differing(shown, got, kept))
    result = Result(names, len(targets), turned, moved, worst_aim(shown, got, kept, axes), warnings)
    return result


class MOTION_BRUSH_OT_space_switch_bake_back(bpy.types.Operator):
    bl_description = ("Key what every Space Switch of the scene gives back onto its target (every frame), all "
                      "in one go, then remove their constraints and empties. To take some away without baking: "
                      "Remove, or X on a row")
    bl_idname = "motion_brush.space_switch_bake_back"
    bl_label = "Bake Back"
    bl_options: ClassVar = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        can_bake = context.mode in {'OBJECT', 'POSE'} and bool(all_links())
        return can_bake

    def select_baked(self, context, names):
        context.view_layer.update()  # the empties are gone: select what they were aiming
        found = map(context.view_layer.objects.get, names)
        shown = [o for o in found if o]  # some may be gone (empties baked too)
        for o in context.view_layer.objects:
            o.select_set(o in shown)
        if shown:
            context.view_layer.objects.active = shown[0]

    def report_result(self, result):
        kept = ""
        if result.aimed is not None and result.turned > 0.01:
            kept = f" (aimed axis {result.aimed:.4f}°: shear has no place in a rotation)"
        level = 'WARNING' if differs(result.turned, result.moved) else 'INFO'
        difference = f"differs from the Space Switch by at most {result.turned:.4f}° / {result.moved:.6f}"
        self.report({level}, f"Baked back {result.count} target(s), {difference}{kept}")

    def execute(self, context):
        why = cannot_key(link.target for link in all_links())
        if why:
            self.report({'WARNING'}, why)  # before anything is made
            return {'CANCELLED'}
        result = bake_back(context, all_links())
        for w in result.warnings:
            self.report({'WARNING'}, w)
        if not result.count:
            return {'CANCELLED'}
        self.select_baked(context, result.names)
        self.report_result(result)
        return {'FINISHED'}
