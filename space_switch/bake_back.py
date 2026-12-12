"""Bake Back: key what the Space Switches give (Aim: rotation, World Location: location, World Transform: both and
scale) on every frame, then remove their constraints and empties."""
import math

import bpy
from mathutils import Matrix, Vector

from ..properties import file_settings
from .kinds import kind_of, unexpected
from .setup import (COLLECTION, aimed, cannot_key, depth, has_shear, holders, link_of, own_constraints, owner_of, rotation_path, sample,
                    scene_frames, set_rotation, worst_change, worst_move)
from .. import pose_keeper


def baked_paths(target, parts):
    """The channels to key; a connected bone has no location of its own."""
    connected = isinstance(target, bpy.types.PoseBone) and target.bone.use_connect
    paths = (('rotation', rotation_path(target)), ('location', None if connected else "location"), ('scale', "scale"))
    return [p for part, p in paths if part in parts and p]


def basis_for(target, wanted):
    """The matrix_basis that gives world matrix `wanted` under the current parents."""
    if isinstance(target, bpy.types.PoseBone):
        obj = target.id_data
        return obj.convert_space(pose_bone=target, matrix=obj.matrix_world.inverted() @ wanted,
                                from_space='POSE', to_space='LOCAL')
    return (target.matrix_world @ target.matrix_basis.inverted()).inverted() @ wanted


def delta_rotation(target):
    """An object's delta rotation as a matrix (Blender applies it before the rotation property, whatever the rotation
    mode; a bone has none): the basis with the rotation set to nothing, without the scale."""
    if isinstance(target, bpy.types.PoseBone):
        return Matrix.Identity(3)
    path = rotation_path(target)
    saved = getattr(target, path)
    saved = saved.copy() if hasattr(saved, "copy") else tuple(saved)
    setattr(target, path, {'rotation_quaternion': (1, 0, 0, 0), 'rotation_axis_angle': (0, 0, 1, 0)}.get(path, (0, 0, 0)))
    held = target.matrix_basis.to_3x3() @ Matrix.Diagonal(total_scale(target)).inverted_safe()
    setattr(target, path, saved)
    return held


def total_scale(target):
    """The scale a basis matrix carries: the scale property (times the delta scale for an object)."""
    if isinstance(target, bpy.types.PoseBone):
        return Vector(target.scale)
    return Vector(s * d for s, d in zip(target.scale, target.delta_scale))


def set_scale(target, basis):
    """Write the scale a basis matrix holds, keeping the signs of the target's own."""
    scale = [math.copysign(basis.col[i].to_3d().length, s) for i, s in enumerate(total_scale(target))]
    if not isinstance(target, bpy.types.PoseBone):
        scale = [s / d if d else s for s, d in zip(scale, target.delta_scale)]
    target.scale = scale


def local_rotation(target, basis):
    """The rotation (a quaternion) a basis matrix holds: with the target's own scale taken out (a negative one too, which
    would mirror a rotation read straight from the matrix) and an object's delta rotation."""
    rotation = basis.to_3x3() @ Matrix.Diagonal(total_scale(target)).inverted_safe()
    return (delta_rotation(target).inverted_safe() @ rotation).to_quaternion()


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


def worst_aim(wanted, after, targets, axes):
    """Largest angle in degrees between the aimed axis of the aimed world matrices and of the baked ones (None: no
    Aim)."""
    pairs = [(i, axes[t]) for i, t in enumerate(targets) if t in axes]
    return max((math.degrees((wanted[f][i].to_3x3().col[k] * s).angle(after[f][i].to_3x3().col[k] * s, 0.0))
                for f in wanted for i, (k, s) in pairs), default=None)


def key_frames(target):
    """Whole frames from the first to the last key of the action of the target's object (none: no keys)."""
    action = target.id_data.animation_data and target.id_data.animation_data.action
    return range(math.floor(action.frame_range[0]), math.ceil(action.frame_range[1]) + 1) if action else ()


def remove_empty(scene, empty):
    """Delete the aim empty, its action, empty Space Switching collections; returns who else was still aiming at it."""
    users = [obj.name for obj in scene.objects
             if any(getattr(c, "target", None) == empty for holder in holders(obj) for c in holder.constraints)]
    action = empty.animation_data and empty.animation_data.action
    bpy.data.objects.remove(empty)
    if action and not action.users:
        bpy.data.actions.remove(action)
    for c in [c for c in bpy.data.collections if c.name.startswith(COLLECTION) and not c.objects]:
        bpy.data.collections.remove(c)  # also when the empty was already out of it (deleted from the scene)
    return users


def drop_stale():
    """Forget links whose empty or target was deleted."""
    links = file_settings().space_switch_links
    for i in reversed(range(len(links))):
        if not (links[i].empty and links[i].target):
            links.remove(i)


def all_links():
    """Every Space Switch of the scene that still has its empty and target: Bake Back takes them all in one go: that gives
    what is shown whatever is stacked or linked."""
    return [link for link in file_settings().space_switch_links if link.empty and link.target]


