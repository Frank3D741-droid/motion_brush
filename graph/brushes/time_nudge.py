"""Time Nudge: keys keep their frames and take the curve's value from another time."""
import math

from ...falloff import swept
from ..keys import shift_value
from ..view import IDENTITY, key_coords, key_points, keys_near, stored_frames
from .base import DabBrush


def snapshot(fc, lo, hi, step=0.1):
    """The curve as it is now, sampled every `step` frames over lo .. hi (cycles and extrapolation included):
    Time Nudge reads the curve of the press while it changes it. Kept only for the stroke."""
    lo = math.floor(lo)  # whole frames land on samples: a key read at its own frame gets its value back
    n = int((hi - lo) / step) + 2
    values = [fc.evaluate(lo + i * step) for i in range(n)]
    return lo, step, values


def sampled(snap, t):
    """The snapshot's value at time t, straight between samples; its end values past its range."""
    lo, step, values = snap
    u = min(max((t - lo) / step, 0.0), len(values) - 1.0)
    i = min(int(u), len(values) - 2)
    return values[i] + (values[i + 1] - values[i]) * (u - i)


def time_source(view2d, fc, mapping=IDENTITY, width_px=2000):
    """Time Nudge, at the press: (snapshot of the curve over the view ± a view width, {key: source time})
    for the stroke. Every dab reads the press's curve at the key's source time, so going back and forth within a
    stroke loses nothing (one resampling per stroke, not per dab). Kept only for the stroke."""
    low, high = sorted(stored_frames(view2d, mapping, -float(width_px), 2.0 * width_px))
    return snapshot(fc, low, high), {}


def move_source_times(fc, source, moved):
    """Set each key's source time (moved: [(key, new source time)]) and its value = the press's curve there."""
    snap, times = source
    kps = fc.keyframe_points
    for i, t in moved:
        times[i] = t
        shift_value(kps[i], sampled(snap, t) - kps[i].co.y)


def dab_time_nudge(view2d, fc, center, r, strength, preset='SMOOTH', last=None, source=None, mapping=IDENTITY):
    """Time Nudge: push the shape along time with the brush's sideways move from `last` to `center`: each key's
    source time moves back by strength × the falloff swept over it (time distance only, in frames). Swept, not
    sampled at the dab: moving the mouse back to where it was puts every key back exactly. source: a function
    giving the stroke's (snapshot, source times), called only when keys are near (the snapshot costs)."""
    if last is None or source is None:
        return
    a, b = stored_frames(view2d, mapping, 0.0, 1.0)  # stored frames per pixel
    low, high = min(last.x, center.x) - r, max(last.x, center.x) + r
    points = key_points(view2d, fc, mapping, keys_near(view2d, fc, low, high, mapping))
    if not points:
        return
    frames, stroke_source = key_coords(fc)[0], source()
    times = stroke_source[1]

    def new_time(i, x):
        passed = swept((x - last.x) / r, preset) - swept((x - center.x) / r, preset)
        time = times.get(i, frames[i]) - strength * (b - a) * r * passed
        return time

    move_source_times(fc, stroke_source, [(i, new_time(i, p.x)) for i, p in points.items()])


class TimeNudge(DabBrush):
    ident = 'TIME_NUDGE'
    band = True  # by time distance only, drawn as a band

    def __init__(self, op, invert):
        super().__init__(op, invert)
        self.sources = {}  # {curve pointer: (snapshot, source times)}

    def source_of(self, fc, mapping):
        """A function giving fc's press-time curve and source times, made the first time a key of fc is near the
        brush: a curve the stroke never reaches costs nothing."""
        def get():
            key = fc.as_pointer()
            if key not in self.sources:
                self.sources[key] = time_source(self.v2d, fc, mapping, self.op.region.width)
            return self.sources[key]
        return get

    def apply(self, args, s, mapping):
        dab_time_nudge(*args, self.last, self.source_of(args[1], mapping), mapping)
