"""Space switches: each target gets an empty keyed on every frame and constraints toward it, so nothing moves until
the empty is edited (Bake Back keys the result onto the target).
Aim: a rotation described by an aim point. The empty sits at P + R·v·d; the target's local direction v points at it.
The rotation about v (twist) stays the target's own. v off the axes: Transformation (+delta) -> Damped Track +Y ->
Transformation (-delta), delta = the fixed rotation from +Y to v. v on an axis: one Damped Track.
World Location: the world location. The empty sits at P + delta (delta: the drag, fixed in world space); one
Transformation (Location -> Location, World / World) puts the target at the empty minus delta.
World Transform: location, rotation and scale. The empty sits at the target's matrix moved by delta; a Copy Transforms
constraint, then World Location's takes delta off again (no delta: the Copy Transforms constraint alone)."""
import math
from itertools import combinations

import bpy
from mathutils import Matrix, Vector

from .. import pose_keeper
from ..constants import BRUSHES
from ..properties import display_size, file_settings
from ..targets import selected_targets, world_matrix

COLLECTION = "Space Switching"
AXES = {"X": Vector((1, 0, 0)), "Y": Vector((0, 1, 0)), "Z": Vector((0, 0, 1))}
AXES |= {f"-{name}": -v for name, v in AXES.items()}
def track_name(axis):
    negative = "NEGATIVE_" if axis[0] == '-' else ""
    return f"TRACK_{negative}{axis[-1]}"


def index_and_sign(axis):
    return "XYZ".index(axis[-1]), -1.0 if axis[0] == '-' else 1.0


TRACK = {name: track_name(name) for name in AXES}  # axis name -> Damped Track's track_axis
AXIS_OF_TRACK = {track: index_and_sign(name) for name, track in TRACK.items()}


# ---- what there is

def holders(obj):
    return (obj, *(obj.pose.bones if obj.pose else ()))


def constraints_toward(holder, empty):
    found = [c for c in holder.constraints if getattr(c, "target", None) == empty]
    return found


def remove_constraints(holder, constraints):
    """Blender has no call for a subset (clear() would take the user's own too, and pose bones have none)."""
    for constraint in list(constraints):
        holder.constraints.remove(constraint)


def aimed(link):
    """[(object or pose bone, [constraints targeting the link's empty])] on the link's target object."""
    found = ((holder, constraints_toward(holder, link.empty)) for holder in holders(link.target))
    held = [(holder, constraints) for holder, constraints in found if constraints]
    return held


def link_of(empty):
    """The Space Switch whose empty this is, or None."""
    found = next((link for link in file_settings().space_switch_links if link.empty == empty), None)
    return found


def owner_of(target):
    return target.id_data


def why_locked(obj):
    """Why Bake Back could not key this object, or None. A linked object that is not a Library Override cannot be
    edited; a linked Action (or an overridden one) takes no new keys, and Blender has no way to put keys on it."""
    if obj.library and not obj.override_library:
        return (f"{obj.name} is linked from a library: make a Library Override first (Outliner: right-click the "
                f"collection > Library Override > Make > Selected & Content)")
    action = getattr(obj.animation_data, "action", None)
    if action and (action.library or action.override_library):
        return (f"{obj.name}'s animation comes from a library and cannot be keyed: give it a new local Action "
                f"first (Action Editor > New)")
    return None


def cannot_key(objects):
    """why_locked of the first locked one, or None. Read before anything is made (an operator that changes data and
    then reports nothing done confuses Undo)."""
    reasons = map(why_locked, dict.fromkeys(objects))
    return next(filter(None, reasons), None)


def depth(target):
    """How many parents it has, through objects and bones alike (an object parented to a bone counts that bone and
    what is above it): sorting by it puts every parent before its children, so a child is keyed after its parent."""
    if isinstance(target, bpy.types.PoseBone):
        above = target.parent
        count = 1 + depth(above) if above else 1 + depth(target.id_data)
        return count
    if target.parent is None:
        return 0
    if target.parent_type == 'BONE' and target.parent_bone in getattr(target.parent.pose, "bones", {}):
        return 1 + depth(target.parent.pose.bones[target.parent_bone])
    return 1 + depth(target.parent)


def active_target(context):
    target = context.active_pose_bone if context.mode == 'POSE' else context.active_object
    return target


def aim_targets(context):
    """The selected targets, parents before children, the active one first among equals."""
    active = active_target(context)

    def parents_then_active(target):
        return depth(target), target != active

    return sorted(selected_targets(context), key=parents_then_active)


