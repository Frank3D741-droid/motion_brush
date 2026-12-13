"""Ease and Dynamic: the keys between two frames take a curve."""
import math

from ..fit import (
    FIT_SAMPLES,
    fit_values,
    merged_previews,
    target_marks,
    target_runs,
    write_targets,
)
from ..settings import settings
from ..view import IDENTITY, key_coords, stored_frames
from .base import LineBrush

# Ease / Dynamic parameters the mouse wheel changes while drawing: the first one with the wheel, the second with
# Shift+wheel: (property, label, step, lowest)
EASING_PARAMS = {
    ('EASE', 'S_CURVE'): [("ease_sharpness", "Sharpness", 0.5, 0.01)],
    ('EASE', 'POWER'): [("ease_power", "Power", 0.5, 1.0)],
    ('DYNAMIC', 'BACK'): [("back_overshoot", "Overshoot", 0.25, 0.0)],
    ('DYNAMIC', 'ELASTIC'): [("elastic_amplitude", "Amplitude", 0.25, 1.0), ("elastic_period", "Period", 0.02, 0.02)],
}


# ---- the shapes: 0..1 along the span -> 0..1

def ease_blend(x, bend, sharpness):
    """Blender's Ease (keyframes_general.cc ease_fcurve_segment): x in -1 .. 1 across the span -> 0 .. 1, an S
    curve (x' / sqrt(1 + x'^2), x' = (x + bend) × sharpness), stretched so the ends are exactly 0 and 1."""
    def sigmoid(u):
        v = (u + bend) * sharpness
        return (v / math.sqrt(1.0 + v * v) + 1.0) * 0.5

    low, high = sigmoid(-1.0), sigmoid(1.0)
    return (sigmoid(x) - low) / (high - low)


def gesture_bend(line, px_per_unit=100.0):
    """Ease: the Curve Bend from the gesture's up / down: the mouse's height above the press / 100 px, -1 .. 1
    (sideways is the span). Up and down give the two eases."""
    height = line[-1].y - line[0].y
    return min(max(height / px_per_unit, -1.0), 1.0)


def bounce_out(t):
    """Penner's bounce: 0 -> 1 with the bounces on the way (Blender's Bounce)."""
    if t < 1 / 2.75:
        return 7.5625 * t * t
    if t < 2 / 2.75:
        t -= 1.5 / 2.75
        return 7.5625 * t * t + 0.75
    if t < 2.5 / 2.75:
        t -= 2.25 / 2.75
        return 7.5625 * t * t + 0.9375
    t -= 2.625 / 2.75
    return 7.5625 * t * t + 0.984375


def elastic_in(t, amplitude, period):
    """Penner's elastic, in: 0 -> 1 (amplitude 1 or more, period as a share of the span)."""
    if t <= 0.0 or t >= 1.0:
        return min(max(t, 0.0), 1.0)
    if amplitude <= 1.0:
        s = period / 4.0
    else:
        s = period / (2.0 * math.pi) * math.asin(1.0 / amplitude)
    swing = math.sin((t - 1.0 - s) * 2.0 * math.pi / period)
    value = -(max(amplitude, 1.0) * 2.0 ** (10.0 * (t - 1.0)) * swing)
    return value


def with_direction(f_in, direction):
    """A curve 0 -> 1 given as its In (slow start) form, in the direction asked: In, Out (mirrored) or In-Out."""
    def out(t):
        return 1.0 - f_in(1.0 - t)

    def in_out(t):
        if t < 0.5:
            return f_in(2.0 * t) / 2.0
        return 1.0 - f_in(2.0 * (1.0 - t)) / 2.0

    if direction == 'OUT':
        return out
    if direction == 'IN_OUT':
        return in_out
    return f_in


def ease_shape(kind, direction, power, bend, sharpness):
    """Ease: the curve of the chosen type."""
    if kind == 'S_CURVE':
        return lambda t: ease_blend(t * 2.0 - 1.0, bend, sharpness)
    ins = {
        'POWER': lambda t: t ** power,
        'SINE': lambda t: 1.0 - math.cos(t * math.pi / 2.0),
        'EXPO': lambda t: 0.0 if t <= 0.0 else 2.0 ** (10.0 * (t - 1.0)),
        'CIRC': lambda t: 1.0 - math.sqrt(max(1.0 - t * t, 0.0)),
    }
    return with_direction(ins[kind], direction)


