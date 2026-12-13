"""Overshoot: new keys go out along the stroke from a key and come back; the later keys move later."""
import math

import bpy

from ..key_path import is_shown
from ..targets import channelbag
from .shared.new_keys import NewKeysBrush, ensure_key, path_frames, put_keys
from .shared.screen import nearest_key, screen
from .shared.start_path import cumlen, point_at


def overshoot_turn_key(region, key_paths, center, r, cur):
    """(track, frame) on the path nearest the press within r: a key or any whole frame between keys (it gets a key
    on release, see ensure_key); frames on the same spot (a hold): the one nearest frame cur."""
    keys = [(t, f) for t in key_paths for f in path_frames(t) if is_shown(t.shown, f)]
    distance, t, f = nearest_key(region, keys, center, cur)
    if distance >= r:
        return None
    return t, f


def shift_curve_after(fcurve, frame, offset):
    for key in fcurve.keyframe_points:
        if key.co.x <= frame + 1e-4:
            continue
        key.co.x += offset
        key.handle_left.x += offset
        key.handle_right.x += offset
    fcurve.update()


def shift_cache(cache, frame, offset):
    """Re-key a {frame: value} cache: the entries after frame move by offset."""
    later = {g: cache.pop(g) for g in [g for g in cache if g > frame]}
    cache.update({g + offset: value for g, value in later.items()})


def shift_after(key_path, f, df):
    """Move every key of the target after frame f by df frames: all its channels (a bone's own F-Curves, an
    object's whole slot), so rotation etc. stay in sync with the location."""
    key_path.flush()  # keys are moved through RNA below: write the buffer first
    # 'pose.bones["X"]' (no trailing dot: custom properties 'pose.bones["X"]["prop"]' move too; the closing '"]'
    # keeps 'pose.bones["X.001"]' out) or '' (object)
    is_bone = isinstance(key_path.target, bpy.types.PoseBone)
    prefix = key_path.path[:-len(".location")] if is_bone else ""
    curves = [fc for fc in channelbag(key_path.owner).fcurves if fc.data_path.startswith(prefix)]
    for fcurve in curves:
        shift_curve_after(fcurve, f, df)
    key_path._idx = None
    key_path.forget_frames()
    for cache in (key_path.start_world, key_path.start_location, key_path.location, key_path.jacobian):
        shift_cache(cache, f, df)


def overshoot_points(turn_point, points):
    """The n points out (the stroke past the edge), then n back along the same stroke (slow out / slow in: cosine
    over its length), the last one on the edge."""
    n = len(points)
    arc = [turn_point] + points
    lens = cumlen(arc)

    def back_point(k):
        distance = lens[-1] * (1 + math.cos(math.pi * k / n)) / 2
        return point_at(arc, lens, distance)

    back = [back_point(k) for k in range(1, n + 1)]
    return points + back


def overshoot_key_path(key_path, f, points):
    """Overshoot at key f: the later keys move 2n frames later, the out-and-back keys fill f+1 .. f+2n."""
    if not points:
        return
    keys = overshoot_points(key_path.world(f), points)
    shift_after(key_path, f, len(keys))
    put_keys(key_path, f, [(f + k, p) for k, p in enumerate(keys, 1)])


class Overshoot(NewKeysBrush):
    def press(self, context, event):
        stroke = self.stroke
        r, _ = stroke.radius_strength(context, event)
        current = context.scene.frame_current
        self.turn_key = overshoot_turn_key(stroke.region, stroke.key_paths, stroke.start, r, current)
        if not self.turn_key:
            return "Overshoot: start the stroke on a key (the edge)"
        return super().press(context, event)

    def add_keys(self, context):
        t, f = self.turn_key
        ensure_key(context, t, f)  # pressed between keys: key that frame first
        overshoot_key_path(t, f, self.new_points(context, t, f, 1))

    def keys_to_add(self, context):
        """On screen: out along the stroke (shifted to start on the edge key) and back to it."""
        t, f = self.turn_key
        points = self.new_points(context, t, f, 1)
        if not points:
            return []
        world = [t.point(f)] + overshoot_points(t.point(f), points)
        on_screen = (screen(self.stroke.region, p) for p in world)
        return [s for s in on_screen if s]

    def overlay(self, context):
        overlay = {**super().overlay(context), "overshoot": self.keys_to_add(context)}
        return overlay
