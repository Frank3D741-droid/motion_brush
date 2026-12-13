"""Shared by Extend and Overshoot: new keys along a drawn stroke, and the base class of the two brushes."""
import math
import time
from itertools import pairwise

import numpy as np

from ...constants import timing_prop
from ...measure import measure_keys
from ...properties import user_settings
from .base import Brush
from .screen import view_point
from .start_path import cumlen, point_at


def put_keys(key_path, f_ref, keys):
    """Key world points [(frame, point)], mapped to channels through key f_ref's J."""
    w_ref = key_path.world(f_ref)
    l_ref, j_ref = key_path.location[f_ref].copy(), key_path.jacobian[f_ref].copy()
    for f, p in keys:
        location = l_ref + j_ref.inverted_safe() @ (p - w_ref)
        key_path.write(f, location)
        key_path.start_world[f] = p.copy()
        key_path.start_location[f] = location.copy()
        key_path.jacobian[f] = j_ref.copy()


def path_frames(key_path):
    """Key frames plus every whole frame between the first and the last key (frames with or without a key)."""
    frames = key_path.sampled_frames()
    whole = {float(f) for f in range(math.ceil(frames[0]), math.floor(frames[-1]) + 1)}
    return sorted(set(frames) | whole)


def ensure_key(context, key_path, f):
    """Key frame f with its current (interpolated) value if it has no key yet: the path is unchanged."""
    if f not in key_path.location:
        measure_keys(context, key_path, [f])
        key_path.write(f, key_path.location[f])
        key_path.flush()


def end_speed(key_path, f_end, step):
    """World speed (m/frame) over the last two key intervals arriving at f_end (step 1: from before it, -1: after)."""
    arriving = [f for f in key_path.sampled_frames() if (f - f_end) * step <= 0][::step]

    def speed(a, b):
        return (key_path.world(b) - key_path.world(a)).length / abs(b - a)

    gaps = [speed(a, b) for a, b in pairwise(arriving[-3:])]
    if not gaps:
        return 0.0
    return sum(gaps) / len(gaps)


def key_distances(stroke_trail, lens, timing, fps, time_scale, n_shape, speed):
    """Arc length along the stroke of every new key (one per frame)."""
    total = lens[-1]
    if timing == 'HAND':
        seconds = [t - stroke_trail[0][0] for t, _ in stroke_trail]
        count = int(seconds[-1] * fps / time_scale)
        times = (k * time_scale / fps for k in range(1, count + 1))
        return np.interp(list(times), seconds, lens).tolist()
    if timing == 'CONTINUE':
        count = int(total / speed) if speed > 1e-6 else 0
        return [speed * k for k in range(1, count + 1)]
    distances = [total * k / n_shape for k in range(1, n_shape + 1)]
    return distances


def extend_points(region, stroke_trail, end_world, timing, fps, time_scale, n_shape, speed):
    """World points of the new keys (one per frame) along the stroke, drawn on the view plane through the end
    key and shifted so the stroke starts on it. stroke_trail: [(seconds, region xy)]."""
    if len(stroke_trail) < 2:
        return []
    origin = view_point(region, stroke_trail[0][1], end_world)
    on_plane = (view_point(region, xy, end_world) for _, xy in stroke_trail)
    pts = [point - origin + end_world for point in on_plane]
    lens = cumlen(pts)
    if lens[-1] < 1e-6:
        return []
    distances = key_distances(stroke_trail, lens, timing, fps, time_scale, n_shape, speed)
    return [point_at(pts, lens, d) for d in distances]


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

    def timing_setting(self, name):
        value = getattr(user_settings(), timing_prop(self.stroke.brush, name))
        return value

    def new_points(self, context, key_path, f, step):
        """World points of the new keys along the drawn stroke from key f (this brush's own Timing)."""
        render = context.scene.render
        return extend_points(
            self.stroke.region,
            self.stroke_trail,
            key_path.point(f),
            self.timing_setting("timing"),
            render.fps / render.fps_base,
            self.timing_setting("time_scale"),
            self.timing_setting("frames"),
            end_speed(key_path, f, step),
        )

    def overlay(self, context):
        return {"stroke": [xy for _, xy in self.stroke_trail]}
