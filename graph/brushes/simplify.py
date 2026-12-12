"""Simplify."""
from ..view import IDENTITY, key_points, keys_in_brush, segment_distance
from .base import DabBrush


def dab_simplify(view2d, fc, center, r, strength, preset='SMOOTH', mapping=IDENTITY):
    """Remove the key in the brush whose removal changes the drawn curve least (its distance to the line between
    its neighbours), if that is within the brush radius × strength; one key per dab; never the curve's first or
    last key. As Motion Brush's Simplify, measured on screen (the curve as drawn)."""
    kps = fc.keyframe_points
    inside = [i for i, _ in keys_in_brush(view2d, fc, center, r, preset, mapping) if 0 < i < len(kps) - 1]
    pts = key_points(view2d, fc, mapping, {j for i in inside for j in (i - 1, i, i + 1)})
    cost = [(segment_distance(pts[i], pts[i - 1], pts[i + 1]), i) for i in inside]
    if cost and min(cost)[0] <= r * strength:
        kps.remove(kps[min(cost)[1]])


class Simplify(DabBrush):
    ident = 'SIMPLIFY'

    def apply(self, args, s, mapping):
        dab_simplify(*args, mapping)
