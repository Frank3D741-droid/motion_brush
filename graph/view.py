"""Where the Graph Editor draws curves and keys, and which keys are under the brush."""
import bisect
import math

import bpy
from mathutils import Vector

from ..falloff import falloff
from ..segment import segment_param

IDENTITY = (lambda frame: frame, 1.0, 0.0)  # (time to drawn frame, value scale, value offset): drawn as stored


# ---- who a curve animates

def action_users(actions):
    """{action pointer: a data-block whose animation data uses it} (4.2 / 4.3)."""
    users_of = bpy.data.user_map(subset=set(actions))

    def assigned(user, action):
        has_it = getattr(getattr(user, "animation_data", None), "action", None) == action
        return has_it

    return {action.as_pointer(): user
            for action, users in users_of.items()
            for user in users if assigned(user, action)}


def action_channelbags(actions):
    """Every channelbag of the actions (Blender 4.4+; callers handle 4.2 / 4.3, which have none). anim_utils only looks
    up the channelbag of a known slot; here the slot is what we are looking for."""
    for action in actions:
        for layer in action.layers:
            for strip in layer.strips:
                yield from strip.channelbags


def curve_owner(fc):
    """The data-block fc animates (object, armature pose, light, material, shape keys ...): a user of the action slot
    whose channelbag holds fc (an action is shared by slots: the action alone can name the wrong one), or None."""
    action = fc.id_data
    if not hasattr(action, "layers"):  # 4.2 / 4.3: no slots, the action belongs to whoever uses it
        return action_users([action]).get(action.as_pointer())
    holding = (bag for bag in action_channelbags([action]) if any(f == fc for f in bag.fcurves))
    bag = next(holding, None)
    if not (bag and bag.slot):
        return None
    return next(iter(bag.slot.users()), None)


def curve_owners(curves):
    """{curve pointer: owner} for many curves in one pass over their actions' channelbags (curve_owner per curve
    scans the action's curves once per curve: slow with hundreds of curves)."""
    actions = {fc.id_data.as_pointer(): fc.id_data for fc in curves}.values()
    if curves and not hasattr(curves[0].id_data, "layers"):  # 4.2 / 4.3
        users = action_users(list(actions))
        owners = {fc.as_pointer(): users.get(fc.id_data.as_pointer()) for fc in curves}
        return owners
    owners = {}
    for bag in action_channelbags(actions):
        if bag.slot:
            owner = next(iter(bag.slot.users()), None)
            owners.update((f.as_pointer(), owner) for f in bag.fcurves)
    return owners


# ---- how a curve is drawn

def has_rotation_unit(owner, data_path):
    """The property is a rotation: by its unit, or a custom property of subtype Angle / Euler."""
    custom = data_path.endswith('"]')  # a custom property: ["prop"], pose.bones["Bone"]["prop"]
    cut = data_path.rfind('["')
    path, name = (data_path[:cut], data_path[cut + 2:-2]) if custom else data_path.rpartition(".")[::2]
    holder = owner.path_resolve(path) if path else owner
    if custom:  # its UI subtype
        subtype_is_angle = holder.id_properties_ui(name).as_dict().get("subtype") in {'ANGLE', 'EULER'}
        return subtype_is_angle
    return holder.bl_rna.properties[name].unit == 'ROTATION'


def unit_scale(fc, owner, context):
    """Stored value × this = drawn value without Normalize: degrees for a property with a rotation unit while the
    scene's rotation unit is Degrees, else 1. Length units and Unit Scale do not change the drawing."""
    if context.scene.unit_settings.system_rotation != 'DEGREES' or owner is None:
        return 1.0
    try:
        rotation = has_rotation_unit(owner, fc.data_path)
    except (AttributeError, ValueError, KeyError, TypeError):
        return 1.0
    return math.degrees(1.0) if rotation else 1.0


def drawn_values(fc):
    """The values Normalize looks at: the keys, and Bezier / Back / Elastic segments sampled."""
    kps, values = fc.keyframe_points, []
    for i, k in enumerate(kps):
        previous = kps[i - 1] if i else None
        if previous is None or previous.interpolation not in {'BEZIER', 'BACK', 'ELASTIC'}:
            values += [k.co.y] + ([previous.co.y] if previous else [])
            continue
        start, end = previous.co.x, k.co.x
        steps = min(int(5.0 * (k.co - previous.co).length), 32)
        if steps < 2:
            values.append(previous.co.y)
        else:
            sampled = (start + (end - start) * j / steps for j in range(steps + 1))
            values += [fc.evaluate(frame) for frame in sampled]
    return values


