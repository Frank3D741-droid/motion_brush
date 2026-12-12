"""Curve Project: drag a curve; on release the keys alongside it are projected onto it (view plane, depth kept).

Drawing never crosses itself: a move back to within Retrace Distance px of an earlier part of the curve erases the
curve back to there (a loop closes by erasing itself, a hairpin by erasing its fold), and drawing goes on from that
point; at 0 nothing is erased and the curve may cross itself. Keys
whose closest point is an end of the curve are not alongside it and stay. Side (V): Both, or only the keys on the
right / left of the direction you drew."""
import numpy as np
from mathutils import Vector

from ..constants import CURVE_SIDES
from ..properties import user_settings, file_settings
from .pinch import to_world
from .shared.base import GestureBrush
from .shared.screen import screen_array

SPACING = 3.0  # px between the points of the drawn curve
TAIL = 3.0  # of the Retrace Distance: the last stretch of the curve is not "earlier" (the mouse is just leaving it)


def draw_on(points, p, retrace):
    """The curve (list of Vectors) after the mouse moved to p: erased back to p when p is within retrace px of an
    earlier part of it (retrace 0: never), else p added once it is SPACING px from the end."""
    if retrace > 0 and len(points) >= 3:
        xy = np.array([[q.x, q.y] for q in points])
        a, b = xy[:-1], xy[1:]
        along = np.r_[0.0, np.cumsum(np.linalg.norm(b - a, axis=1))]
        earlier = np.flatnonzero(along[1:] <= along[-1] - TAIL * retrace)  # the segments clear of the tail
        if len(earlier):
            a, b = a[earlier], b[earlier]
            ab = b - a
            t = np.clip(((np.array([p.x, p.y]) - a) * ab).sum(1) / np.maximum((ab ** 2).sum(1), 1e-12), 0.0, 1.0)
            foot = a + t[:, None] * ab
            dist = np.linalg.norm(foot - np.array([p.x, p.y]), axis=1)
            i = int(dist.argmin())
            if dist[i] < retrace:
                return points[:earlier[i] + 1] + [Vector(foot[i])]
    return points + [p.copy()] if (p - points[-1]).length >= SPACING else points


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
    side = np.sign(ab[i, 0] * (points[:, 1] - q[:, 1]) - ab[i, 1] * (points[:, 0] - q[:, 0]))
    at_end = ((i == 0) & (raw[rows, i] < 0.0)) | ((i == len(ab) - 1) & (raw[rows, i] > 1.0))
    return q, np.sqrt(d2[rows, i]), side, at_end


def project(region, key_path, curve, side):
    """Move the editable keys alongside the curve onto it. side: BOTH, RIGHT or LEFT."""
    frames = [f for f in key_path.sampled_frames() if f not in key_path.protected]
    if not frames:
        return
    world = np.array([key_path.world(f) for f in frames])
    points, ok = screen_array(region, world)
    q, dist, which, at_end = nearest_on_curve(points, curve)
    wanted = {'BOTH': np.ones(len(frames), bool), 'RIGHT': which <= 0, 'LEFT': which >= 0}[side]
    pick = np.flatnonzero(ok & ~at_end & wanted & (dist > 1e-6))
    if len(pick):
        for i, d in zip(pick, to_world(region, world[pick], q[pick]) - world[pick]):
            key_path.write(frames[i], key_path.location[frames[i]] + key_path.channel_offset(frames[i], Vector(d)))


class CurveProject(GestureBrush):
    def move(self, context, event):
        self.gesture = draw_on(self.gesture, self.stroke.pos, user_settings().curve_retrace)

    def cycle_option(self, context):
        """Like Line Project: the Brush Option key cycles the Side setting during the stroke (kept for the next stroke)."""
        ids = [s[0] for s in CURVE_SIDES]
        user_settings().curve_side = ids[(ids.index(user_settings().curve_side) + 1) % len(ids)]
        return True

    def apply(self, key_path):
        if len(self.gesture) > 1:
            project(self.stroke.region, key_path, np.array([[p.x, p.y] for p in self.gesture]),
                    user_settings().curve_side)
