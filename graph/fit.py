"""Keys moved onto a line or shape: the handles that follow it, the preview, and writing them."""
import functools

import numpy as np

from ..runs import consecutive_runs
from .keys import shift_value
from .view import IDENTITY, key_coords, screen_map

FIT_SAMPLES = 24  # points of the drawn line read per interval between two keys


@functools.lru_cache(maxsize=1024)
def bernstein(s):
    """The four cubic Bezier weights at s; the fits read the same few s again and again."""
    weights = (1 - s) ** 3, 3 * (1 - s) ** 2 * s, 3 * (1 - s) * s ** 2, s ** 3
    return weights


def fit_values(y0, y1, rows):
    """The handle values (a, b) that make the segment y0 -> y1 follow the points rows [(s, value)], s = 0..1:

        y0 o--a .... b--o y1     curve(s) = w0*y0 + w1*a + w2*b + w3*y1   (w: cubic Bezier weights at s)

    One equation per point, two unknowns: least squares. None when the points do not decide them."""
    if len(rows) < 2:
        return None
    weights = np.array([bernstein(s) for s, _ in rows])
    values = np.array([value for _, value in rows])
    from_keys = weights[:, 0] * y0 + weights[:, 3] * y1
    handle_weights = weights[:, 1:3]
    matrix = handle_weights.T @ handle_weights
    if abs(np.linalg.det(matrix)) < 1e-9:
        return None
    handles = np.linalg.solve(matrix, handle_weights.T @ (values - from_keys))
    return tuple(handles.tolist())


def write_targets(kps, targets, fits):
    """Move keys to their targets {index: value}, with Vector handles, then the fitted handles {i: (right, left)}
    between two moved neighbours."""
    for i, value in targets.items():
        shift_value(kps[i], value - kps[i].co.y)
        kps[i].handle_left_type = kps[i].handle_right_type = 'VECTOR'
    for i, (right, left) in fits.items():
        span = kps[i + 1].co.x - kps[i].co.x
        kps[i].handle_right_type = kps[i + 1].handle_left_type = 'FREE'
        kps[i].handle_right = (kps[i].co.x + span / 3.0, right)
        kps[i + 1].handle_left = (kps[i].co.x + 2.0 * span / 3.0, left)


def target_marks(view2d, fc, targets, mapping=IDENTITY):
    """Where every key that will move lands, as screen points: a key alone has no curve between moved keys to draw,
    but it still changes, so it is marked."""
    time, scale, offset = mapping
    frames, to_screen = key_coords(fc)[0], screen_map(view2d)

    def mark(i, value):
        return to_screen(time(frames[i]), (value + offset) * scale)

    marks = [mark(i, value) for i, value in targets.items()]
    return marks


def merged_previews(made):
    """made: one (runs, marks) per curve -> all the runs, all the marks."""
    runs = [run for curve_runs, _ in made for run in curve_runs]
    marks = [mark for _, curve_marks in made for mark in curve_marks]
    return runs, marks


def segment_handles(targets, fits, i):
    """The handle values of the segment after moved key i; a straight segment where there is no fit."""
    a, b = fits.get(i, (None, None))
    third = (targets[i + 1] - targets[i]) / 3.0
    a = targets[i] + third if a is None else a
    b = targets[i + 1] - third if b is None else b
    return a, b


def target_runs(view2d, fc, targets, fits, mapping=IDENTITY, n=8):
    """What the moved keys will give fc, as screen polylines (one per run of consecutive moved keys): the Bezier
    segments between the keys with the fitted handles, n points each."""
    time, scale, offset = mapping
    frames, to_screen = key_coords(fc)[0], screen_map(view2d)

    def segment(i):
        control = (targets[i], *segment_handles(targets, fits, i), targets[i + 1])
        for s in (j / n for j in range(n + 1)):
            value = sum(weight * y for weight, y in zip(bernstein(s), control))
            frame = frames[i] + s * (frames[i + 1] - frames[i])
            yield to_screen(time(frame), (value + offset) * scale)

    moved_runs = (run for run in consecutive_runs(targets) if len(run) > 1)

    def polyline(run):
        return [p for i in run[:-1] for p in segment(i)]

    polylines = [polyline(run) for run in moved_runs]
    return polylines
