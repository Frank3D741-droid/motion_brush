"""Smooth."""
import math

from ..keys import shift_value
from ..view import IDENTITY, key_coords, keys_in_brush
from .base import DabBrush


def gaussian_kernel(width, sigma):
    """Blender's 1D Gaussian kernel (Smooth (Gaussian)): weights for the offsets 0 .. width frames, sigma relative
    to the width, normalized so that the weights of -width .. width add up to 1."""

    def bell(i):
        return math.exp(-(i / width) ** 2 / (2.0 * sigma * sigma))

    raw = [bell(i) for i in range(width + 1)]
    total = raw[0] + 2.0 * sum(raw[1:])
    return [w / total for w in raw]


def dab_smooth(view2d, fc, center, r, strength, preset='SMOOTH', width=6, sigma=0.33, mapping=IDENTITY):
    """Blend each key in the brush toward the Gaussian average of the curve around its frame, as Blender's
    Smooth (Gaussian): the curve sampled on whole frames, `width` frames to each side. Strength 1 at the brush center
    = one Smooth (Gaussian) with Factor 1; less toward the edge (falloff)."""
    kernel, kps = gaussian_kernel(width, sigma), fc.keyframe_points
    coords = frames, values = key_coords(fc)
    inside = keys_in_brush(view2d, fc, center, r, preset, mapping, coords=coords)
    needed = {round(frames[i]) + j for i, _ in inside for j in range(-width, width + 1)}
    curve = {f: fc.evaluate(f) for f in needed}  # each frame read once per dab (keys on every frame share them)

    def average(f):
        sides = sum(k * (curve[f + j] + curve[f - j]) for j, k in enumerate(kernel) if j)
        return sides + kernel[0] * curve[f]


    def toward_average(i):
        return average(round(frames[i])) - values[i]

    moves = [(i, w, toward_average(i)) for i, w in inside]
    for i, w, d in moves:  # all measured first, then moved: the order of the keys does not matter
        shift_value(kps[i], d * strength * w)


class Smooth(DabBrush):
    ident = 'SMOOTH'

    def apply(self, args, s, mapping):
        dab_smooth(*args, s.filter_width, s.sigma, mapping)
