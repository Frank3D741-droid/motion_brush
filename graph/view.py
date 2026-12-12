"""Where the Graph Editor draws curves and keys, and which keys are under the brush."""
import bisect
import math

import bpy
from mathutils import Vector

from ..falloff import falloff


IDENTITY = (lambda frame: frame, 1.0, 0.0)  # (time to drawn frame, value scale, value offset): drawn as stored


def action_users(actions):
    """{action pointer: a data-block whose animation data uses it} (4.2 / 4.3)."""
    return {action.as_pointer(): user for action, users in bpy.data.user_map(subset=set(actions)).items()
            for user in users if getattr(getattr(user, "animation_data", None), "action", None) == action}


def action_channelbags(actions):
    return (bag for act in actions for layer in act.layers for strip in layer.strips for bag in strip.channelbags)


def curve_owner(fc):
    """The data-block fc animates (object, armature pose, light, material, shape keys ...): a user of the action slot
    whose channelbag holds fc (an action is shared by slots: the action alone can name the wrong one), or None."""
    if not hasattr(fc.id_data, "layers"):  # 4.2 / 4.3: no slots, the action belongs to whoever uses it
        return action_users([fc.id_data]).get(fc.id_data.as_pointer())
    bag = next((bag for bag in action_channelbags([fc.id_data]) if any(f == fc for f in bag.fcurves)), None)
    return next(iter(bag.slot.users()), None) if bag and bag.slot else None


def curve_owners(curves):
    """{curve pointer: owner} for many curves in one pass over their actions' channelbags (curve_owner per curve
    scans the action's curves once per curve: slow with hundreds of curves)."""
    actions = {fc.id_data.as_pointer(): fc.id_data for fc in curves}.values()
    if curves and not hasattr(curves[0].id_data, "layers"):  # 4.2 / 4.3
        users = action_users(list(actions))
        return {fc.as_pointer(): users.get(fc.id_data.as_pointer()) for fc in curves}
    return {f.as_pointer(): next(iter(bag.slot.users()), None) for bag in action_channelbags(actions) if bag.slot for f in bag.fcurves}


def unit_scale(fc, owner, context):
    """Stored value × this = drawn value without Normalize: degrees for a property with a rotation unit (Euler,
    axis-angle angle ..., or a custom property of subtype Angle / Euler) while the scene's rotation unit is Degrees,
    else 1. Length units and Unit Scale do not change the drawing."""
    if context.scene.unit_settings.system_rotation != 'DEGREES' or owner is None:
        return 1.0
    data_path = fc.data_path
    custom = data_path.endswith('"]')  # a custom property: ["prop"], pose.bones["Bone"]["prop"]
    cut = data_path.rfind('["')
    path, name = (data_path[:cut], data_path[cut + 2:-2]) if custom else data_path.rpartition(".")[::2]
    try:
        holder = owner.path_resolve(path) if path else owner
        if custom:  # its UI subtype
            rotation = holder.id_properties_ui(name).as_dict().get("subtype") in {'ANGLE', 'EULER'}
        else:
            rotation = holder.bl_rna.properties[name].unit == 'ROTATION'
    except (AttributeError, ValueError, KeyError, TypeError):
        return 1.0
    return math.degrees(1.0) if rotation else 1.0


def normalize_mapping(fc):
    """(scale, offset) of the Graph Editor's Normalize: the curve's range from its keys and sampled Bezier / Back /
    Elastic segments mapped to -1 .. 1 (as Blender's normalization_factor_get)."""
    kps, values = fc.keyframe_points, []
    for i, k in enumerate(kps):
        prev = kps[i - 1] if i else None
        if prev is None or prev.interpolation not in {'BEZIER', 'BACK', 'ELASTIC'}:
            values += [k.co.y] + ([prev.co.y] if prev else [])
            continue
        steps = min(int(5.0 * (k.co - prev.co).length), 32)
        values += [prev.co.y] if steps < 2 else \
            [fc.evaluate(prev.co.x + (k.co.x - prev.co.x) * j / steps) for j in range(steps + 1)]
    if not values:  # a curve with no keys: nothing drawn to map
        return 1.0, 0.0
    lo, hi = min(values), max(values)
    return (2.0 / (hi - lo), -lo - (hi - lo) / 2.0) if lo < hi else (1.0, -lo)


def display_mapping(fc, context, normalized, owner=None):
    """How the Graph Editor draws fc: (stored frame -> drawn frame, value scale, value offset); drawn value =
    (stored + offset) × scale. Time: the NLA tweaked strip's mapping (unchanged when not tweaking). owner: from
    curve_owners when there are many curves."""
    owner = owner or curve_owner(fc)
    time = owner.animation_data.nla_tweak_strip_time_to_scene if owner else IDENTITY[0]
    scale, offset = normalize_mapping(fc) if normalized else (unit_scale(fc, owner, context), 0.0)
    return time, scale, offset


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
    return lambda x, y: Vector(((x - x0) * sx, (y - y0) * sy))


def stored_frames(view2d, mapping, *xs):
    """Screen x -> stored (action) frame, through the NLA tweak mapping (linear: its slope and offset)."""
    t0, t1 = mapping[0](0.0), mapping[0](1.0)
    return [(view2d.region_to_view(x, 0.0)[0] - t0) / ((t1 - t0) or 1.0) for x in xs]


def key_points(view2d, fc, mapping, indices, coords=None):
    """{index: screen point} of fc's keys at the indices, where they are drawn (mapping: display_mapping). coords:
    key_coords(fc) if already read."""
    frames, values = coords or key_coords(fc)
    to_screen, (time, scale, offset) = screen_map(view2d), mapping
    return {i: to_screen(time(frames[i]), (values[i] + offset) * scale) for i in indices}


def keys_near(view2d, fc, x_lo, x_hi, mapping=IDENTITY, coords=None):
    """Indices of fc's keys drawn between two screen x's: keys are sorted by frame, so a binary search; what follows
    costs what is near, though reading the keys goes over the whole curve (once: pass coords on)."""
    frames = (coords or key_coords(fc))[0]
    lo, hi = sorted(stored_frames(view2d, mapping, x_lo, x_hi))
    return range(bisect.bisect_left(frames, lo - 1e-6), bisect.bisect_right(frames, hi + 1e-6))


def keys_in_brush(view2d, fc, center, r, preset='SMOOTH', mapping=IDENTITY, band=False, coords=None):
    """[(key index, weight)] of fc's keys inside the brush, at the screen points where they are drawn (mapping:
    display_mapping). band: by the sideways (time) distance only, for the Time brushes: where the mouse is above
    or below the curve does not change how much it moves."""
    coords = coords or key_coords(fc)
    pts = key_points(view2d, fc, mapping, keys_near(view2d, fc, center.x - r, center.x + r, mapping, coords), coords)
    dist = ((i, abs(p.x - center.x) if band else (p - center).length) for i, p in pts.items())
    return [(i, falloff(d / r, preset)) for i, d in dist if d < r]


def segment_distance(p, a, b):
    """Screen distance from p to the segment a-b."""
    ab = b - a
    t = 0.0 if ab.length_squared == 0 else min(max((p - a).dot(ab) / ab.length_squared, 0.0), 1.0)
    return (p - (a + ab * t)).length
