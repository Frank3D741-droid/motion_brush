"""Curve Project: drag a curve; on release the keys alongside it are projected onto it (view plane, depth kept).

Drawing never crosses itself: a move back to within Retrace Distance px of an earlier part of the curve erases the
curve back to there (a loop closes by erasing itself, a hairpin by erasing its fold), and drawing goes on from that
point; at 0 nothing is erased and the curve may cross itself. Keys
whose closest point is an end of the curve are not alongside it and stay. Side (V): Both, or only the keys on the
right / left of the direction you drew."""
import numpy as np
from mathutils import Vector

from ..constants import CURVE_SIDES
from ..properties import cycle_setting, user_settings
from .pinch import to_world
from .shared.base import GestureBrush
from .shared.screen import editable_frames, screen_array

SPACING = 3.0  # px between the points of the drawn curve
TAIL = 3.0  # of the Retrace Distance: the last stretch of the curve is not "earlier" (the mouse is just leaving it)


def retraced(points, p, retrace):
    """The curve erased back to p, when p is within retrace px of an earlier part of it; else None."""
    xy = np.array([[q.x, q.y] for q in points])
    a, b = xy[:-1], xy[1:]
    along = np.r_[0.0, np.cumsum(np.linalg.norm(b - a, axis=1))]
    earlier = np.flatnonzero(along[1:] <= along[-1] - TAIL * retrace)  # the segments clear of the tail
    if not len(earlier):
        return None
    a, b = a[earlier], b[earlier]
    ab = b - a
    mouse = np.array([p.x, p.y])
    t = np.clip(((mouse - a) * ab).sum(1) / np.maximum((ab ** 2).sum(1), 1e-12), 0.0, 1.0)
    foot = a + t[:, None] * ab
    distance = np.linalg.norm(foot - mouse, axis=1)
    i = int(distance.argmin())
    if distance[i] >= retrace:
        return None
    return points[:earlier[i] + 1] + [Vector(foot[i])]


def draw_on(points, p, retrace):
    """The curve (list of Vectors) after the mouse moved to p: erased back to p (retrace 0: never), else p added
    once it is SPACING px from the end."""
    if retrace > 0 and len(points) >= 3:
        erased = retraced(points, p, retrace)
        if erased is not None:
            return erased
    if (p - points[-1]).length < SPACING:
        return points
    return points + [p.copy()]


def nearest_on_curve(points, curve):
    """For n region points: (closest point on the curve n×2, distance n, side n: +1 left of the drawing direction, -1
    right, 0 on it, closest point is an end of the curve n)."""
    a, b = curve[:-1], curve[1:]
    ab = b - a
    raw = ((points[:, None, :] - a) * ab).sum(2) / np.maximum((ab ** 2).sum(1), 1e-12)
    foot = a + np.clip(raw, 0.0, 1.0)[..., None] * ab
    d2 = ((points[:, None, :] - foot) ** 2).sum(2)
    i, rows = d2.argmin(1), np.arange(len(points))
    q = foot[rows, i]
    offset = points - q
    side = np.sign(ab[i, 0] * offset[:, 1] - ab[i, 1] * offset[:, 0])
    before_start = (i == 0) & (raw[rows, i] < 0.0)
    past_end = (i == len(ab) - 1) & (raw[rows, i] > 1.0)
    distance = np.sqrt(d2[rows, i])
    return q, distance, side, before_start | past_end


def on_side(which, side):
    """Which keys the Side setting takes."""
    if side == 'RIGHT':
        return which <= 0
    if side == 'LEFT':
        return which >= 0
    return np.ones(len(which), bool)


def project(region, key_path, curve, side):
    """Move the editable keys alongside the curve onto it. side: BOTH, RIGHT or LEFT."""
    frames = editable_frames(key_path)
    if not frames:
        return
    world = np.array([key_path.world(f) for f in frames])
    points, ok = screen_array(region, world)
    q, distance, which, at_end = nearest_on_curve(points, curve)
    pick = np.flatnonzero(ok & ~at_end & on_side(which, side) & (distance > 1e-6))
    if not len(pick):
        return
    deltas = to_world(region, world[pick], q[pick]) - world[pick]
    for i, delta in zip(pick, deltas):
        frame = frames[i]
        key_path.write(frame, key_path.location[frame] + key_path.channel_offset(frame, Vector(delta)))


class CurveProject(GestureBrush):
    def move(self, context, event):
        self.gesture = draw_on(self.gesture, self.stroke.pos, user_settings().curve_retrace)

    def cycle_option(self, context):
        """Like Line Project: the Brush Option key cycles Side during the stroke (kept for the next stroke)."""
        cycle_setting("curve_side", CURVE_SIDES)
        return True

    def apply(self, key_path):
        if len(self.gesture) > 1:
            curve = np.array([[p.x, p.y] for p in self.gesture])
            project(self.stroke.region, key_path, curve, user_settings().curve_side)