def key_frames(obj):
    """Whole frames from the first to the last key of the object's action (none: no keys)."""
    action = obj.animation_data and obj.animation_data.action
    if not action:
        return ()
    first, last = action.frame_range
    return range(math.floor(first), math.ceil(last) + 1)


def scene_frames(scene):
    if scene.use_preview_range:
        preview = range(scene.frame_preview_start, scene.frame_preview_end + 1)
        return preview
    return range(scene.frame_start, scene.frame_end + 1)


# ---- sampling and comparing

def sample(context, targets, frames):
    """{frame: [world matrix per target]}; the current frame is restored."""
    scene, matrices = context.scene, {}
    current = scene.frame_current
    for f in frames:
        scene.frame_set(f)
        matrices[f] = [world_matrix(t) for t in targets]
    scene.frame_set(current)
    return matrices


def matrix_pairs(before, after):
    """The corresponding matrices of two sample() results."""
    for f in before:
        yield from zip(before[f], after[f])


def axes_angle(a, b):
    """Largest angle in degrees between corresponding axes (the columns of the 3×3 part)."""
    angles = (a.col[i].to_3d().angle(b.col[i].to_3d(), 0.0) for i in range(3))
    return max(map(math.degrees, angles))


def worst_change(before, after):
    """Largest axis angle between two sample() results: a sheared matrix has no single rotation, its axes are
    compared one by one."""
    largest = max(axes_angle(a, b) for a, b in matrix_pairs(before, after))
    return largest


def worst_move(before, after):
    """Largest location difference (world units) between two sample() results."""
    largest = max((a.translation - b.translation).length for a, b in matrix_pairs(before, after))
    return largest


# ---- directions

def local_axis(v):
    """The axis name v lies on (within 0.1°), else None."""
    name = next((n for n, a in AXES.items() if v.angle(a) < math.radians(0.1)), None)
    return name


def nearest_axis(v):
    """The local axis (+-X, +-Y, +-Z) closest to direction v."""
    closest = max(AXES, key=lambda name: AXES[name].dot(v))
    return AXES[closest]


def locked(v, lock):
    """v snapped to the local axis `lock` ('X' / 'Y' / 'Z') on the side v points to; no lock: v."""
    if not lock:
        return v
    return AXES[lock] if v.dot(AXES[lock]) >= 0 else -AXES[lock]


def aim_offset(target, point, lock):
    """(v, d): the local direction of `target` toward `point` (snapped to `lock`) and the distance. The local direction
    is read through the whole matrix, not a rotation taken from it: with shear (a parent scaled unevenly, the bone
    turned against it) the bone's axes are not perpendicular and no rotation matches them."""
    m = world_matrix(target)
    offset = point - m.translation
    local = (m.to_3x3().inverted_safe() @ offset).normalized()
    return locked(local, lock).normalized(), offset.length


def world_point(m, v, d):
    """The point at distance d from the origin of matrix m along its local direction v, the direction taken through the
    whole 3×3 part (the bone's real axes, shear included): what a constraint aiming that axis points at."""
    return m.translation + (m.to_3x3() @ v).normalized() * d


def has_shear(m, tolerance=1e-4):
    """The axes of matrix m are not perpendicular (a parent scaled unevenly, the child turned against it)."""
    axes = [m.col[i].to_3d().normalized() for i in range(3)]
    sheared = any(abs(a.dot(b)) > tolerance for a, b in combinations(axes, 2))
    return sheared


def is_similarity(m, tolerance=1e-4):
    """Matrix m is a rotation times one scale (axes perpendicular and equally long): the only kind that a rotation of
    the local frame (the Transformation constraints of a free Aim direction) leaves where it was."""
    lengths = [m.col[i].to_3d().length for i in range(3)]
    uniform = not has_shear(m, tolerance) and max(lengths) - min(lengths) <= tolerance * max(lengths)
    return uniform


# ---- constraints

def world_transformation(target, empty, kind):
    """A Transformation constraint on the target from the empty's `kind` ('ROTATION' / 'LOCATION') to its own, World /
    World."""
    c = target.constraints.new('TRANSFORM')
    c.target, c.map_from, c.map_to = empty, kind, kind
    c.owner_space = c.target_space = 'WORLD'
    return c


def add_offset(target, empty, rotation):
    """A fixed rotation applied in the target's own frame (a Transformation constraint whose output never changes)."""
    c = world_transformation(target, empty, 'ROTATION')
    c.mix_mode_rot = 'AFTER'
    c.to_euler_order = 'XYZ'
    for axis, value in zip("xyz", rotation.to_euler('XYZ')):
        setattr(c, f"to_min_{axis}_rot", value)
        setattr(c, f"to_max_{axis}_rot", value)


