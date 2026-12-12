"""Randomize: jitter keys in the view plane."""
import math
import random

from mathutils import Vector

from .shared.base import DabBrush
from .shared.screen import in_brush, move_world, world_radius


def dab_randomize(region, key_path, center, r, strength):
    rot = region.data.view_rotation
    for f, w in in_brush(region, key_path, center, r):
        p = key_path.world(f)
        a = random.uniform(0, 2 * math.pi)
        move_world(key_path, f, rot @ Vector((math.cos(a), math.sin(a), 0)) *
                   (world_radius(region, center, r, p) * 0.1 * strength * w))


class Randomize(DabBrush):
    def dab(self, context, key_path, center, r, strength):
        dab_randomize(self.stroke.region, key_path, center, r, strength)
