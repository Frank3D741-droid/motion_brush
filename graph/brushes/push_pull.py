"""Push Pull."""
from ..keys import shift_value
from ..view import IDENTITY, keys_in_brush
from .base import DabBrush


def dab_push_pull(view2d, fc, center, r, strength, preset='SMOOTH', pull=False, mapping=IDENTITY):
    """Push Pull, as Blender's Push Pull (keyframes_general.cc push_pull_fcurve_segment): the keys in the brush,
    against the straight line between the nearest keys outside it on each side (the curve's end key when there is
    none): each key's distance from the line × (1 + 0.1 × strength × falloff) (push: the bumps grow), or
    × (1 − ...) with pull (invert: toward the line)."""
    inside = keys_in_brush(view2d, fc, center, r, preset, mapping)
    kps = fc.keyframe_points
    if not inside:
        return
    first, last = min(i for i, _ in inside), max(i for i, _ in inside)
    left, right = kps[max(first - 1, 0)].co.copy(), kps[min(last + 1, len(kps) - 1)].co.copy()
    if right.x == left.x:
        return
    k = (-0.1 if pull else 0.1) * strength
    for i, w in inside:
        line = left.y + (right.y - left.y) * (kps[i].co.x - left.x) / (right.x - left.x)
        shift_value(kps[i], (kps[i].co.y - line) * k * w)


class PushPull(DabBrush):
    ident = 'PUSH_PULL'

    def apply(self, args, s, mapping):
        dab_push_pull(*args, self.invert, mapping)