def shifted_range(c, axis, d):
    """Map -1 .. 1 of one axis to -1 - d .. 1 - d."""
    for end, v in (("min", -1.0), ("max", 1.0)):
        setattr(c, f"from_{end}_{axis}", v)
        setattr(c, f"to_{end}_{axis}", v - d)


def add_location(target, empty, delta):
    """The target's world location = the empty's minus the fixed world offset delta: Location -> Location, Replace,
    extrapolated (5.3: same error as Copy Location, 3e-7)."""
    c = world_transformation(target, empty, 'LOCATION')
    c.mix_mode, c.use_motion_extrapolate = 'REPLACE', True
    c.map_to_x_from, c.map_to_y_from, c.map_to_z_from = 'X', 'Y', 'Z'
    for axis, d in zip("xyz", delta):
        shifted_range(c, axis, d)


def add_aim(target, empty, v):
    axis = local_axis(v)
    delta = None if axis else AXES['Y'].rotation_difference(v)
    if delta:
        add_offset(target, empty, delta)
    track = target.constraints.new('DAMPED_TRACK')
    track.target, track.track_axis = empty, TRACK[axis or 'Y']
    if delta:
        add_offset(target, empty, delta.inverted())


def add_world_transform(target, empty, delta):
    target.constraints.new('COPY_TRANSFORMS').target = empty
    if delta.length > 1e-6:
        add_location(target, empty, delta)


# ---- rotation channels

ROTATION_PATHS = {'QUATERNION': "rotation_quaternion", 'AXIS_ANGLE': "rotation_axis_angle"}


def rotation_path(target):
    return ROTATION_PATHS.get(target.rotation_mode, "rotation_euler")


def set_rotation(target, rotation, previous):
    """Write a quaternion into the target's own rotation mode, continuous with `previous`; returns what was written."""
    mode = target.rotation_mode
    if mode == 'AXIS_ANGLE':
        axis, angle = rotation.to_axis_angle()
        target.rotation_axis_angle = (angle, *axis)
        return None
    if mode == 'QUATERNION':
        value = rotation.copy()
        if previous:
            value.make_compatible(previous)
    else:
        value = rotation.to_euler(mode, previous) if previous else rotation.to_euler(mode)
    setattr(target, rotation_path(target), value)
    return value


# ---- the empties

def collection(scene):
    name = f"{COLLECTION} ({scene.name})"
    found = bpy.data.collections.get(name) or bpy.data.collections.new(name)
    if found not in scene.collection.children_recursive:
        scene.collection.children.link(found)
    return found


def switch_name(kind, target_name):
    """The name of a Space Switch's object: its kind in full, then what it is for ("World Transform Cube")."""
    label = next(b[1] for b in BRUSHES if b[0] == kind)
    return f"{label} {target_name}"


def key_transform(empty, matrix, target, frame, previous):
    """Set the empty's rotation and scale from the matrix and key them; returns (location, the rotation written)."""
    location, rotation, scale = matrix.decompose()
    empty.rotation_mode, empty.scale = target.rotation_mode, scale
    empty.empty_display_size = display_size(scale)
    previous = set_rotation(empty, rotation, previous)
    for path in (rotation_path(empty), "scale"):
        empty.keyframe_insert(path, frame=frame)
    return location, previous


def new_empty(scene, target, values, kind):
    """World-space empty keyed at {frame: point} (location) or {frame: matrix} (location, rotation, scale)."""
    empty = bpy.data.objects.new(switch_name(kind, target.name), None)
    empty.empty_display_type = 'ARROWS'
    empty.empty_display_size = display_size((1.0, 1.0, 1.0))
    empty.show_in_front = True  # not hidden inside the target's mesh (Same Place puts it right on the target)
    collection(scene).objects.link(empty)
    previous = None
    for f, value in values.items():
        if isinstance(value, Matrix):
            value, previous = key_transform(empty, value, target, f, previous)
        empty.location = value
        empty.keyframe_insert("location", frame=f)
    return empty


def own_constraints(target):
    """The constraints on a target or pose bone that are not a Space Switch's: the ones that stay when a Space Switch is
    made or baked back, and come after what the keys give."""
    ours = {link.empty for link in file_settings().space_switch_links}
    found = [c for c in target.constraints if getattr(c, "target", None) not in ours]
    return found


def with_constraint_names(target):
    names = ", ".join(c.name for c in own_constraints(target))
    return f"{target.name} ({names})"


