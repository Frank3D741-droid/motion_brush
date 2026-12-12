"""Extend: start on the first / last key and draw; on release one new key per frame continues the path."""
import math

from ..key_path import is_shown
from ..properties import user_settings, file_settings
from .shared.new_keys import NewKeysBrush, put_keys
from .shared.screen import falloff, screen, screen_dist


def key_path_end(region, key_path, center, r):
    """(screen distance, key frame, frame step) of the track end (last or first key) nearest the brush, or None."""
    fr = key_path.sampled_frames()
    ends = [(fr[-1], 1), (fr[0], -1)] if len(fr) > 1 else [(fr[0], 1)]
    hits = [(screen_dist(region, key_path.world(f), center), f, step) for f, step in ends]
    return min((hit for hit in hits if hit[0] < r), default=None)


def follow_key_path(key_path, f_end, step, weight, lead_keys, lead_end):
    """Follower of an Extend: on the leader's new frames past its own end, its end + weight × leader offset.
    Frames between its end and the leader's are left to F-Curve interpolation."""
    w_end = key_path.world(f_end)
    put_keys(key_path, f_end, [(f, w_end + (p - lead_end) * weight) for f, p in lead_keys if (f - f_end) * step > 0])


def follower_ends(region, key_paths, lead, f_lead, step, r, affect):
    """[(track, end frame, weight)] following the leader: same end side; weight 1, or the brush falloff of the
    screen distance between the ends (within r) for 'FALLOFF'. Zero weights are dropped."""
    c = screen(region, lead.world(f_lead))

    def weight(t, f):
        d = screen_dist(region, t.world(f), c) if c else math.inf
        return 1.0 if affect == 'ALL' else falloff(d / r) if d < r else 0.0

    ends = ((t, t.sampled_frames()[-1] if step > 0 else t.sampled_frames()[0]) for t in key_paths if t is not lead)
    return [(t, f, w) for t, f in ends if (w := weight(t, f)) > 0.0]


class Extend(NewKeysBrush):
    def press(self, context, event):
        s = self.stroke
        r, _ = s.radius_strength(context, event)
        hits = [(hit, t) for t in s.key_paths  # key paths whose end key (last or first) is under the brush
                if (hit := key_path_end(s.region, t, s.start, r)) and is_shown(t.shown, hit[1])]
        if not hits:
            return "Extend: start the stroke on the first or last key"
        self.affect = user_settings().extend_affect
        if self.affect == 'UNDER':
            self.leads, self.followers = [(t, f, step) for (_, f, step), t in hits], []
        else:  # the nearest end leads, the other selected key paths follow (weights again at every step)
            (_, f, step), lead = min(hits, key=lambda hit: hit[0][0])
            self.leads = [(lead, f, step)]
            self.followers = follower_ends(s.region, s.key_paths, lead, f, step, r, self.affect)
        super().press(context, event)

    def move(self, context, event):
        super().move(context, event)
        if self.affect == 'FALLOFF':  # follower weights: this step's size
            lead, f, step = self.leads[0]
            r, _ = self.stroke.radius_strength(context, event)
            self.followers = follower_ends(self.stroke.region, self.stroke.key_paths, lead, f, step, r, self.affect)

    def add_keys(self, context):
        for t, f_end, step in self.leads:
            lead_end = t.world(f_end)
            pts = self.new_points(context, t, f_end, step)
            lead_keys = [(f_end + step * k, p) for k, p in enumerate(pts, 1)]  # frames after / before the end
            put_keys(t, f_end, lead_keys)
            for follower, f, weight in self.followers:
                follow_key_path(follower, f, step, weight, lead_keys, lead_end)

    def overlay(self, context):
        """Also the followers: (weight, end on screen, the stroke shifted to that end and scaled by weight)."""
        start = self.stroke_trail[0][1]
        follow = [(w, s, [s + (xy - start) * w for _, xy in self.stroke_trail])
                  for t, f, w in self.followers if (s := screen(self.stroke.region, t.world(f)))]
        return dict(super().overlay(context), follow=follow)
