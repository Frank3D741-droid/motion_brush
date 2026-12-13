"""Extend: start on the first / last key and draw; on release one new key per frame continues the path."""
import math

from ..key_path import is_shown
from ..properties import user_settings
from .shared.new_keys import NewKeysBrush, put_keys
from .shared.screen import falloff, screen, screen_dist


def key_path_end(region, key_path, center, r):
    """(screen distance, key frame, frame step) of the track end (last or first key) nearest the brush, or None."""
    frames = key_path.sampled_frames()
    ends = [(frames[-1], 1), (frames[0], -1)] if len(frames) > 1 else [(frames[0], 1)]
    hits = [(screen_dist(region, key_path.world(f), center), f, step) for f, step in ends]
    under = (hit for hit in hits if hit[0] < r)
    return min(under, default=None)


def follow_key_path(key_path, f_end, step, weight, lead_keys, lead_end):
    """Follower of an Extend: on the leader's new frames past its own end, its end + weight × leader offset.
    Frames between its end and the leader's are left to F-Curve interpolation."""
    w_end = key_path.world(f_end)
    keys = [(f, w_end + (p - lead_end) * weight) for f, p in lead_keys if (f - f_end) * step > 0]
    put_keys(key_path, f_end, keys)


def follower_weight(distance, r, affect):
    """1, or the brush falloff of the distance between the ends (within r) for 'FALLOFF'."""
    if affect == 'ALL':
        return 1.0
    if distance >= r:
        return 0.0
    return falloff(distance / r)


def follower_ends(region, key_paths, lead, f_lead, step, r, affect):
    """[(track, end frame, weight)] following the leader: same end side; zero weights are dropped."""
    lead_on_screen = screen(region, lead.world(f_lead))
    end = -1 if step > 0 else 0

    def weight(t, f):
        distance = screen_dist(region, t.world(f), lead_on_screen) if lead_on_screen else math.inf
        return follower_weight(distance, r, affect)

    ends = ((t, t.sampled_frames()[end]) for t in key_paths if t is not lead)
    weighted = ((t, f, weight(t, f)) for t, f in ends)
    followers = [follower for follower in weighted if follower[2] > 0.0]
    return followers


class Extend(NewKeysBrush):
    def press(self, context, event):
        stroke = self.stroke
        r, _ = stroke.radius_strength(context, event)
        hits = self.ends_under_brush(r)
        if not hits:
            return "Extend: start the stroke on the first or last key"
        self.affect = user_settings().extend_affect
        if self.affect == 'UNDER':
            self.leads, self.followers = [(t, f, step) for (_, f, step), t in hits], []
        else:  # the nearest end leads, the other selected key paths follow (weights again at every step)
            (_, f, step), lead = min(hits, key=lambda hit: hit[0][0])
            self.leads = [(lead, f, step)]
            self.followers = follower_ends(stroke.region, stroke.key_paths, lead, f, step, r, self.affect)
        return super().press(context, event)

    def ends_under_brush(self, r):
        """[(end of key_path_end, key path)] for the key paths whose first or last key is under the brush."""
        stroke = self.stroke
        ends = ((key_path_end(stroke.region, t, stroke.start, r), t) for t in stroke.key_paths)
        hits = [(hit, t) for hit, t in ends if hit and is_shown(t.shown, hit[1])]
        return hits

    def move(self, context, event):
        super().move(context, event)
        if self.affect == 'FALLOFF':  # follower weights: this step's size
            lead, f, step = self.leads[0]
            r, _ = self.stroke.radius_strength(context, event)
            self.followers = follower_ends(self.stroke.region, self.stroke.key_paths, lead, f, step, r, self.affect)

    def add_keys(self, context):
        for t, f_end, step in self.leads:
            lead_end = t.world(f_end)
            points = self.new_points(context, t, f_end, step)
            lead_keys = [(f_end + step * k, p) for k, p in enumerate(points, 1)]  # frames after / before the end
            put_keys(t, f_end, lead_keys)
            for follower, f, weight in self.followers:
                follow_key_path(follower, f, step, weight, lead_keys, lead_end)

    def ghost_strokes(self):
        """(weight, end on screen, the stroke shifted to that end and scaled by weight) per follower."""
        start = self.stroke_trail[0][1]
        for t, f, weight in self.followers:
            end = screen(self.stroke.region, t.world(f))
            if end:
                yield weight, end, [end + (xy - start) * weight for _, xy in self.stroke_trail]

    def overlay(self, context):
        overlay = {**super().overlay(context), "follow": list(self.ghost_strokes())}
        return overlay