def bake_back(context, links):
    """Returns (objects baked on, targets baked, worst axis angle difference in degrees, worst location difference,
    worst difference of the aimed axis in degrees (None: no Aim), warnings)."""
    scene = context.scene
    checked = [(link, aimed(link)) for link in links]
    warnings = [f"{holder.name}: not only a Space Switch's constraints ({why}), skipped"
                for link, held in checked for holder, constraints in held if (why := unexpected(link, constraints))]
    good = [(link, held) for link, held in checked
            if held and not any(unexpected(link, constraints) for _, constraints in held)]
    parts, axes = {}, {}  # target -> what its Space Switches give ('rotation' / 'location' / 'scale'); target -> aimed axis
    for link, held in good:
        kind = kind_of(link)
        for holder, constraints in held:
            parts.setdefault(holder, set()).update(kind.parts)
            axes |= {holder: kind.axis(constraints)} if kind.axis(constraints) else {}
    targets = sorted(parts, key=depth)
    names = list(dict.fromkeys(owner_of(t).name for t in targets))  # read now: an owner may be an empty removed below
    if not targets:
        return [], 0, 0.0, 0.0, None, warnings
    # what the targets are turned to does not depend on the empties' keys: every frame that plays or holds a key
    frames = sorted({*scene_frames(scene), *(f for t in targets for f in key_frames(t))})
    hand = pose_keeper.remember(scene)
    wanted = sample(context, targets, frames)
    for _, held in good:
        for holder, constraints in held:
            for c in constraints:
                holder.constraints.remove(c)
    current, previous = scene.frame_current, {}
    for f in frames:
        scene.frame_set(f)
        for i, t in enumerate(targets):  # parents first: a child's basis needs the parent already turned
            basis = basis_for(t, wanted[f][i])
            if 'scale' in parts[t]:  # before the rotation, which is read with the scale taken out
                set_scale(t, basis)
            if 'rotation' in parts[t]:
                sheared = t in axes and has_shear(wanted[f][i])
                turn = aimed_rotation(t, wanted[f][i], basis, axes[t]) if sheared else local_rotation(t, basis)
                previous[i] = set_rotation(t, turn, previous.get(i))
            if 'location' in parts[t]:  # an object's basis includes its delta location
                t.location = basis.translation - (Vector() if isinstance(t, bpy.types.PoseBone) else t.delta_location)
            context.view_layer.update()
            for path in baked_paths(t, parts[t]):
                t.keyframe_insert(path, frame=f)
    scene.frame_set(current)
    after = sample(context, targets, frames)
    baked = [(t, path, tuple(getattr(t, path))) for t in targets for path in baked_paths(t, parts[t])]
    pose_keeper.put_back(hand)  # un-keyed edits back; the baked targets keep their new rotation / location
    for t, path, value in baked:
        setattr(t, path, value)
    chains = [link.empty for link in links if link.kind == 'IK' and link.empty]  # before any link goes
    # what is compared with what was shown: only what stays (an empty that carries another Space Switch goes as well)
    ik_parts = {o for link in links if link.kind == 'IK' for o in (link.empty, link.target) if o}
    gone = {link.empty for link, _ in good} | ik_parts
    stays = [i for i, t in enumerate(targets) if owner_of(t) not in gone]
    for link, _ in good:
        users = remove_empty(scene, link.empty)
        warnings += [f"also aimed at the removed empty: {', '.join(users)}"] if users else []
    from .ik import remove_chain
    for arm in chains:
        remove_chain(scene, link_of(arm))
    drop_stale()
    kept = lambda sampled: {f: [sampled[f][i] for i in stays] for f in sampled}
    kept_targets = [targets[i] for i in stays]
    turned, moved = (worst_change(kept(wanted), kept(after)), worst_move(kept(wanted), kept(after))) if stays else (0.0, 0.0)
    warnings += [f"{t.name}: {', '.join(c.name for c in found)} of its own is still on it and takes over: the result "
                 f"differs from what was shown. Nothing of yours was removed; Ctrl+Z undoes this Bake Back"
                 for t in kept_targets if (turned > 0.01 or moved > 1e-4) and (found := own_constraints(t))]
    return names, len(targets), turned, moved, worst_aim(kept(wanted), kept(after), kept_targets, axes), warnings


class MOTION_BRUSH_OT_space_switch_bake_back(bpy.types.Operator):
    bl_description = ("Key what every Space Switch of the scene gives back onto its target (every frame), all "
                      "in one go, then remove their constraints and empties. To take some away without baking: "
                      "Remove, or X on a row")
    bl_idname = "motion_brush.space_switch_bake_back"
    bl_label = "Bake Back"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return context.mode in {'OBJECT', 'POSE'} and bool(all_links())

    def execute(self, context):
        if why := cannot_key(link.target for link in all_links()):
            self.report({'WARNING'}, why)  # before anything is made
            return {'CANCELLED'}
        names, count, turned, moved, aimed, warnings = bake_back(context, all_links())
        for w in warnings:
            self.report({'WARNING'}, w)
        if not count:
            return {'CANCELLED'}
        context.view_layer.update()  # the empties are gone: select what they were aiming
        shown = [o for o in map(context.view_layer.objects.get, names) if o]  # some may be gone (empties baked too)
        for o in context.view_layer.objects:
            o.select_set(o in shown)
        if shown:
            context.view_layer.objects.active = shown[0]
        kept = "" if aimed is None or turned <= 0.01 else f" (aimed axis {aimed:.4f}°: shear has no place in a rotation)"
        self.report({'WARNING' if turned > 0.01 or moved > 1e-4 else 'INFO'},
                    f"Baked back {count} target(s), differs from the Space Switch by at most {turned:.4f}° / {moved:.6f}"
                    + kept)
        return {'FINISHED'}
