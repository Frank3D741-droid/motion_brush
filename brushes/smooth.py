"""Smooth: pull each key toward the midpoint of its neighbour keys."""
from .shared.base import DabBrush, dab_smooth


class Smooth(DabBrush):
    def dab(self, context, key_path, center, r, strength):
        dab_smooth(self.stroke.region, key_path, center, r, strength)
