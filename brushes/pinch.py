"""Pinch: gather the keys under the brush onto one line, in the view plane; invert (Shift) = spread them away from it.

The line (Target, V switches it): Pressed Path = the path you press on, it stays; Average Line = the weighted best-fit
line of all keys under the brush (no lead needed: one track folded back many times, or tracks drawn together).
Spread goes away from that same line: along the key's offset from it; a key on the line takes its track's own side of
its own direction of travel (a track that goes out and back opens into a loop), the next track the other side, the
third twice as far as the first.

numpy over the keys inside the brush only: key positions are kept per track (updated for the keys a dab moves), the
nearest point on the line is one keys × segments array, and the screen points go back to world at each key's own view
depth in one matrix product."""
import numpy as np
from mathutils import Vector

from ..properties import user_settings, file_settings
from .shared.base import DabBrush
from .shared.screen import falloff, screen_array

GATHER_STEP = 1.0  # of the way to the line per dab at strength 1, full falloff: one pass lands on it (Line Project)
SPREAD_STEP = 0.1  # of the brush radius per dab at strength 1 and full falloff
ON_THE_LINE = 1.0  # px: a key closer than this has no side of its own (see Pinch.move_keys)


def reference_points(key_path):
    """(n×3) world points of the path: the path cache's every frame, else the keys."""
    pts = key_path.path_array()[1]
    return pts if len(pts) > 1 else np.array([key_path.world(f) for f in key_path.sampled_frames()])


def polyline(region, key_path):
    """(m×2) region points of the path (the points that project)."""
    pts, ok = screen_array(region, reference_points(key_path))
    return pts[ok]


def nearest_on_segments(points, a, b):
    """For n region points and segments a-b (s×2 each): (closest point n×2, distance n, segment direction n×2) -- one
    n × s array."""
    ab = b - a
    t = np.clip(((points[:, None, :] - a) * ab).sum(2) / np.maximum((ab ** 2).sum(1), 1e-12), 0.0, 1.0)
    q = a + t[..., None] * ab
    d2 = ((points[:, None, :] - q) ** 2).sum(2)
    i, rows = d2.argmin(1), np.arange(len(points))
    return q[rows, i], np.sqrt(d2[rows, i]), ab[i]


def segments_near(line, center, reach):
    """The polyline's segments (a, b) within reach (px) of center: the nearest point only needs the segments."""
    a, b = line[:-1], line[1:]
    ab = b - a
    t = np.clip(((center - a) * ab).sum(1) / np.maximum((ab ** 2).sum(1), 1e-12), 0.0, 1.0)
    keep = np.sqrt(((a + t[:, None] * ab - center) ** 2).sum(1)) < reach
    return a[keep], b[keep]


def average_line(points, weights):
    """Each point's closest point on the weighted best-fit line of all of them (principal axis through the weighted
    mean)."""
    center = (points * weights[:, None]).sum(0) / max(weights.sum(), 1e-12)
    offset = points - center
    axis = np.linalg.eigh((offset * weights[:, None]).T @ offset)[1][:, -1]
    return center + (offset @ axis)[:, None] * axis


def own_normals(points, reach=2):
    """(n×2) unit normals (left of the direction of travel) of a track's region points, from the points `reach` keys
    before and after: the track's own direction, so two overlapping tracks (or the two legs of one track that goes out
    and back) never get the sides of another track's path."""
    n = len(points)
    i = np.arange(n)
    t = points[np.minimum(i + reach, n - 1)] - points[np.maximum(i - reach, 0)]
    length = np.linalg.norm(t, axis=1)
    t = t / np.maximum(length, 1e-12)[:, None]
    for k in np.flatnonzero(length < 1e-9):  # no direction here (keys on one spot): the nearest one before
        t[k] = t[k - 1] if k else np.array([1.0, 0.0])
    return np.c_[-t[:, 1], t[:, 0]]


def to_world(region, old_world, new_region_points):
    """Region points back to world at each old point's own view depth (its clip z and w kept)."""
    pm = np.array(region.data.perspective_matrix)
    homogeneous = np.c_[old_world, np.ones(len(old_world))] @ pm.T
    half = np.array([region.width / 2.0, region.height / 2.0])
    homogeneous[:, :2] = (new_region_points - half) / half * homogeneous[:, 3:4]
    w = homogeneous @ np.linalg.inv(pm).T
    return w[:, :3] / w[:, 3:4]


