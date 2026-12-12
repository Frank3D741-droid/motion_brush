"""Complex."""
import math
import random

from ..keys import insert_keeping_shape
from ..view import IDENTITY, key_coords, keys_in_brush, screen_map, stored_frames
from .base import DabBrush


def dab_complex(view2d, fc, center, r, strength, preset='SMOOTH', mapping=IDENTITY):
    """Add a key on the curve as drawn, its shape kept (insert_keeping_shape); each dab adds one with chance =
    strength. Between keys: the widest gap (at least 2 frames) with an end in the brush, at its middle whole frame.
    Where none (keys on every frame, or no key in the brush): past the first / last key, the whole frame nearest to
    it whose point on the extrapolated line is in the brush (the line grows key by key from its end). Keys stay on
    whole frames: where every frame has one, nothing is added."""
    if random.random() > strength:
        return
    kps = fc.keyframe_points
    if not kps:
        return
    frames = key_coords(fc)[0]
    inside = {i for i, _ in keys_in_brush(view2d, fc, center, r, preset, mapping)}
    gaps = [(frames[i + 1] - frames[i], i) for i in range(len(frames) - 1)
            if (i in inside or i + 1 in inside) and frames[i + 1] - frames[i] >= 2]
    if gaps:
        i = max(gaps)[1]
        insert_keeping_shape(fc, float(round((frames[i] + frames[i + 1]) / 2)))
        return
    lo, hi = sorted(stored_frames(view2d, mapping, center.x - r, center.x + r))
    to_screen, (time, scale, offset) = screen_map(view2d), mapping
    reached = [f for f in range(math.ceil(lo), math.floor(hi) + 1)
               if (f > frames[-1] or f < frames[0])
               and (to_screen(time(f), (fc.evaluate(f) + offset) * scale) - center).length < r]
    if reached:
        insert_keeping_shape(fc, float(min(reached, key=lambda f: min(abs(f - frames[-1]), abs(f - frames[0])))))


class Complex(DabBrush):
    ident = 'COMPLEX'

    def apply(self, args, s, mapping):
        dab_complex(*args, mapping)
