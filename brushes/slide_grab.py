"""Slide Grab: like Grab, along the path (keys / weights fixed at stroke start)."""
from .shared.base import HeldBrush
from .shared.screen import falloff, keys_near
from .shared.slide import SlidesAlongPath
from .shared.start_path import screen_tangent, slide_to


class SlideGrab(SlidesAlongPath, HeldBrush):
    def press(self, context, event):
        self.make_start_paths()
        super().press(context, event)

    def pick(self, reach):
        """(key path, start path, frame, screen distance, screen tangent, arc length per px), all fixed at the press."""
        region = self.stroke.region
        return [(t, g, f, d, *screen_tangent(region, g, g.arc_length[f]))
                for t, g in self.start_paths.items()
                for _, f, d in keys_near(region, [t], self.stroke.start, reach)]

    def move_held(self, q, r, strength):
        """Incremental like Grab: each step slides the keys by (this - previous mouse) along their stroke-start
        tangents, from where they are now. Weight = strength × falloff (distance from the press / size)."""
        step = q - self.prev
        for t, g, f, dist, d, scale in self.held:
            if d:
                slide_to(t, g, f, g.arc_length[f] + step.dot(d) * scale * falloff(dist / r) * strength)
