"""Pinch: gather the keys under the brush onto one line, in the view plane; invert (Shift) = spread them away from it.

The line (Target, V switches it): Pressed Path = the path you press on, it stays; Average Line = the weighted best-fit
line of all keys under the brush (no lead needed: one track folded back many times, or tracks drawn together).
Spread goes away from that same line: along the key's offset from it; a key on the line takes its track's own side of
its own direction of travel (a track that goes out and back opens into a loop), the next track the other side, the
third twice as far as the first.

numpy over the keys inside the brush only: key positions are kept per track (updated for the keys a dab moves), the
nearest point on the line is one keys × segments array, and the screen points go back to world at each key's own view
depth in one matrix product."""
from typing import NamedTuple

import numpy as np
from mathutils import Vector

from ..properties import user_settings
from .shared.base import DabBrush
from .shared.screen import editable_frames, falloff, screen_array

GATHER_STEP = 1.0  # of the way to the line per dab at strength 1, full falloff: one pass lands on it (Line Project)
SPREAD_STEP = 0.1  # of the brush radius per dab at strength 1 and full falloff
ON_THE_LINE = 1.0  # px: a key closer than this has no side of its own (see spread_from)


# ---- geometry (numpy, region pixels)

def reference_points(key_path):
    """(n×3) world points of the path: the path cache's every frame, else the keys."""
    pts = key_path.path_array()[1]
    if len(pts) > 1:
        return pts
    key_points = np.array([key_path.world(f) for f in key_path.sampled_frames()])
    return key_points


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


# ---- the tracks under the brush

class TrackKeys:
    """One track's editable keys: frames, world positions (kept up to date), the track's rank (Spread: its side, and
    how far: the 3rd track twice as far as the 1st, so the strands do not lie on each other)."""

    def __init__(self, key_path, rank):
        self.frames = editable_frames(key_path)
        self.index = {f: i for i, f in enumerate(self.frames)}
        self.world = np.array([key_path.world(f) for f in self.frames]).reshape(-1, 3)
        self.rank = rank

    def refresh(self, key_path, frames):
        """World positions of the keys that moved (and the ones moving with them: mirror, cycle ends)."""
        if key_path.mirror or key_path.seam():
            frames = {g for f in frames for g in key_path.with_mirror_keys(f)}
        for f in frames:
            if f in self.index:
                self.world[self.index[f]] = key_path.world(f)


class UnderBrush(NamedTuple):
    """One track's keys inside the brush."""
    key_path: object
    keys: TrackKeys
    inside: np.ndarray  # indices into keys
    points: np.ndarray  # their region points
    falloff: np.ndarray
    all_points: np.ndarray  # region points of all the track's keys


def spread_from(track, line_points, distance):
    """The points moved away from the line by distance (n); a key on the line: the track's own side."""
    away = track.points - line_points
    length = np.linalg.norm(away, axis=1)
    side = 1.0 if track.keys.rank % 2 == 0 else -1.0
    own = own_normals(track.all_points)[track.inside] * side
    has_side = (length > ON_THE_LINE)[:, None]
    direction = np.where(has_side, away / np.maximum(length, 1e-12)[:, None], own)
    return track.points + direction * distance[:, None]


def write_keys(region, track, moved):
    """Put the track's keys inside the brush at the region points `moved`, each at its own depth."""
    keys, key_path = track.keys, track.key_path
    deltas = to_world(region, keys.world[track.inside], moved) - keys.world[track.inside]
    frames = [keys.frames[i] for i in track.inside]
    for f, delta in zip(frames, deltas):
        key_path.write(f, key_path.location[f] + key_path.channel_offset(f, Vector(delta)))
    keys.refresh(key_path, frames)


class Pinch(DabBrush):
    def press(self, context, event):
        self.line = None  # Pressed Path: the polyline of the path pressed on; Average Line: none
        tracks = list(self.stroke.key_paths)
        if user_settings().pinch_target == 'PATH':
            pressed = self.pressed_path(tracks)
            if not pressed:
                return ("Pinch, Pressed Path: select 2 or more objects/bones with location keys and press on the path "
                        "the others gather to (V: Average Line works with one)")
            reference, self.line = pressed
            tracks = [t for t in tracks if t is not reference]
        self.keys = {t: TrackKeys(t, rank) for rank, t in enumerate(tracks)}
        return super().press(context, event)

    def pressed_path(self, tracks):
        """(track, polyline) of the path nearest the press, or None (fewer than 2 tracks, or no path on screen)."""
        lines = ((t, polyline(self.stroke.region, t)) for t in tracks)
        candidates = [(t, line) for t, line in lines if len(line) > 1]
        if len(tracks) < 2 or not candidates:
            return None
        press = np.array([self.stroke.start.x, self.stroke.start.y])[None]

        def distance(candidate):
            line = candidate[1]
            return nearest_on_segments(press, line[:-1], line[1:])[1][0]

        return min(candidates, key=distance)

    def apply_dab(self, context, event):
        r, strength = self.stroke.radius_strength(context, event)
        center = np.array([self.stroke.pos.x, self.stroke.pos.y])
        under = list(self.under_brush(center, r))
        if under:
            self.move_keys(under, center, r, strength)
        self.stroke.auto_smooth(context, event)
        self.after_dab(context)

    def under_brush(self, center, r):
        """UnderBrush for every track that has keys inside."""
        for key_path, keys in self.keys.items():
            if not keys.frames:
                continue
            points, ok = screen_array(self.stroke.region, keys.world)
            distance = np.sqrt(((points - center) ** 2).sum(1))
            inside = np.flatnonzero(ok & (distance < r))
            if len(inside):
                weights = np.array([falloff(d / r) for d in distance[inside]])
                yield UnderBrush(key_path, keys, inside, points[inside], weights, points)

    def line_points(self, under, center, r):
        """The closest point on the target line for every key under the brush (rows: the tracks in order), or None."""
        points = np.vstack([track.points for track in under])
        if self.line is not None:  # Pressed Path: the segments of the path near the brush
            a, b = segments_near(self.line, center, 2.0 * r)
            closest = nearest_on_segments(points, a, b)[0] if len(a) else None
            return closest
        if len(points) < 2:
            return None
        closest = average_line(points, np.concatenate([track.falloff for track in under]))
        return closest

    def move_keys(self, under, center, r, strength):
        all_line_points = self.line_points(under, center, r)
        if all_line_points is None:
            return
        spread = self.stroke.invert and not self.stroke.swapped
        row = 0
        for track in under:
            line_points = all_line_points[row:row + len(track.inside)]
            row += len(track.inside)
            weight = track.falloff * strength
            if spread:
                distance = (1 + track.keys.rank // 2) * SPREAD_STEP * r * weight
                moved = spread_from(track, line_points, distance)
            else:
                moved = track.points + (line_points - track.points) * (GATHER_STEP * weight)[:, None]
            write_keys(self.stroke.region, track, moved)
