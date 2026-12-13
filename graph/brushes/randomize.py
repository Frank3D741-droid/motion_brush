"""Randomize."""
from mathutils import Vector, noise

from ..keys import shift_value
from ..view import IDENTITY, keys_in_brush
from .base import DabBrush

NOISE_PEAK = 0.89  # mathutils.noise PERLIN_NEW stays within ±0.89


def bump(frame, width, seed):
    """The noise at a key's frame, about -1 .. 1, as the Noise F-Curve modifier: time / width along one axis, the
    seed (its Phase) along the other, 0.618 added so whole frames are not the noise's zero points (fmodifier.cc)."""
    value = noise.noise(Vector((frame / width + 0.618, seed, 0.0)), noise_basis='PERLIN_NEW') / NOISE_PEAK
    return value


def dab_randomize(view2d, fc, center, r, strength, preset='SMOOTH', width=1.0, seed=0.5, mapping=IDENTITY):
    """Add noise to each key in the brush, up to 0.1 × the brush radius in value units: the same noise for the
    whole stroke (one seed), so going over a part again makes the same bumps higher; a new stroke, new bumps.
    `width`: how wide one bump is (frames), as the Noise modifier's Scale."""
    drawn = abs(view2d.region_to_view(center.x, center.y + r)[1] - view2d.region_to_view(center.x, center.y)[1])
    reach = drawn / mapping[1]  # the brush radius in drawn units, back to stored units
    kps = fc.keyframe_points
    for i, w in keys_in_brush(view2d, fc, center, r, preset, mapping):
        shift_value(kps[i], bump(kps[i].co.x, width, seed) * reach * 0.1 * strength * w)


class Randomize(DabBrush):
    ident = 'RANDOMIZE'

    def apply(self, args, s, mapping):
        dab_randomize(*args, s.noise_width, self.seed, mapping)
