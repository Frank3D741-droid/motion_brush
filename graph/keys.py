"""Changing keys: values, handles, new keys, and putting them back."""
import bisect

from mathutils import Vector

from .view import key_coords


# fixed handle types: kept where they are, not recalculated by fc.update()
FIXED_HANDLES = {'FREE', 'ALIGNED'}


def shift_value(key, dv):
    """Move a key's value; both handles move with it (the curve keeps its shape around the key). Fixed handles become
    Auto Clamped: kept, they keep their old slope on the moved key (Complex fixes them, flat on a flat curve: moved
    onto a slope, the curve steps at the key)."""
    if dv and {key.handle_left_type, key.handle_right_type} & FIXED_HANDLES:
        key.handle_left_type = key.handle_right_type = 'AUTO_CLAMPED'
    key.co.y += dv
    key.handle_left.y += dv
    key.handle_right.y += dv


def bezier_at(p0, p1, p2, p3, x):
    """De Casteljau split of a Bezier segment (2D points) where its x = x: the parameter found by bisection (x runs
    one way along an F-Curve segment). Returns (the start key's right handle, the new key's left handle, the new
    key, its right handle, the end key's left handle)."""
    def point(t):
        return p0.lerp(p1, t).lerp(p1.lerp(p2, t), t).lerp(p1.lerp(p2, t).lerp(p2.lerp(p3, t), t), t)

    lo, hi = 0.0, 1.0
    for _ in range(50):
        mid = (lo + hi) / 2.0
        lo, hi = (mid, hi) if point(mid).x < x else (lo, mid)
    t = (lo + hi) / 2.0
    a, b, c = p0.lerp(p1, t), p1.lerp(p2, t), p2.lerp(p3, t)
    d, e = a.lerp(b, t), b.lerp(c, t)
    return a, d, d.lerp(e, t), e, c


def fix_handles(key):
    """Keep a key's handles where they are from now on (Free: auto handles would be recalculated for the new
    neighbour and bend the curve)."""
    key.handle_left_type = key.handle_right_type = 'FREE'


def insert_keeping_shape(fc, frame):
    """A key at frame that leaves the curve as it was drawn: between two keys, a Bezier segment is split exactly
    (De Casteljau; its two keys' handles become Free), a Linear / Constant one gets a key of the same interpolation
    on it; past the first / last key, a key on the extrapolated line with handles along it. Other easings (Sine,
    Back ...) get a key on the curve, close but not exact."""
    kps = fc.keyframe_points
    frames = key_coords(fc)[0]
    i = bisect.bisect_left(frames, frame)
    if i < len(frames) and frames[i] == frame:
        return
    value = fc.evaluate(frame)
    if 0 < i < len(frames):
        a, b = kps[i - 1], kps[i]
        p0, p1, p2, p3 = a.co.copy(), a.handle_right.copy(), b.handle_left.copy(), b.co.copy()
        bezier = a.interpolation == 'BEZIER' and p0.x <= p1.x <= p3.x and p0.x <= p2.x <= p3.x
        interp = a.interpolation
        if bezier:
            fix_handles(a)
            fix_handles(b)
        kps.insert(frame, value, options={'FAST'})
        a, new, b = kps[i - 1], kps[i], kps[i + 1]
        new.interpolation = interp
        if bezier:
            right_of_a, left, mid, right, left_of_b = bezier_at(p0, p1, p2, p3, frame)
            a.handle_right, b.handle_left = right_of_a, left_of_b
            new.co.y = mid.y
            new.handle_left_type = new.handle_right_type = 'ALIGNED'
            new.handle_left, new.handle_right = left, right
        return
    end = kps[-1] if i == len(frames) else kps[0]
    side = 1.0 if i == len(frames) else -1.0
    gap = abs(frame - end.co.x)
    slope = (fc.evaluate(end.co.x + side) - end.co.y) * side  # the extrapolated line, before the key changes it
    along = Vector((1.0, slope)) * (gap / 3.0)
    fix_handles(end)
    kps.insert(frame, value, options={'FAST'})
    end = kps[-2] if side > 0 else kps[1]
    new = kps[-1] if side > 0 else kps[0]
    if side > 0:
        end.handle_right = end.co + along
    else:
        end.handle_left = end.co - along
        new.interpolation = end.interpolation
    new.handle_left_type = new.handle_right_type = 'ALIGNED'
    new.handle_left, new.handle_right = new.co - along, new.co + along


KEY_ATTRIBUTES = ("handle_left_type", "handle_right_type", "co", "handle_left", "handle_right", "interpolation",
                  "easing", "type", "back", "amplitude", "period", "select_control_point", "select_left_handle",
                  "select_right_handle")


def key_snapshot(fc):
    """Every key of fc as values, to put back when a stroke is cancelled."""
    value = lambda v: v.copy() if isinstance(v, Vector) else v
    return [tuple(value(getattr(k, a)) for a in KEY_ATTRIBUTES) for k in fc.keyframe_points]


def restore_keys(fc, snapshot):
    kps = fc.keyframe_points
    if len(kps) != len(snapshot):  # Simplify / Complex changed the number of keys
        kps.clear()
        kps.add(len(snapshot))
    for k, values in zip(kps, snapshot):
        for name, v in zip(KEY_ATTRIBUTES, values):
            setattr(k, name, v)
    fc.update()
