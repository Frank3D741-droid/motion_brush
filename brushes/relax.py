"""Relax: even out the key spacing along the path (constant speed, shape kept)."""
from .shared.slide import SlideDabBrush, dab_relax


class Relax(SlideDabBrush):
    def slide_dab(self, key_path, start_path, center, r, strength):
        dab_relax(self.stroke.region, key_path, start_path, center, r, strength)