class TrackKeys:
    """One track's editable keys: frames, world positions (kept up to date), the track's rank (Spread: its side, and
    how far: the 3rd track twice as far as the 1st, so the strands do not lie on each other)."""

    def __init__(self, key_path, rank):
        self.frames = [f for f in key_path.sampled_frames() if f not in key_path.protected]
        self.index = {f: i for i, f in enumerate(self.frames)}
        self.world = np.array([key_path.world(f) for f in self.frames]).reshape(-1, 3)
        self.rank = rank

    def refresh(self, key_path, frames):
        """World positions of the keys that moved (and the ones moving with them: mirror, cycle ends)."""
        alone = not (key_path.mirror or key_path.seam())  # then only the moved keys changed
        for f in frames if alone else {g for f in frames for g in key_path.with_mirror_keys(f)}:
            if f in self.index:
                self.world[self.index[f]] = key_path.world(f)


class Pinch(DabBrush):
    def press(self, context, event):
        s = self.stroke
        self.line = None  # Pressed Path: the polyline of the path pressed on; Average Line: none
        tracks = list(s.key_paths)
        if user_settings().pinch_target == 'PATH':
            candidates = [(t, line) for t in tracks if len(line := polyline(s.region, t)) > 1]
            if len(tracks) < 2 or not candidates:
                return ("Pinch, Pressed Path: select 2 or more objects/bones with location keys and press on the path "
                        "the others gather to (V: Average Line works with one)")
            point = np.array([s.start.x, s.start.y])[None]
            reference, self.line = min(candidates, key=lambda c: nearest_on_segments(point, c[1][:-1], c[1][1:])[1][0])
            tracks = [t for t in tracks if t is not reference]
        self.keys = {t: TrackKeys(t, rank) for rank, t in enumerate(tracks)}
        super().press(context, event)

    def apply_dab(self, context, event):
        r, strength = self.stroke.radius_strength(context, event)
        c = np.array([self.stroke.pos.x, self.stroke.pos.y])
        under = self.under_brush(c, r)
        if under:
            self.move_keys(under, c, r, strength)
        self.stroke.auto_smooth(context, event)
        self.after_dab(context)

    def under_brush(self, c, r):
        """[(track, its keys, indices of the keys inside the brush, their region points, falloff, all its region
        points)] for the tracks that have keys inside."""
        under = []
        for key_path, keys in self.keys.items():
            if not keys.frames:
                continue
            points, ok = screen_array(self.stroke.region, keys.world)
            dist = np.sqrt(((points - c) ** 2).sum(1))
            inside = np.flatnonzero(ok & (dist < r))
            if len(inside):
                under.append((key_path, keys, inside, points[inside], np.array([falloff(d / r) for d in dist[inside]]),
                              points))
        return under

    def line_points(self, under, c, r):
        """The closest point on the target line for every key under the brush (rows: the tracks in order), or None."""
        p = np.vstack([u[3] for u in under])
        if self.line is not None:  # Pressed Path: the segments of the path near the brush
            a, b = segments_near(self.line, c, 2.0 * r)
            return nearest_on_segments(p, a, b)[0] if len(a) else None
        return average_line(p, np.concatenate([u[4] for u in under])) if len(p) > 1 else None

    def move_keys(self, under, c, r, strength):
        q_all = self.line_points(under, c, r)
        if q_all is None:
            return
        spread = self.stroke.invert and not self.stroke.swapped
        region, row = self.stroke.region, 0
        for key_path, keys, inside, p, fall, points in under:
            q = q_all[row:row + len(inside)]
            row += len(inside)
            weight = fall * strength
            if spread:  # away from the line; on it: the track's own side
                away = p - q
                length = np.linalg.norm(away, axis=1)
                own = own_normals(points)[inside] * (1.0 if keys.rank % 2 == 0 else -1.0)
                direction = np.where((length > ON_THE_LINE)[:, None], away / np.maximum(length, 1e-12)[:, None], own)
                moved = p + direction * ((1 + keys.rank // 2) * SPREAD_STEP * r * weight)[:, None]
            else:
                moved = p + (q - p) * (GATHER_STEP * weight)[:, None]
            delta = to_world(region, keys.world[inside], moved) - keys.world[inside]
            done = []
            for i, d in zip(inside, delta):
                f = keys.frames[i]
                key_path.write(f, key_path.location[f] + key_path.channel_offset(f, Vector(d)))
                done.append(f)
            keys.refresh(key_path, done)
