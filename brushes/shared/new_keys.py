"""Shared by Extend and Overshoot: new keys along a drawn stroke, and the base class of the two brushes."""
from bisect import bisect_right
from itertools import pairwise
import math
import time

from ...constants import timing_prop
from ...properties import user_settings, file_settings
from .base import Brush
from .screen import view_point
from .start_path import cumlen, point_at
from ...measure import measure_keys


def interp(xs, ys, x):
    """Piecewise-linear y(x) for increasing xs."""
    i = min(max(bisect_right(xs, x) - 1, 0), len(xs) - 2)
    span = xs[i + 1] - xs[i]
    return ys[i] + (ys[i + 1] - ys[i]) * ((x - xs[i]) / span if span else 1.0)


def put_keys(key_path, f_ref, keys):
    """Key world points [(frame, point)], mapped to channels through key f_ref's J."""
    w_ref, l_ref, j_ref = key_path.world(f_ref), key_path.location[f_ref].copy(), key_path.jacobian[f_ref].copy()
    for f, p in keys:
        loc = l_ref + j_ref.inverted_safe() @ (p - w_ref)
        key_path.write(f, loc)
        key_path.start_world[f], key_path.start_location[f], key_path.jacobian[f] = p.copy(), loc.copy(), j_ref.copy()


def path_frames(key_path):
    """Key frames plus every whole frame between the first and the last key (frames with or without a key)."""
    fr = key_path.sampled_frames()
    return sorted(set(fr) | {float(f) for f in range(math.ceil(fr[0]), math.floor(fr[-1]) + 1)})


def ensure_key(context, key_path, f):
    """Key frame f with its current (interpolated) value if it has no key yet: the path is unchanged."""
    if f not in key_path.location:
        measure_keys(context, key_path, [f])
        key_path.write(f, key_path.location[f])
        key_path.flush()


def end_speed(key_path, f_end, step):
    """World speed (m/frame) over the last two key intervals arriving at f_end (step 1: from before it, -1: after)."""
    fr = [f for f in key_path.sampled_frames() if (f - f_end) * step <= 0][::step]
    tail = fr[-3:]
    gaps = [(key_path.world(b) - key_path.world(a)).length / abs(b - a) for a, b in pairwise(tail)]
    return sum(gaps) / len(gaps) if gaps else 0.0


def extend_points(region, stroke_trail, end_world, timing, fps, time_scale, n_shape, speed):
    """World points of the new keys (one per frame) along the stroke, drawn on the view plane through the end
    key and shifted so the stroke starts on it. samples: [(seconds, region xy)]."""
    if len(stroke_trail) < 2:
        return []
    origin = view_point(region, stroke_trail[0][1], end_world)
    pts = [view_point(region, xy, end_world) - origin + end_world for _, xy in stroke_trail]
    lens = cumlen(pts)
    if lens[-1] < 1e-6:
        return []
    if timing == 'HAND':
        ts = [t - stroke_trail[0][0] for t, _ in stroke_trail]
        n = int(ts[-1] * fps / time_scale)
        ds = [interp(ts, lens, k * time_scale / fps) for k in range(1, n + 1)]
    elif timing == 'CONTINUE':
        ds = [speed * k for k in range(1, int(lens[-1] / speed) + 1)] if speed > 1e-6 else []
    else:
        ds = [lens[-1] * k / n_shape for k in range(1, n_shape + 1)]
    return [point_at(pts, lens, d) for d in ds]


class NewKeysBrush(Brush):
    def press(self, context, event):
        self.stroke_trail = [(time.perf_counter(), self.stroke.start.copy())]  # [(seconds, region xy)]

    def move(self, context, event):
        if (self.stroke.pos - self.stroke_trail[-1][1]).length >= 1.0:
            self.stroke_trail.append((time.perf_counter(), self.stroke.pos.copy()))

    def release(self, context):
        self.stroke_trail.append((time.perf_counter(), self.stroke.pos.copy()))
        self.add_keys(context)

    def add_keys(self, context):
        """Write the new keys."""

    def new_points(self, context, key_path, f, step):
        """World points of the new keys along the drawn stroke from key f (this brush's own Timing)."""
        render = context.scene.render
        setting = lambda name: getattr(user_settings(), timing_prop(self.stroke.brush, name))
        return extend_points(self.stroke.region, self.stroke_trail, key_path.point(f), setting("timing"),
                             render.fps / render.fps_base, setting("time_scale"), setting("frames"),
                             end_speed(key_path, f, step))

    def overlay(self, context):
        return dict(stroke=[xy for _, xy in self.stroke_trail])
