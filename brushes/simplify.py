"""Simplify: remove the key whose removal changes the path least, one key per dab."""
from ..segment import segment_distance
from .shared.base import DabBrush
from .shared.screen import in_brush, keys_with_neighbours, world_radius


def removal_cost(key_path, frame, neighbours):
    """How far the path moves when the key is gone."""
    before, after = neighbours[frame]
    cost = segment_distance(key_path.world(frame), key_path.world(before), key_path.world(after))
    return cost


def can_remove(key_path, frame, neighbours):
    if frame not in neighbours or frame in (key_path.cycle or ()):
        return False
    return key_path.removable(frame)


def dab_simplify(region, key_path, center, r, strength):
    neighbours = keys_with_neighbours(key_path)
    under = in_brush(region, key_path, center, r)
    costs = [(removal_cost(key_path, f, neighbours), f) for f, _ in under if can_remove(key_path, f, neighbours)]
    if not costs:
        return
    cost, frame = min(costs)
    if cost <= world_radius(region, center, r, key_path.world(frame)) * strength:
        key_path.remove(frame)


class Simplify(DabBrush):
    def dab(self, context, key_path, center, r, strength):
        dab_simplify(self.stroke.region, key_path, center, r, strength)
