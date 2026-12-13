"""Randomize: jitter keys in the view plane."""
import math
import random

from mathutils import Vector

from .shared.base import DabBrush
from .shared.screen import in_brush, move_world, world_radius


def dab_randomize(region, key_path, center, r, strength):
    rotation = region.data.view_rotation
    for f, w in in_brush(region, key_path, center, r):
        point = key_path.world(f)
        angle = random.uniform(0, 2 * math.pi)
        direction = rotation @ Vector((math.cos(angle), math.sin(angle), 0))
        amount = world_radius(region, center, r, point) * 0.1 * strength * w
        move_world(key_path, f, direction * amount)


class Randomize(DabBrush):
    def dab(self, context, key_path, center, r, strength):
        dab_randomize(self.stroke.region, key_path, center, r, strength)
