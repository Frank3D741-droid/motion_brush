"""Extend: new keys along a line drawn from a curve's end."""
from ..settings import settings
from ..view import IDENTITY, key_points, screen_map
from .base import LineBrush
from .y_snap import along_time, line_height


def curve_ends(view2d, fc, center, r, mapping=IDENTITY):
    """Extend, at the press: [(index, direction)] of fc's first key (direction -1) and last key (+1) drawn inside the
    brush."""
    n = len(fc.keyframe_points)
    ends = [(0, -1), (n - 1, 1)] if n > 1 else [(0, 1)] if n else []
    points = key_points(view2d, fc, mapping, {i for i, _ in ends})
    under = [(i, d) for i, d in ends if (points[i] - center).length < r]
    return under


def extend_curve(view2d, fc, line, end, direction, mapping=IDENTITY):
    """Extend, on release: one new key per whole (action) frame past the end key, outward while the drawn line
    (starting at the end key) reaches that frame; its value = the line's height there. Existing keys stay."""
    time, scale, offset = mapping
    kps, to_screen = fc.keyframe_points, screen_map(view2d)
    line = [key_points(view2d, fc, mapping, [end])[end]] + line
    f = kps[end].co.x + direction
    while True:
        x = to_screen(time(f), 0.0).x
        height = line_height(line, x)
        if height is None:
            return
        value = view2d.region_to_view(x, height)[1] / scale - offset
        kps.insert(f, value, options={'FAST'})
        f += direction


class Extend(LineBrush):
    ident = 'EXTEND'
    rings = 1  # Size picks the end keys, no strength
    ends = None  # [(curve, mapping, end key, direction)], picked at the press

    def pick_ends(self):
        size = settings().size
        return [(fc, mapping, i, d)
                for fc, mapping in self.op.curves
                for i, d in curve_ends(self.v2d, fc, self.op.mouse, size, mapping)]

    def update(self):
        if self.ends is None:
            self.ends = self.pick_ends()
        self.line = along_time(self.line or [], self.op.mouse.copy()) if self.ends else []

    def release(self):
        for fc, mapping, end, direction in self.ends:
            extend_curve(self.v2d, fc, self.line, end, direction, mapping)
            fc.update()
