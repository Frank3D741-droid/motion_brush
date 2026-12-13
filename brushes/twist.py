"""Twist: turn a section of the path around a pivot."""
import math
from itertools import pairwise

from mathutils import Matrix, Vector

from ..properties import user_settings
from .shared.base import Brush
from .shared.screen import falloff, screen, screen_dist

MIN_ARM = 5.0  # px: closer to the pivot a direction is too unsteady to measure the angle from


def mask_boundary(key_paths):
    """[(track, frame)] of masked keys next to an editable key (the mask boundary)."""
    masked = {t: t.protected - t.anchors for t in key_paths}  # Keep Ends keys turn with the rest of the section
    pairs = ((t, a, b) for t in key_paths for a, b in pairwise(t.sampled_frames()))

    def masked_end(t, a, b):
        return t, a if a in masked[t] else b

    boundary = [masked_end(t, a, b) for t, a, b in pairs if (a in masked[t]) != (b in masked[t])]
    return boundary


def twist_pivot(region, key_paths, center, r, pivot_mode, cursor):
    """(pivot world point, (track, pivot frame) or None). The (track, frame) form means 'turn the keys of every path
    on one side of the pivot key in time'; None means 'turn all editable keys'. None result if no pivot is found."""
    if pivot_mode == 'CURSOR':
        return cursor.copy(), None

    def distance(key):
        t, f = key
        return screen_dist(region, t.world(f), center)

    boundary = mask_boundary(key_paths)
    if boundary:
        t, f = min(boundary, key=distance)
        return t.world(f), None
    keys = ((t, f) for t in key_paths for f in t.sampled_frames())
    nearest = min(keys, key=distance, default=None)
    if nearest is None or distance(nearest) >= r:
        return None
    t, f = nearest
    return t.world(f), nearest


def pose_keys(region, key_paths, pivot, side_key, side, reach):
    """[(track, frame, screen distance from the pivot or None, start world, start channels)] Twist may turn: within
    reach (px) of the pivot (None: the pivot is off screen, every key). side_key (track, frame): the keys of every
    path later (side 1) or earlier (side -1) in time than the pivot key; else every editable key."""
    center = screen(region, pivot)

    def on_the_side(f):
        return not side_key or (f - side_key[1]) * side > 0

    for t in key_paths:
        frozen = t.protected - t.anchors
        for f in [f for f in t.sampled_frames() if on_the_side(f) and f not in frozen]:
            s = screen(region, t.world(f))
            distance = (s - center).length if s and center else None
            if s and (distance is None or distance < reach):
                yield t, f, distance, t.world(f), t.location[f].copy()


class Twist(Brush):
    def press(self, context, event):
        stroke = self.stroke
        r, _ = stroke.radius_strength(context, event)
        user = user_settings()
        cursor = context.scene.cursor.location
        found = twist_pivot(stroke.region, stroke.key_paths, stroke.start, r, user.twist_pivot, cursor)
        if not found:
            return "Twist: no pivot (start near a key, use a mask, or Pivot: 3D Cursor)"
        self.pivot, self.side_key = found
        side = 1 if user.twist_side == 'AFTER' else -1
        self.keys = list(pose_keys(stroke.region, stroke.key_paths, self.pivot, self.side_key, side, user.size))
        arm = self.arm(stroke.start)
        self.a0 = arm if arm.length >= MIN_ARM else None  # pressed on the pivot: first drag direction = 0°
        return None

    def arm(self, point):
        """From the pivot to the point, on screen."""
        center = screen(self.stroke.region, self.pivot)
        return point - center if center else Vector((0, 0))

    def move(self, context, event):
        """Turn the keys around the pivot, about the view axis, by the angle swept around the pivot on screen (from the
        press point, or the first drag direction)."""
        a = self.arm(self.stroke.pos)
        if self.a0 is None:
            self.a0 = a.copy() if a.length >= MIN_ARM else None
            return
        # counter-clockwise on screen = positive
        angle = math.atan2(self.a0.x * a.y - self.a0.y * a.x, self.a0.dot(a))
        self.turn(angle, *self.stroke.radius_strength(context, event))
        self.stroke.refresh(context)

    def turn(self, angle, r, strength):
        """Each key turns by angle × its weight: strength × falloff (distance from the pivot / size), with this step's
        pen pressure, like sculpt."""
        axis = self.stroke.region.data.view_rotation @ Vector((0.0, 0.0, 1.0))  # toward the viewer
        for t, f, distance, start, start_location in self.keys:
            weight = strength * (falloff(distance / r) if distance is not None else 1.0)
            turned = self.pivot + Matrix.Rotation(angle * weight, 3, axis) @ (start - self.pivot)
            t.write(f, start_location + t.channel_offset(f, turned - start))

    def overlay(self, context):
        return {"pivot": screen(self.stroke.region, self.pivot)}
