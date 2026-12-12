"""Trim: drag a lasso; on release keys inside are deleted, with the keys of the object's other channels at those frames."""
from .shared.base import GestureBrush
from .shared.screen import screen


def inside(poly, p):
    """Even-odd ray cast; the loop is closed implicitly."""
    return p is not None and sum(
        (a.y > p.y) != (b.y > p.y) and p.x < a.x + (p.y - a.y) * (b.x - a.x) / (b.y - a.y)
        for a, b in zip(poly, poly[1:] + poly[:1])) % 2 == 1


def trim(region, key_path, lasso):
    before = set(key_path.sampled_frames())
    for f in [f for f in key_path.sampled_frames()
              if f not in key_path.protected and f not in (key_path.cycle or ()) and key_path.removable(f)
              and inside(lasso, screen(region, key_path.world(f)))]:
        key_path.remove(f)
    key_path.cut_other_channels(before - set(key_path.sampled_frames()))


class Trim(GestureBrush):
    def move(self, context, event):
        if (self.stroke.pos - self.gesture[-1]).length >= 3.0:
            self.gesture.append(self.stroke.pos)

    def apply(self, key_path):
        if len(self.gesture) > 2:
            trim(self.stroke.region, key_path, self.gesture)
