"""Changing keys: values, handles, new keys, and putting them back."""
import bisect

from mathutils import Vector

from .view import key_coords

# fixed handle types: kept where they are, not recalculated by fc.update()
FIXED_HANDLES = {'FREE', 'ALIGNED'}

KEY_ATTRIBUTES = ("handle_left_type", "handle_right_type", "co", "handle_left", "handle_right", "interpolation",
                  "easing", "type", "back", "amplitude", "period", "select_control_point", "select_left_handle",
                  "select_right_handle")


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
    """Split the Bezier segment p0..p3 where its x = x (De Casteljau: repeated midpoints at parameter t).

        p1 o----------o p2          returns the five points the two halves need:
          /            \\              (p0's right handle, new key's left handle, NEW KEY,
      p0 o      x       o p3           new key's right handle, p3's left handle)

    Not mathutils.geometry.interpolate_bezier: that only samples points; the split needs the new handles.
    """
    def point(t):
        a, b, c = p0.lerp(p1, t), p1.lerp(p2, t), p2.lerp(p3, t)
        return a.lerp(b, t).lerp(b.lerp(c, t), t)

    low, high = 0.0, 1.0
    for _ in range(50):  # x runs one way along an F-Curve segment: bisection finds t
        middle = (low + high) / 2.0
        low, high = (middle, high) if point(middle).x < x else (low, middle)
    t = (low + high) / 2.0
    start_handle, across, end_handle = p0.lerp(p1, t), p1.lerp(p2, t), p2.lerp(p3, t)
    new_left, new_right = start_handle.lerp(across, t), across.lerp(end_handle, t)
    new_key = new_left.lerp(new_right, t)
    return start_handle, new_left, new_key, new_right, end_handle


def fix_handles(key):
    """Keep a key's handles where they are from now on (Free: auto handles would be recalculated for the new
    neighbour and bend the curve)."""
    key.handle_left_type = key.handle_right_type = 'FREE'


def insert_between(kps, i, frame, value):
    """A key inside the segment after key i - 1: Bezier segments are split exactly (their two keys' handles become
    Free), others get a key of the same interpolation."""
    a, b = kps[i - 1], kps[i]
    p0, p1, p2, p3 = a.co.copy(), a.handle_right.copy(), b.handle_left.copy(), b.co.copy()
    interpolation = a.interpolation
    bezier = interpolation == 'BEZIER' and p0.x <= p1.x <= p3.x and p0.x <= p2.x <= p3.x
    if bezier:
        fix_handles(a)
        fix_handles(b)
    kps.insert(frame, value, options={'FAST'})
    a, new, b = kps[i - 1], kps[i], kps[i + 1]
    new.interpolation = interpolation
    if not bezier:
        return
    start_handle, new_left, new_key, new_right, end_handle = bezier_at(p0, p1, p2, p3, frame)
    a.handle_right, b.handle_left = start_handle, end_handle
    new.co.y = new_key.y
    new.handle_left_type = new.handle_right_type = 'ALIGNED'
    new.handle_left, new.handle_right = new_left, new_right


def insert_past_end(fc, after_last, frame, value):
    """A key past the first / last key, on the extrapolated line, with handles along it."""
    kps = fc.keyframe_points
    end = kps[-1] if after_last else kps[0]
    side = 1.0 if after_last else -1.0
    gap = abs(frame - end.co.x)
    slope = (fc.evaluate(end.co.x + side) - end.co.y) * side  # the extrapolated line, before the key changes it
    handle = Vector((1.0, slope)) * (gap / 3.0)
    fix_handles(end)
    kps.insert(frame, value, options={'FAST'})
    end = kps[-2] if after_last else kps[1]
    new = kps[-1] if after_last else kps[0]
    if after_last:
        end.handle_right = end.co + handle
    else:
        end.handle_left = end.co - handle
        new.interpolation = end.interpolation
    new.handle_left_type = new.handle_right_type = 'ALIGNED'
    new.handle_left, new.handle_right = new.co - handle, new.co + handle


def insert_keeping_shape(fc, frame):
    """A key at frame that leaves the curve as it was drawn (other easings, Sine, Back ...: a key on the curve, close
    but not exact)."""
    kps = fc.keyframe_points
    frames = key_coords(fc)[0]
    i = bisect.bisect_left(frames, frame)
    if i < len(frames) and frames[i] == frame:
        return
    value = fc.evaluate(frame)
    if 0 < i < len(frames):
        insert_between(kps, i, frame, value)
    else:
        insert_past_end(fc, i == len(frames), frame, value)


def key_snapshot(fc):
    """Every key of fc as values, to put back when a stroke is cancelled."""
    def value(key, name):
        v = getattr(key, name)
        return v.copy() if isinstance(v, Vector) else v

    def values(key):
        return tuple(value(key, name) for name in KEY_ATTRIBUTES)

    snapshot = [values(key) for key in fc.keyframe_points]
    return snapshot


def restore_keys(fc, snapshot):
    kps = fc.keyframe_points
    if len(kps) != len(snapshot):  # Simplify / Complex changed the number of keys
        kps.clear()
        kps.add(len(snapshot))
    for k, values in zip(kps, snapshot):
        for name, v in zip(KEY_ATTRIBUTES, values):
            setattr(k, name, v)
    fc.update()
