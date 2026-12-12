"""Simplify: remove the key whose removal changes the path least, one key per dab."""
from .shared.base import DabBrush
from .shared.screen import in_brush, keys_with_neighbours, seg_dist, world_radius


def dab_simplify(region, key_path, center, r, strength):
    nb = keys_with_neighbours(key_path)
    cost = [(seg_dist(key_path.world(f), key_path.world(nb[f][0]), key_path.world(nb[f][1])), f)
            for f, _ in in_brush(region, key_path, center, r)
            if f in nb and f not in (key_path.cycle or ()) and key_path.removable(f)]
    if cost:
        c, f = min(cost)
        if c <= world_radius(region, center, r, key_path.world(f)) * strength:
            key_path.remove(f)


class Simplify(DabBrush):
    def dab(self, context, key_path, center, r, strength):
        dab_simplify(self.stroke.region, key_path, center, r, strength)
