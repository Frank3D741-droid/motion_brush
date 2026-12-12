"""Overshoot: new keys go out along the stroke from a key and come back; the later keys move later."""
import math

import bpy

from ..key_path import is_shown
from .shared.new_keys import NewKeysBrush, ensure_key, path_frames, put_keys
from .shared.screen import nearest_key, screen
from .shared.start_path import cumlen, point_at
from ..targets import channelbag


def overshoot_turn_key(region, key_paths, center, r, cur):
    """(track, frame) on the path nearest the press within r: a key or any whole frame between keys (it gets a key
    on release, see ensure_key); frames on the same spot (a hold): the one nearest frame cur."""
    keys = [(t, f) for t in key_paths for f in path_frames(t) if is_shown(t.shown, f)]
    d, t, f = nearest_key(region, keys, center, cur)
    return (t, f) if d < r else None


def shift_after(key_path, f, df):
    """Move every key of the target after frame f by df frames: all its channels (a bone's own F-Curves, an
    object's whole slot), so rotation etc. stay in sync with the location."""
    key_path.flush()  # keys are moved through RNA below: write the buffer first
    # 'pose.bones["X"]' (no trailing dot: custom properties 'pose.bones["X"]["prop"]' move too; the closing '"]'
    # keeps 'pose.bones["X.001"]' out) or '' (object)
    prefix = key_path.path[:-len(".location")] if isinstance(key_path.target, bpy.types.PoseBone) else ""
    for fc in (fc for fc in channelbag(key_path.owner).fcurves if fc.data_path.startswith(prefix)):
        for k in (k for k in fc.keyframe_points if k.co.x > f + 1e-4):
            k.co.x += df
            k.handle_left.x += df
            k.handle_right.x += df
        fc.update()
    key_path._idx = None
    key_path.forget_frames()
    for d in (key_path.start_world, key_path.start_location, key_path.location, key_path.jacobian):
        later = {g: d.pop(g) for g in [g for g in d if g > f]}
        d.update({g + df: v for g, v in later.items()})


def overshoot_points(turn_point, points):
    """The n points out (the stroke past the edge), then n back along the same stroke (slow out / slow in: cosine
    over its length), the last one on the edge."""
    n = len(points)
    arc = [turn_point] + points
    lens = cumlen(arc)
    return points + [point_at(arc, lens, lens[-1] * (1 + math.cos(math.pi * k / n)) / 2) for k in range(1, n + 1)]


def overshoot_key_path(key_path, f, points):
    """Overshoot at key f: the later keys move 2n frames later, the out-and-back keys fill f+1 .. f+2n."""
    if points:
        keys = overshoot_points(key_path.world(f), points)
        shift_after(key_path, f, len(keys))
        put_keys(key_path, f, [(f + k, p) for k, p in enumerate(keys, 1)])


class Overshoot(NewKeysBrush):
    def press(self, context, event):
        s = self.stroke
        r, _ = s.radius_strength(context, event)
        self.turn_key = overshoot_turn_key(s.region, s.key_paths, s.start, r, context.scene.frame_current)
        if not self.turn_key:
            return "Overshoot: start the stroke on a key (the edge)"
        super().press(context, event)

    def add_keys(self, context):
        t, f = self.turn_key
        ensure_key(context, t, f)  # pressed between keys: key that frame first
        overshoot_key_path(t, f, self.new_points(context, t, f, 1))

    def overlay(self, context):
        """Also the keys it would add: out along the stroke (shifted to start on the edge key) and back to it."""
        t, f = self.turn_key
        pts = self.new_points(context, t, f, 1)
        shown = [s for p in [t.point(f)] + overshoot_points(t.point(f), pts)
                 if (s := screen(self.stroke.region, p))] if pts else []
        return dict(super().overlay(context), overshoot=shown)
