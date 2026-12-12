"""Keys moved onto a line or shape: the handles that follow it, the preview, and writing them."""
import functools

from ..runs import consecutive_runs
from .keys import shift_value
from .view import IDENTITY, key_coords, screen_map


FIT_SAMPLES = 24  # points of the drawn line read per interval between two keys


@functools.lru_cache(maxsize=1024)
def bernstein(t):
    """The four cubic Bezier weights at t; the fits read the same few t again and again."""
    return (1 - t) ** 3, 3 * (1 - t) ** 2 * t, 3 * (1 - t) * t ** 2, t ** 3


def fit_values(y0, y1, rows):
    """The two handle values of a segment from value y0 to y1 that follow the points rows [(s, value)], s = 0..1
    along the segment. The handles sit a third and two thirds of the way, so the curve is y(s) = Bernstein(s) over
    (y0, a, b, y1): a and b by least squares. None when the points do not decide them."""
    terms = [(*bernstein(t), v) for t, v in rows]
    rest = [(b1, b2, v - (c0 * y0 + c3 * y1)) for c0, b1, b2, c3, v in terms]
    a11 = sum(b1 ** 2 for b1, _, _ in rest)
    a12 = sum(b1 * b2 for b1, b2, _ in rest)
    a22 = sum(b2 ** 2 for _, b2, _ in rest)
    r1 = sum(b1 * d for b1, _, d in rest)
    r2 = sum(b2 * d for _, b2, d in rest)
    det = a11 * a22 - a12 * a12
    return None if len(rows) < 2 or abs(det) < 1e-9 else ((r1 * a22 - r2 * a12) / det, (a11 * r2 - a12 * r1) / det)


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
    return [to_screen(time(frames[i]), (v + offset) * scale) for i, v in targets.items()]


def merged_previews(made):
    """made: one (runs, marks) per curve -> all the runs, all the marks."""
    return [run for runs, _ in made for run in runs], [mark for _, marks in made for mark in marks]


def target_runs(view2d, fc, targets, fits, mapping=IDENTITY, n=8):
    """What the moved keys will give fc, as screen polylines (one per run of consecutive moved keys): the Bezier
    segments between the keys with the fitted handles, n points each (a straight segment where there is no fit)."""
    time, scale, offset = mapping
    frames, to_screen = key_coords(fc)[0], screen_map(view2d)

    def segment(i):
        a, b = fits.get(i, (None, None))
        a = targets[i] + (targets[i + 1] - targets[i]) / 3.0 if a is None else a
        b = targets[i + 1] - (targets[i + 1] - targets[i]) / 3.0 if b is None else b
        bezier = lambda t: ((1 - t) ** 3 * targets[i] + 3 * (1 - t) ** 2 * t * a + 3 * (1 - t) * t ** 2 * b
                            + t ** 3 * targets[i + 1])
        return [to_screen(time(frames[i] + t * (frames[i + 1] - frames[i])), (bezier(t) + offset) * scale)
                for t in (j / n for j in range(n + 1))]

    return [[p for i in run[:-1] for p in segment(i)] for run in consecutive_runs(targets) if len(run) > 1]
