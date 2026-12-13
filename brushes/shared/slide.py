"""Slide brushes: keys only slide along the stroke-start path; their Auto-Smooth is Relax."""
from .base import Brush, DabBrush
from .screen import in_brush, keys_with_neighbours
from .start_path import StartPath, slide_to


def even_arc_length(key_path, start_path, frame, neighbours):
    """Where along the path the key would be at constant speed between its neighbours."""
    a, b = neighbours[frame]
    u = start_path.arc_length
    ring = key_path.ring()
    if ring and frame == ring[0]:  # Cycle seam: the key before End and the key after Start, joined round the seam
        ua, ub, ta, tb = u[a] - start_path.lens[-1], u[b], a - ring[-1], b - ring[0]
        return ua + (ub - ua) * (0 - ta) / (tb - ta)
    return u[a] + (u[b] - u[a]) * (frame - a) / (b - a)


def dab_relax(region, key_path, start_path, center, r, strength):
    """Even out the key spacing toward constant speed."""
    neighbours = keys_with_neighbours(key_path)
    u = start_path.arc_length
    for f, w in in_brush(region, key_path, center, r):
        if f in neighbours:
            target = even_arc_length(key_path, start_path, f, neighbours)
            slide_to(key_path, start_path, f, u[f] + (target - u[f]) * 0.5 * w * strength)


class SlidesAlongPath(Brush):
    """Mixin: self.start_paths (key paths with more than 2 keys) and Relax as the smoothing."""

    def make_start_paths(self):
        self.start_paths = {t: StartPath(t) for t in self.stroke.key_paths if len(t.sampled_frames()) > 2}

    def smooth_key_path(self, key_path, center, r, strength):
        if key_path in self.start_paths:
            dab_relax(self.stroke.region, key_path, self.start_paths[key_path], center, r, strength)


class SlideDabBrush(SlidesAlongPath, DabBrush):
    def press(self, context, event):
        self.make_start_paths()
        super().press(context, event)

    def dab(self, context, key_path, center, r, strength):
        if key_path in self.start_paths:
            self.slide_dab(key_path, self.start_paths[key_path], center, r, strength)

    def slide_dab(self, key_path, start_path, center, r, strength):
        """Slide the keys of one key path once."""