def normalize_mapping(fc):
    """(scale, offset) of the Graph Editor's Normalize: the curve's range mapped to -1 .. 1 (as Blender's
    normalization_factor_get)."""
    values = drawn_values(fc)
    if not values:  # a curve with no keys: nothing drawn to map
        return 1.0, 0.0
    low, high = min(values), max(values)
    if low >= high:
        return 1.0, -low
    return 2.0 / (high - low), -low - (high - low) / 2.0


def display_mapping(fc, context, normalized, owner=None):
    """How the Graph Editor draws fc: (stored frame -> drawn frame, value scale, value offset); drawn value =
    (stored + offset) × scale. Time: the NLA tweaked strip's mapping (unchanged when not tweaking). owner: from
    curve_owners when there are many curves."""
    owner = owner or curve_owner(fc)
    time = owner.animation_data.nla_tweak_strip_time_to_scene if owner else IDENTITY[0]
    scale, offset = normalize_mapping(fc) if normalized else (unit_scale(fc, owner, context), 0.0)
    return time, scale, offset


# ---- keys on screen

def key_coords(fc):
    """(frames, values) of fc's keys in one bulk read (foreach_get: much faster than one key at a time)."""
    kps = fc.keyframe_points
    co = [0.0] * (2 * len(kps))
    kps.foreach_get("co", co)
    return co[0::2], co[1::2]


def screen_map(view2d):
    """View (frame, value) -> screen pixels, fractional: the view's linear map read once (view_to_region gives whole
    pixels and costs a call per point)."""
    (x0, y0), (x1, y1) = view2d.region_to_view(0.0, 0.0), view2d.region_to_view(1000.0, 1000.0)
    sx, sy = 1000.0 / (x1 - x0), 1000.0 / (y1 - y0)

    def to_screen(x, y):
        return Vector(((x - x0) * sx, (y - y0) * sy))

    return to_screen


def stored_frames(view2d, mapping, *xs):
    """Screen x -> stored (action) frame, through the NLA tweak mapping (linear: its slope and offset)."""
    t0, t1 = mapping[0](0.0), mapping[0](1.0)
    slope = (t1 - t0) or 1.0
    drawn = (view2d.region_to_view(x, 0.0)[0] for x in xs)
    frames = [(frame - t0) / slope for frame in drawn]
    return frames


def key_points(view2d, fc, mapping, indices, coords=None):
    """{index: screen point} of fc's keys at the indices, where they are drawn (mapping: display_mapping). coords:
    key_coords(fc) if already read."""
    frames, values = coords or key_coords(fc)
    to_screen, (time, scale, offset) = screen_map(view2d), mapping

    def point(i):
        return to_screen(time(frames[i]), (values[i] + offset) * scale)

    points = {i: point(i) for i in indices}
    return points


def keys_near(view2d, fc, x_lo, x_hi, mapping=IDENTITY, coords=None):
    """Indices of fc's keys drawn between two screen x's: keys are sorted by frame, so a binary search; what follows
    costs what is near, though reading the keys goes over the whole curve (once: pass coords on)."""
    frames = (coords or key_coords(fc))[0]
    low, high = sorted(stored_frames(view2d, mapping, x_lo, x_hi))
    first = bisect.bisect_left(frames, low - 1e-6)
    past = bisect.bisect_right(frames, high + 1e-6)
    return range(first, past)


def keys_in_brush(view2d, fc, center, r, preset='SMOOTH', mapping=IDENTITY, band=False, coords=None):
    """[(key index, weight)] of fc's keys inside the brush, at the screen points where they are drawn (mapping:
    display_mapping). band: by the sideways (time) distance only, for the Time brushes: where the mouse is above
    or below the curve does not change how much it moves."""
    coords = coords or key_coords(fc)
    near = keys_near(view2d, fc, center.x - r, center.x + r, mapping, coords)
    points = key_points(view2d, fc, mapping, near, coords)

    def distance(p):
        return abs(p.x - center.x) if band else (p - center).length

    distances = ((i, distance(p)) for i, p in points.items())
    weights = [(i, falloff(d / r, preset)) for i, d in distances if d < r]
    return weights


def segment_distance(p, a, b):
    """Screen distance from p to the segment a-b. Not segment.segment_distance: a.lerp(b, t) rounds differently, and
    where keys cost exactly the same to remove Simplify then picks another one."""
    nearest = a + (b - a) * segment_param(p, a, b)
    return (p - nearest).length
