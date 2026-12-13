"""Trim: drag a lasso; on release the keys inside are deleted, with the keys of the object's other channels at those
frames."""
from .shared.base import GestureBrush
from .shared.screen import screen


def crosses(a, b, p):
    """The ray from p to the right crosses the edge a-b."""
    if (a.y > p.y) == (b.y > p.y):
        return False
    left_of_edge = p.x < a.x + (p.y - a.y) * (b.x - a.x) / (b.y - a.y)
    return left_of_edge


def inside(poly, p):
    """Even-odd ray cast; the loop is closed implicitly."""
    if p is None:
        return False
    edges = zip(poly, poly[1:] + poly[:1])
    return sum(crosses(a, b, p) for a, b in edges) % 2 == 1


def can_trim(region, key_path, frame, lasso):
    if frame in key_path.protected or frame in (key_path.cycle or ()):
        return False
    can_go = key_path.removable(frame) and inside(lasso, screen(region, key_path.world(frame)))
    return can_go


def trim(region, key_path, lasso):
    before = set(key_path.sampled_frames())
    doomed = [f for f in key_path.sampled_frames() if can_trim(region, key_path, f, lasso)]
    for f in doomed:
        key_path.remove(f)
    key_path.cut_other_channels(before - set(key_path.sampled_frames()))


class Trim(GestureBrush):
    def move(self, context, event):
        if (self.stroke.pos - self.gesture[-1]).length >= 3.0:
            self.gesture.append(self.stroke.pos)

    def apply(self, key_path):
        if len(self.gesture) > 2:
            trim(self.stroke.region, key_path, self.gesture)
