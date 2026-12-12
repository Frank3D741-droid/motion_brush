"""Grab: drag the keys inside the brush (view plane, falloff fixed at stroke start)."""
from .shared.base import HeldBrush
from .shared.screen import falloff, keys_near, view_point


class Grab(HeldBrush):
    def pick(self, reach):
        """(key path, frame, screen distance from the press, world point at the press)."""
        return [(t, f, d, t.world(f))
                for t, f, d in keys_near(self.stroke.region, self.stroke.key_paths, self.stroke.start, reach)]

    def move_held(self, q, r, strength):
        """Incremental, like sculpt's Grab: each step adds (this - previous mouse) × weight to the keys' current values
        (depth fixed at stroke start), so Auto-Smooth between steps is kept, not reset. Weight = strength × falloff
        (distance from the press / size), with this step's pen pressure."""
        region = self.stroke.region
        for t, f, dist, p0 in self.held:
            step = view_point(region, q, p0) - view_point(region, self.prev, p0)
            t.write(f, t.location[f] + t.channel_offset(f, step * falloff(dist / r) * strength))
