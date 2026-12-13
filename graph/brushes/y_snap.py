"""Y Snap: draw a line, the keys under it move onto it."""
import bisect
from itertools import pairwise

from ..fit import (
    FIT_SAMPLES,
    fit_values,
    merged_previews,
    target_marks,
    target_runs,
    write_targets,
)
from ..settings import settings
from ..view import IDENTITY, key_coords, key_points, keys_near, screen_map
from .base import LineBrush


def along_time(line, p):
    """A line drawn along time (Y Snap, Extend), one height per frame: its direction (left to right or right to left)
    is the first sideways move; moving back erases the line back to the mouse, then it goes on from there."""
    first = next((q.x for q in line if q.x != line[0].x), None)
    if first is None:
        return line + [p]
    d = 1.0 if first > line[0].x else -1.0
    kept = [q for q in line if (p.x - q.x) * d > 0] or line[:1]  # the line is monotonic: this is a prefix
    return kept + [p]


def line_height(line, x, slack=1.0):
    """The drawn line's screen height at screen x: the last segment drawn over x (drawing back over a part redoes
    it), straight between its points; None where the line does not reach. The mouse gives whole pixels and keys sit
    between them (a key's exact x is up to 1 px past its whole pixel): a pixel past an end still counts (the end's
    height)."""
    def covers(a, b):
        is_over = a.x != b.x and min(a.x, b.x) - slack <= x <= max(a.x, b.x) + slack
        return is_over

    spans = [(a, b) for a, b in pairwise(line) if covers(a, b)]
    if not spans:
        return None
    a, b = spans[-1]
    t = min(max((x - a.x) / (b.x - a.x), 0.0), 1.0)
    return a.y + (b.y - a.y) * t


def line_lookup(line, slack=0.0):
    """line_height(line, x, slack) for many x: a line drawn along time (monotonic in x, as Y Snap's and Line
    Project's) is read by bisection, any other line by the scan."""
    xs = [p.x for p in line]
    rising = all(m <= n for m, n in pairwise(xs))
    falling = all(m >= n for m, n in pairwise(xs))
    if len(line) < 2 or not (rising or falling):
        return lambda x: line_height(line, x, slack)
    points = line if rising else line[::-1]
    xs = xs if rising else xs[::-1]

    def at(x):
        if not xs[0] - slack <= x <= xs[-1] + slack:
            return None
        x = min(max(x, xs[0]), xs[-1])
        i = min(max(bisect.bisect_right(xs, x), 1), len(xs) - 1)
        a, b = points[i - 1], points[i]
        height = a.y if b.x == a.x else a.y + (b.y - a.y) * (x - a.x) / (b.x - a.x)
        return height

    return at


def snap_targets(view2d, fc, line, side, mapping):
    """{key index: its value on the line} of the keys Y Snap / Line Project move: the keys whose frame the line
    reaches, on the chosen side of it."""
    _time, scale, offset = mapping
    coords, xs = key_coords(fc), [p.x for p in line]
    near = keys_near(view2d, fc, min(xs) - 2.0, max(xs) + 2.0, mapping, coords) if xs else range(0)
    points = key_points(view2d, fc, mapping, near, coords)
    at = line_lookup(line, 1.0)
    heights = {i: at(x) for i, (x, _) in points.items()}

    def on_side(i, height):
        if height is None:
            return False
        picked = side == 'BOTH' or (points[i].y < height) == (side == 'BELOW')
        return picked

    def value(i, height):
        return view2d.region_to_view(points[i].x, height)[1] / scale - offset

    targets = {i: value(i, height) for i, height in heights.items() if on_side(i, height)}
    return targets


def snap_fits(view2d, fc, line, mapping, targets):
    """{i: (handle values)} for each pair of keys i, i + 1 that both move onto the line: the handles that make the
    curve between them follow the drawn line (fit_values), by the values the keys will have."""
    time, scale, offset = mapping
    to_screen, at = screen_map(view2d), line_lookup(line)
    (_, v0), (_, v1) = view2d.region_to_view(0.0, 0.0), view2d.region_to_view(1000.0, 1000.0)
    frames = key_coords(fc)[0]
    steps = [j / FIT_SAMPLES for j in range(1, FIT_SAMPLES)]

    def stored_value(height):
        value = (v0 + height * (v1 - v0) / 1000.0) / scale - offset
        return value

    def rows(i):
        span = frames[i + 1] - frames[i]
        frame_at = ((t, frames[i] + t * span) for t in steps)
        heights = ((t, at(to_screen(time(frame), 0.0).x)) for t, frame in frame_at)
        rows = [(t, stored_value(height)) for t, height in heights if height is not None]
        return rows


    def fit(i):
        return fit_values(targets[i], targets[i + 1], rows(i))

    fits = ((i, fit(i)) for i in targets if i + 1 in targets)
    return {i: handles for i, handles in fits if handles}


def y_snap(view2d, fc, line, side='BOTH', mapping=IDENTITY):
    """Y Snap / Line Project, on release: the keys under the drawn line (their frame within the line's reach) on the
    chosen side move up or down onto it, as Motion Brush's Line Project: no size, no strength. Values only.
    Every curve shown is snapped: hide the others to snap one. The side of the first and last key of each run of
    snapped keys that faces away from the run gets a Vector handle: the curve outside keeps its shape (fc.update()
    recalculates the handles). Between two snapped keys the handles are fitted to the drawn line (least squares over
    its points in that interval), so the curve is what was drawn, also where the line has a peak between two frames;
    the keys stay on whole frames."""
    targets = snap_targets(view2d, fc, line, side, mapping)
    write_targets(fc.keyframe_points, targets, snap_fits(view2d, fc, line, mapping, targets))


def snap_overlay(view2d, fc, line, side, mapping=IDENTITY, n=8):
    """What y_snap will give fc: (screen polylines of the curve between the moved keys, where every moved key lands)."""
    targets = snap_targets(view2d, fc, line, side, mapping)
    fits = snap_fits(view2d, fc, line, mapping, targets)
    runs = target_runs(view2d, fc, targets, fits, mapping, n)
    return runs, target_marks(view2d, fc, targets, mapping)


class YSnap(LineBrush):
    ident = 'Y_SNAP'
    sided = True

    def update(self):
        self.line = along_time(self.line or [], self.op.mouse.copy())
        self.make_preview()

    def make_preview(self):
        """What the release will give each curve, made on mouse moves, not at every redraw."""
        side = settings().line_side
        made = [snap_overlay(self.v2d, fc, self.line, side, m) for fc, m in self.op.curves]
        self.preview, self.marks = merged_previews(made)

    def release(self):
        for fc, mapping in self.op.curves:
            y_snap(self.v2d, fc, self.line, settings().line_side, mapping)
            fc.update()

    def option(self, shift):
        self.op.next_side()