def crowded(targets):
    """What to tell about the targets that have constraints of their own, or ''."""
    names = [with_constraint_names(t) for t in targets if own_constraints(t)]
    if not names:
        return ""
    kept = ("constraints of their own are kept. What you see now is the Space Switch's; after Bake Back they take over "
            "again, so the result can differ (Bake Back says by how much; Ctrl+Z undoes it)")
    return f"{'; '.join(names)}: {kept}"


def add_link(target, empty, kind):
    link = file_settings().space_switch_links.add()
    link.empty, link.target, link.kind = empty, owner_of(target), kind


def make_switches(context, plan, kind, targets=None):
    """For every selected target: an empty keyed on every frame at place(world matrix), then constrain(target, empty);
    plan(before) -> (place, constrain, note) is given the sampled world matrices {frame: [matrix per target]} (note:
    what it had to change, or ''). Returns (empties, worst axis angle change in degrees, worst location change, note).
    kind: the brush that makes it, kept on the link; targets: the selected ones by default."""
    scene = context.scene
    targets = aim_targets(context) if targets is None else targets
    hand = pose_keeper.remember(scene)  # stepping through the frames re-applies keys over un-keyed edits
    frames = scene_frames(scene)
    before = sample(context, targets, frames)
    place, constrain, note = plan(before)
    note = " | ".join(filter(None, (note, crowded(targets))))

    def empty_for(i, target):
        values = {f: place(before[f][i]) for f in frames}
        return new_empty(scene, target, values, kind)

    empties = [empty_for(i, t) for i, t in enumerate(targets)]
    for target, empty in zip(targets, empties):
        constrain(target, empty)
        add_link(target, empty, kind)
    after = sample(context, targets, frames)
    pose_keeper.put_back(hand)
    made = empties, worst_change(before, after), worst_move(before, after), note
    return made


# ---- the three that a drag makes

def all_similar(samples):
    similar = all(is_similarity(m) for matrices in samples.values() for m in matrices)
    return similar


def make_aims(context, point, lock):
    """Aim every selected target: v and d from the active one and `point`. A free direction (off the local axes) needs
    Transformation constraints: they rebuild the matrix from location, rotation and scale (shear is dropped) and turn
    the axes by a fixed rotation after the scale (an uneven scale makes that a shear): where a target is scaled
    unevenly or has shear the direction goes to the nearest local axis (one Damped Track, which keeps the matrix)."""
    v, d = aim_offset(active_target(context), point, lock)

    def plan(before):
        nonlocal v
        note = ""
        if local_axis(v) is None and not all_similar(before):
            v, note = nearest_axis(v), "a target is scaled unevenly: aimed along its nearest local axis"

        def place(matrix):
            return world_point(matrix, v, d)

        def constrain(target, empty):
            add_aim(target, empty, v)

        return place, constrain, note

    return make_switches(context, plan, 'AIM')


def drag_delta(context, point, lock):
    """From the active target to `point` (snapped to `lock`), in world space."""
    lead = active_target(context)
    v, d = aim_offset(lead, point, lock)
    m = world_matrix(lead)
    return world_point(m, v, d) - m.translation


def make_locations(context, point, lock):
    """World Location space for every selected target: delta = from the active one to `point` (snapped to `lock`), fixed
    in world space as it is now."""
    delta = drag_delta(context, point, lock)

    def place(matrix):
        return matrix.translation + delta

    def constrain(target, empty):
        add_location(target, empty, delta)

    made = make_switches(context, lambda _before: (place, constrain, ""), 'WORLD_LOCATION')
    return made


def world_transform_plan(delta, note=""):
    """make_switches' plan for World Transform, the empties moved by delta."""
    def place(matrix):
        matrix = Matrix.Translation(delta) @ matrix if delta.length else matrix
        return matrix

    def constrain(target, empty):
        add_world_transform(target, empty, delta)

    return lambda _before: (place, constrain, note)


def make_world_transforms_on(context, targets):
    """World Transform, Same Place, for these targets: the empties, in their order."""
    empties, *_ = make_switches(context, world_transform_plan(Vector()), 'WORLD_TRANSFORM', targets)
    return empties


def is_connected_bone(target):
    connected = isinstance(target, bpy.types.PoseBone) and target.bone.use_connect
    return connected


def make_world_transforms(context, point, lock):
    """World Transform space for every selected target, the empty moved by delta (as in World Location)."""
    delta = drag_delta(context, point, lock)
    connected = [t.name for t in aim_targets(context) if is_connected_bone(t)]
    note = ""
    if connected:
        note = f"connected bone(s) {', '.join(connected)}: their empties turn and scale them, not move them"
    made = make_switches(context, world_transform_plan(delta, note), 'WORLD_TRANSFORM')
    return made
