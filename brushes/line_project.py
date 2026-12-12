"""Line Project: drag a line; on release keys are projected onto it."""
from mathutils import Vector

from ..constants import LINE_SIDES
from ..properties import user_settings, file_settings
from .shared.base import GestureBrush
from .shared.screen import move_world, screen, view_point


def side_normal(a, b, flip):
    """Screen-space unit normal of the active side: right of a->b, as wm_gesture.cc (ortho_v2_v2 negated)."""
    d = (b - a).normalized()
    n = Vector((d.y, -d.x))
    return -n if flip else n


def line_project(region, key_path, a, b, flip=None):
    """Move keys onto the line a-b (view plane at their depth). flip None: keys whose screen position projects
    within the segment; else keys on the active side (side_normal) of the infinite line."""
    ab = b - a
    if ab.length_squared < 1.0:
        return
    n = None if flip is None else side_normal(a, b, flip)
    for f in (f for f in key_path.sampled_frames() if f not in key_path.protected):
        p = key_path.world(f)
        s = screen(region, p)
        t = (s - a).dot(ab) / ab.length_squared if s else -1.0
        if s and (0.0 <= t <= 1.0 if n is None else (s - a).dot(n) > 0.0):
            move_world(key_path, f, view_point(region, a + ab * t, p) - p)


class LineProject(GestureBrush):
    def apply(self, key_path):
        if len(self.gesture) == 2:
            side = user_settings().line_side
            line_project(self.stroke.region, key_path, *self.gesture, flip=None if side == 'BOTH' else side == 'LEFT')

    def cycle_option(self, context):
        """Like sculpt's "Gesture Straight Line" FLIP: cycles the Side setting (kept for the next stroke)."""
        ids = [s[0] for s in LINE_SIDES]
        user_settings().line_side = ids[(ids.index(user_settings().line_side) + 1) % len(ids)]
        return True