def dynamic_shape(kind, direction, overshoot, amplitude, period):
    """Dynamic: the curve of Back, Bounce or Elastic."""
    ins = {
        'BACK': lambda t: t * t * ((overshoot + 1.0) * t - overshoot),
        'BOUNCE': lambda t: 1.0 - bounce_out(1.0 - t),
        'ELASTIC': lambda t: elastic_in(t, amplitude, period),
    }
    return with_direction(ins[kind], direction)


# ---- the shape written onto a curve

def span_targets(view2d, fc, line, shape, mapping=IDENTITY):
    """Ease / Dynamic: ({key index: its value} of the keys between the press frame and the release frame (the
    gesture's sideways part), the curve's value at a frame: the shape from the curve's value at one end to its value
    at the other)."""
    a, b = sorted(stored_frames(view2d, mapping, line[0].x, line[-1].x))
    if b - a < 1e-6:
        return {}, None
    ya, yb = fc.evaluate(a), fc.evaluate(b)

    def value(f):
        return ya + (yb - ya) * shape((f - a) / (b - a))

    targets = {i: value(f) for i, f in enumerate(key_coords(fc)[0]) if a < f < b}
    return targets, value


def span_fits(fc, targets, value):
    """{i: (handle values)} for each pair of moved keys i, i + 1: handles that make the curve between them follow
    the shape (fit_values over the shape's points in between)."""
    frames = key_coords(fc)[0]
    steps = [j / FIT_SAMPLES for j in range(1, FIT_SAMPLES)]

    def fit(i):
        span = frames[i + 1] - frames[i]
        at_steps = ((t, frames[i] + t * span) for t in steps)
        rows = [(t, value(frame)) for t, frame in at_steps]
        return fit_values(targets[i], targets[i + 1], rows)

    fits = ((i, fit(i)) for i in targets if i + 1 in targets)
    return {i: handles for i, handles in fits if handles}


def ease_span(view2d, fc, line, shape, mapping=IDENTITY):
    """Ease / Dynamic, on release: the keys between the press frame and the release frame take the shape's values and
    their handles are fitted to the shape between them (as y_snap does to a line), the side of the first and last
    moved key that faces away gets a Vector handle. Values and handles only, frames stay."""
    targets, value = span_targets(view2d, fc, line, shape, mapping)
    fits = span_fits(fc, targets, value) if targets else {}
    write_targets(fc.keyframe_points, targets, fits)


def span_preview(view2d, fc, line, shape, mapping=IDENTITY):
    """What ease_span will give fc: (screen polylines of the curve between the moved keys, the moved keys' new
    places)."""
    targets, value = span_targets(view2d, fc, line, shape, mapping)
    if not targets:
        return [], []
    runs = target_runs(view2d, fc, targets, span_fits(fc, targets, value), mapping)
    return runs, target_marks(view2d, fc, targets, mapping)


# ---- the wheel

def easing_params(s, brush):
    """The parameters the wheel changes for the current type of Ease / Dynamic."""
    kind = s.ease_type if brush == 'EASE' else s.dynamic_type
    return EASING_PARAMS.get((brush, kind), [])


def wheel_adjust(s, brush, up, shift):
    """One wheel step on the first parameter of the type (Shift: the second, when it has one). False when the type
    has none."""
    params = easing_params(s, brush)
    if not params:
        return False
    name, _, step, lowest = params[1 if shift and len(params) > 1 else 0]
    value = getattr(s, name) + (step if up else -step)
    setattr(s, name, max(lowest, value))
    return True


class Ease(LineBrush):
    ident = 'EASE'
    easing = True

    def shape(self):
        s = settings()
        shape = ease_shape(s.ease_type, s.ease_direction, s.ease_power, gesture_bend(self.line), s.ease_sharpness)
        return shape

    def update(self):
        self.line = (self.line or [self.op.mouse.copy()])[:1] + [self.op.mouse.copy()]
        shape = self.shape()
        made = [span_preview(self.v2d, fc, self.line, shape, m) for fc, m in self.op.curves]
        self.preview, self.marks = merged_previews(made)

    def release(self):
        for fc, mapping in self.op.curves:
            ease_span(self.v2d, fc, self.line, self.shape(), mapping)
            fc.update()

    def wheel(self, up, shift):
        changed = wheel_adjust(settings(), self.ident, up, shift)
        if changed:
            self.update()
        return changed

    def option(self, shift):
        self.op.next_easing(self.ident, shift)


class Dynamic(Ease):
    ident = 'DYNAMIC'

    def shape(self):
        s = settings()
        return dynamic_shape(s.dynamic_type, s.dynamic_direction, s.back_overshoot, s.elastic_amplitude,
                             s.elastic_period)
