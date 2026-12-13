"""Line Project: drag a line; on release keys are projected onto it."""
from mathutils import Vector

from ..constants import LINE_SIDES
from ..properties import cycle_setting, user_settings
from .shared.base import GestureBrush
from .shared.screen import editable_frames, move_world, screen, view_point


def side_normal(a, b, flip):
    """Screen-space unit normal of the active side: right of a->b, as wm_gesture.cc (ortho_v2_v2 negated)."""
    direction = (b - a).normalized()
    normal = Vector((direction.y, -direction.x))
    return -normal if flip else normal


def line_project(region, key_path, a, b, flip=None):
    """Move keys onto the line a-b (view plane at their depth). flip None: keys whose screen position projects
    within the segment; else keys on the active side (side_normal) of the infinite line."""
    ab = b - a
    if ab.length_squared < 1.0:
        return
    normal = None if flip is None else side_normal(a, b, flip)
    for f in editable_frames(key_path):
        p = key_path.world(f)
        s = screen(region, p)
        if not s:
            continue
        t = (s - a).dot(ab) / ab.length_squared
        picked = 0.0 <= t <= 1.0 if normal is None else (s - a).dot(normal) > 0.0
        if picked:
            move_world(key_path, f, view_point(region, a + ab * t, p) - p)


class LineProject(GestureBrush):
    def apply(self, key_path):
        if len(self.gesture) != 2:
            return
        side = user_settings().line_side
        flip = None if side == 'BOTH' else side == 'LEFT'
        line_project(self.stroke.region, key_path, *self.gesture, flip=flip)

    def cycle_option(self, context):
        """Like sculpt's "Gesture Straight Line" FLIP: cycles the Side setting (kept for the next stroke)."""
        cycle_setting("line_side", LINE_SIDES)
        return True
