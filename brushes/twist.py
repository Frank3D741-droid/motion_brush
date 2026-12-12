"""Twist: turn a section of the path around a pivot."""
from itertools import pairwise
import math

from mathutils import Matrix, Vector

from ..properties import file_settings, user_settings
from .shared.base import Brush
from .shared.screen import falloff, screen, screen_dist


def mask_boundary(key_paths):
    """[(track, frame)] of masked keys next to an editable key (the mask boundary)."""
    masked = {t: t.protected - t.anchors for t in key_paths}  # Keep Ends keys turn with the rest of the section
    return [(t, a if a in masked[t] else b) for t in key_paths for a, b in pairwise(t.sampled_frames())
            if (a in masked[t]) != (b in masked[t])]


def twist_pivot(region, key_paths, center, r, pivot_mode, cursor):
    """(pivot world point, (track, pivot frame) or None). The (track, frame) form means 'turn the keys of every path
    on one side of the pivot key in time'; None means 'turn all editable keys'. None result if no pivot is found."""
    if pivot_mode == 'CURSOR':
        return cursor.copy(), None
    dist = lambda t, f: screen_dist(region, t.world(f), center)
    boundary = mask_boundary(key_paths)
    if boundary:
        t, f = min(boundary, key=lambda tf: dist(*tf))
        return t.world(f), None
    hits = [(dist(t, f), t, f) for t in key_paths for f in t.sampled_frames()]
    d, t, f = min(hits, key=lambda hit: hit[0], default=(math.inf, None, None))
    return (t.world(f), (t, f)) if d < r else None


def pose_keys(region, key_paths, pivot, side_key, side, reach):
    """[(track, frame, screen distance from the pivot or None, start world, start channels)] Twist may turn: within
    reach (px) of the pivot (None: the pivot is off screen, every key). Each step weighs them by strength × falloff
    (distance / size), with that step's pen pressure. side_key (track, frame): the keys of every path later (side 1)
    or earlier (side -1) in time than the pivot key; else every editable key."""
    c = screen(region, pivot)
    cand = [(t, f) for t in key_paths for f in t.sampled_frames() if not side_key or (f - side_key[1]) * side > 0]
    keys = [(t, f, (s - c).length if c else None, t.world(f), t.location[f].copy())
            for t, f in cand if f not in t.protected - t.anchors and (s := screen(region, t.world(f)))]
    return [k for k in keys if k[2] is None or k[2] < reach]


class Twist(Brush):
    def press(self, context, event):
        s = self.stroke
        r, _ = s.radius_strength(context, event)
        found = twist_pivot(s.region, s.key_paths, s.start, r, user_settings().twist_pivot, context.scene.cursor.location)
        if not found:
            return "Twist: no pivot (start near a key, use a mask, or Pivot: 3D Cursor)"
        self.pivot, self.side_key = found
        side = 1 if user_settings().twist_side == 'AFTER' else -1
        self.keys = pose_keys(s.region, s.key_paths, self.pivot, self.side_key, side, user_settings().size)
        c = screen(s.region, self.pivot)
        a0 = s.start - c if c else Vector((0, 0))
        self.a0 = a0 if a0.length >= 5.0 else None  # pressed on the pivot: first drag direction = 0°

    def move(self, context, event):
        """Turn the keys around the pivot, about the view axis, by the angle swept around the pivot on screen (from the
        press point, or the first drag direction) × each key's weight: strength × falloff (distance from the pivot /
        size), with this step's pen pressure, like sculpt."""
        s = self.stroke
        c = screen(s.region, self.pivot)
        a = s.pos - c if c else Vector((0, 0))
        if self.a0 is None:
            self.a0 = a.copy() if a.length >= 5.0 else None
            return
        r, strength = s.radius_strength(context, event)
        angle = math.atan2(self.a0.x * a.y - self.a0.y * a.x, self.a0.dot(a))  # counter-clockwise on screen = positive
        axis = s.region.data.view_rotation @ Vector((0.0, 0.0, 1.0))  # toward the viewer
        for t, f, dist, p0, l0 in self.keys:
            w = strength * (falloff(dist / r) if dist is not None else 1.0)
            new = self.pivot + Matrix.Rotation(angle * w, 3, axis) @ (p0 - self.pivot)
            t.write(f, l0 + t.channel_offset(f, new - p0))
        s.refresh(context)

    def overlay(self, context):
        return dict(pivot=screen(self.stroke.region, self.pivot))
