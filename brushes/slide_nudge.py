"""Slide Nudge: push the keys the brush passes over along the path: the way the brush moves (Stroke), or later /
earlier in time whichever way it moves (Forward / Backward: for a path that goes back and forth)."""
from ..properties import user_settings, file_settings
from .shared.screen import in_brush
from .shared.slide import SlideDabBrush
from .shared.start_path import screen_tangent, slide_to


def dab_slide(region, key_path, start_path, center, r, strength, delta, direction='STROKE'):
    """direction: STROKE = the brush's movement along the path's screen direction; FORWARD / BACKWARD = its length,
    later / earlier in time."""
    way = {'FORWARD': 1.0, 'BACKWARD': -1.0}.get(direction)
    for f, w in in_brush(region, key_path, center, r):
        d, scale = screen_tangent(region, start_path, start_path.arc_length[f])
        if d:
            moved = delta.length * way if way else delta.dot(d)
            slide_to(key_path, start_path, f, start_path.arc_length[f] + moved * scale * w * strength)


class SlideNudge(SlideDabBrush):
    def slide_dab(self, key_path, start_path, center, r, strength):
        dab_slide(self.stroke.region, key_path, start_path, center, r, strength, center - self.last,
                  user_settings().nudge_direction)
