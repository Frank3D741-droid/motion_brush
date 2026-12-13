"""Complex."""
import math
import random

from ..keys import insert_keeping_shape
from ..view import IDENTITY, key_coords, keys_in_brush, screen_map, stored_frames
from .base import DabBrush


def widest_gap(frames, inside):
    """Index of the key that starts the widest gap (2 frames or more) with an end in the brush, or None."""
    gaps = [(frames[i + 1] - frames[i], i) for i in range(len(frames) - 1) if i in inside or i + 1 in inside]
    wide = [gap for gap in gaps if gap[0] >= 2]
    if not wide:
        return None
    return max(wide)[1]


def frame_past_end(view2d, fc, frames, center, r, mapping):
    """The whole frame nearest to the first / last key whose point on the extrapolated line is in the brush, or
    None."""
    low, high = sorted(stored_frames(view2d, mapping, center.x - r, center.x + r))
    to_screen, (time, scale, offset) = screen_map(view2d), mapping

    def reached(f):
        if frames[0] <= f <= frames[-1]:
            return False
        point = to_screen(time(f), (fc.evaluate(f) + offset) * scale)
        return (point - center).length < r

    def from_end(f):
        return min(abs(f - frames[-1]), abs(f - frames[0]))

    candidates = (f for f in range(math.ceil(low), math.floor(high) + 1) if reached(f))
    return min(candidates, key=from_end, default=None)


def dab_complex(view2d, fc, center, r, strength, preset='SMOOTH', mapping=IDENTITY):
    """Add a key on the curve as drawn, its shape kept (insert_keeping_shape); each dab adds one with chance =
    strength. Between keys: the widest gap with an end in the brush, at its middle whole frame. Where none (keys on
    every frame, or no key in the brush): past the first / last key (the line grows key by key from its end). Keys
    stay on whole frames: where every frame has one, nothing is added."""
    if random.random() > strength:
        return
    if not fc.keyframe_points:
        return
    frames = key_coords(fc)[0]
    inside = {i for i, _ in keys_in_brush(view2d, fc, center, r, preset, mapping)}
    gap = widest_gap(frames, inside)
    if gap is not None:
        insert_keeping_shape(fc, float(round((frames[gap] + frames[gap + 1]) / 2)))
        return
    past = frame_past_end(view2d, fc, frames, center, r, mapping)
    if past is not None:
        insert_keeping_shape(fc, float(past))


class Complex(DabBrush):
    ident = 'COMPLEX'

    def apply(self, args, s, mapping):
        dab_complex(*args, mapping)
