"""Brush falloff curves, the same in the 3D view and the Graph Editor.

sculpt's Shape > falloff presets (blenkernel brush.cc, BKE_brush_curve_strength; p = 1 at center, 0 at edge).
"Custom" needs a CurveMapping, which add-ons cannot create."""
import functools
import itertools
import math

import bpy

FALLOFFS = [
    ('SMOOTH', "Smooth", "Full at the center, fading gently to the edge", 'SMOOTHCURVE', 0),
    ('SMOOTHER', "Smoother", "Like Smooth, flatter at the center and at the edge", 'SMOOTHCURVE', 1),
    ('SPHERE', "Sphere", "Strong over most of the brush, dropping sharply at the edge", 'SPHERECURVE', 2),
    ('ROOT', "Root", "Strong toward the edge, falling off late", 'ROOTCURVE', 3),
    ('SHARP', "Sharp", "Concentrated at the center", 'SHARPCURVE', 4),
    ('LINEAR', "Linear", "Fades evenly from the center to the edge", 'LINCURVE', 5),
    ('SHARPER', "Sharper", "Very concentrated at the center", 'SHARPCURVE', 6),
    ('INVSQUARE', "Inverse Square", "Strong near the center, falling off faster toward the edge",
     'INVERSESQUARECURVE', 7),
    ('CONSTANT', "Constant", "The same strength everywhere inside the brush", 'NOCURVE', 8),
]

FALLOFF_BY_NUMBER = {item[4]: item[0] for item in FALLOFFS}  # what the per-brush vectors keep -> the preset


def falloff_property(slot):
    """The Falloff of the current brush: slot = get / set of its entry in a per-brush vector (kept as the preset's
    number)."""
    return bpy.props.EnumProperty(
        name="Falloff",
        description="Brush falloff curve (sculpt's Shape presets), per brush",
        items=FALLOFFS,
        **slot,
    )


FALLOFF_CURVES = {
    'SMOOTH': lambda p: 3 * p * p - 2 * p ** 3,
    'SMOOTHER': lambda p: p ** 3 * (p * (p * 6 - 15) + 10),
    'SPHERE': lambda p: math.sqrt(max(2 * p - p * p, 0.0)),
    'ROOT': lambda p: math.sqrt(p),
    'SHARP': lambda p: p * p,
    'LINEAR': lambda p: p,
    'SHARPER': lambda p: p ** 4,
    'INVSQUARE': lambda p: p * (2 - p),
    'CONSTANT': lambda p: 1.0,
}


def falloff(x, preset='SMOOTH'):
    """Weight at x = distance / radius: the preset's curve, 0 from the edge on (Constant included)."""
    if x >= 1.0:
        return 0.0
    curve = FALLOFF_CURVES[preset]
    return curve(1.0 - max(x, 0.0))


@functools.cache
def falloff_sums(preset, n=512):
    """Running sums of the falloff across the brush, -1 .. 1 (distance / radius, signed), n steps (trapezoids)."""
    weights = [falloff(abs(-1.0 + 2.0 * i / n), preset) for i in range(n + 1)]
    steps = ((a + b) / n for a, b in itertools.pairwise(weights))
    return [0.0, *itertools.accumulate(steps)]


def swept(u, preset='SMOOTH'):
    """How much of the brush has passed a point at signed distance u (in radii) from its center: the falloff summed
    from -1 to u (0 before the brush, the whole falloff after it). A move's sweep = swept(before) - swept(after):
    it only depends on where the move starts and ends, so moving back to a place undoes exactly."""
    sums = falloff_sums(preset)
    n = len(sums) - 1
    t = (min(max(u, -1.0), 1.0) + 1.0) / 2.0 * n
    i = min(int(t), n - 1)
    return sums[i] + (sums[i + 1] - sums[i]) * (t - i)
