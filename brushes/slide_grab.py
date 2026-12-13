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
        return list(self.near_keys(reach))

    def near_keys(self, reach):
        region = self.stroke.region
        for t, start_path in self.start_paths.items():
            for _, f, distance in keys_near(region, [t], self.stroke.start, reach):
                tangent, scale = screen_tangent(region, start_path, start_path.arc_length[f])
                yield t, start_path, f, distance, tangent, scale

    def move_held(self, q, r, strength):
        """Incremental like Grab: each step slides the keys by (this - previous mouse) along their stroke-start
        tangents, from where they are now. Weight = strength × falloff (distance from the press / size)."""
        step = q - self.prev
        for t, start_path, f, distance, tangent, scale in self.held:
            if tangent:
                moved = step.dot(tangent) * scale * falloff(distance / r) * strength
                slide_to(t, start_path, f, start_path.arc_length[f] + moved)
