"""Mask: Brush, Box and Extreme modes (the keyframe selection is the mask)."""
from mathutils import Vector

from ..constants import EXTREME_SNAP_FRAMES, EXTREME_SNAP_PX, SNAP_KINDS
from ..properties import user_settings, file_settings
from .shared.base import Brush, DabBrush, GestureBrush
from .shared.screen import in_brush, nearest_key, screen, screen_dist


def box_corners(a, b):
    return [a, Vector((b.x, a.y)), b, Vector((a.x, b.y))]


def box_mask(region, key_path, a, b, deselect):
    """Box Mask: select (or deselect) the shown keys whose screen position is inside the box a-b."""
    lo, hi = Vector((min(a.x, b.x), min(a.y, b.y))), Vector((max(a.x, b.x), max(a.y, b.y)))
    for f in (f for f in key_path.sampled_frames() if f not in key_path.protected):
        s = screen(region, key_path.world(f))
        if s and lo.x <= s.x <= hi.x and lo.y <= s.y <= hi.y:
            key_path.set_selected(f, not deselect)


def runs(flags):
    """[(start, end)] index runs where flags is true."""
    out, start = [], None
    for i, on in enumerate(list(flags) + [False]):
        if on and start is None:
            start = i
        elif not on and start is not None:
            out.append((start, i - 1))
            start = None
    return out


def whole_loop(key_path, frames):
    """The frames are a whole Cycle loop (Start .. End): no path ends."""
    ring = key_path.ring()
    return bool(ring and frames and frames[0] == ring[0] and frames[-1] == ring[-1])


def find_extremes(points, prominence, angle, window, ends=True):
    """{frame: kinds} for a path [(frame, world point)] in frame order; kinds ⊂ {'SPEED', 'DIRECTION', 'END'}.
    SPEED: a hold's arrival and departure keys (keys on the same spot, also at the path's start / end), and local
    minima of a moving speed (path length of the two neighboring segments / frames)
    whose peaks on both sides are >= v × (1 + prominence).
    DIRECTION: turn between P[i-k]→P[i] and P[i]→P[i+k] above angle (radians); a run keeps its sharpest key.
    END: first and last key (not with ends=False: a whole Cycle loop has no ends)."""
    n = len(points)
    if n == 0:
        return {}
    fr, P = [f for f, _ in points], [p for _, p in points]
    kinds = {f: set() for f in fr}
    if ends:
        kinds[fr[0]].add('END')
        kinds[fr[-1]].add('END')
    lo, hi = (lambda i: max(i - 1, 0)), (lambda i: min(i + 1, n - 1))
    # path length over the two segments (not the chord: a chord would cut corners and fake a slowdown)
    v = [((P[i] - P[lo(i)]).length + (P[hi(i)] - P[i]).length) / max(fr[hi(i)] - fr[lo(i)], 1e-9) for i in range(n)]
    eps = 1e-6 * max(max(v), 1e-9)

    def side_peak(i, steps):
        """Highest speed walking from i until the speed drops below v[i] (topographic prominence)."""
        peak = 0.0
        for m in steps:
            if v[m] < v[i] - eps:
                break
            peak = max(peak, v[m])
        return peak

    # holds (keys on the same spot, also at the path's start / end): arrival and departure keys
    extent = max(((p - P[0]).length for p in P), default=0.0)
    for a, b in runs((P[m + 1] - P[m]).length <= 1e-6 * max(extent, 1e-9) for m in range(n - 1)):
        kinds[fr[a]].add('SPEED')
        kinds[fr[b + 1]].add('SPEED')
    # moving slow points (speed > 0; holds handled above)
    i = 1
    while i < n - 1:
        j = i
        while j + 1 < n and abs(v[j + 1] - v[i]) <= eps:  # plateau i..j
            j += 1
        if v[i] > eps and j + 1 < n and v[i - 1] > v[i] + eps and v[j + 1] > v[i] + eps:
            peak = min(side_peak(i, range(i - 1, -1, -1)), side_peak(i, range(j + 1, n)))
            if peak >= v[i] * (1.0 + prominence):
                kinds[fr[(i + j) // 2]].add('SPEED')
        i = j + 1
    k = max(1, window)
    turn = [(P[i] - P[i - k]).angle(P[i + k] - P[i], 0.0)
            if k <= i < n - k and (P[i] - P[i - k]).length > 1e-9 and (P[i + k] - P[i]).length > 1e-9 else 0.0
            for i in range(n)]
    for a, b in runs(t > angle for t in turn):
        kinds[fr[max(range(a, b + 1), key=lambda i: turn[i])]].add('DIRECTION')
    return {f: ks for f, ks in kinds.items() if ks}


def extreme_climb(dist, i, n):
    """Index nearest the cursor reached by stepping one key at a time from i (dist(j) = screen distance), so
    the end never jumps to another part of the path that overlaps on screen."""
    while True:
        best = min((j for j in (i - 1, i, i + 1) if 0 <= j < n), key=dist)
        if best == i:
            return i
        i = best


def dab_mask(region, key_path, center, r, deselect):
    """Mask brush: select (or deselect) the keys under the brush; falloff ignored, like a selection."""
    for f, _ in in_brush(region, key_path, center, r):
        key_path.set_selected(f, not deselect)


class Mask(DabBrush):
    """Select keys under the brush (invert: deselect)."""

    def dab(self, context, key_path, center, r, strength):
        dab_mask(self.stroke.region, key_path, center, r, self.stroke.invert)

    def after_dab(self, context):  # the keyframe selection also shows in the Dope Sheet / Graph Editor
        for area in context.screen.areas:
            area.tag_redraw()


class MaskBox(GestureBrush):
    def apply(self, key_path):
        if len(self.gesture) == 2:
            box_mask(self.stroke.region, key_path, *self.gesture, deselect=self.stroke.invert)


class MaskExtreme(Brush):
    """Press: anchor on an extreme; slide along the path to grow the range; release selects it."""

    def snap_kinds(self):
        return SNAP_KINDS[user_settings().extreme_snap]

    def press(self, context, event):
        """Find the extremes of the shown keys (the Path Range ends count as path ends), anchor on the one nearest the
        press (any key with Snap To None); the range grows over the shown keys only."""
        s, allowed = self.stroke, self.snap_kinds()
        shown = {t: [f for f in t.sampled_frames() if f not in t.protected] for t in s.key_paths}
        self.extremes = {t: find_extremes([(f, t.world(f)) for f in fr], user_settings().extreme_prominence,
                                          user_settings().extreme_angle, user_settings().extreme_window,
                                          ends=not whole_loop(t, fr))
                         for t, fr in shown.items()}
        cand = [(t, f) for t in s.key_paths for f in shown[t]
                if not allowed or self.extremes[t].get(f, set()) & allowed]
        if not cand:
            return "No extreme to start from (try Snap To: None, or check the mask)"
        _, t, f = nearest_key(s.region, cand, s.start, context.scene.frame_current)
        self.key_path, self.frames = t, shown[t]
        self.anchor = self.end = self.frames.index(f)

    def move(self, context, event):
        """Grow the range one key at a time toward the cursor, then snap to an allowed extreme close to it."""
        t, fr = self.key_path, self.frames
        dist = lambda i: screen_dist(self.stroke.region, t.world(fr[i]), self.stroke.pos)
        i = extreme_climb(dist, self.end, len(fr))
        allowed = self.snap_kinds()
        near = [j for j in range(max(0, i - EXTREME_SNAP_FRAMES), min(len(fr), i + EXTREME_SNAP_FRAMES + 1))
                if self.extremes[t].get(fr[j], set()) & allowed and dist(j) <= EXTREME_SNAP_PX]
        self.end = min(near, key=dist) if near else i

    def selected_range(self):
        lo, hi = sorted((self.anchor, self.end))
        return self.frames[lo:hi + 1]

    def release(self, context):
        for f in self.selected_range():
            self.key_path.set_selected(f, not self.stroke.invert)

    def selected_after_release(self, key_path, f, selected):
        return not self.stroke.invert if key_path is self.key_path and f in self.selected_range() else selected

    def overlay(self, context):
        """Markers [(screen, kinds)] of the snapped kinds and the range label; the range itself shows in the mask."""
        t, fr, allowed = self.key_path, self.selected_range(), self.snap_kinds()
        markers = [(s, ks & allowed) for f, ks in self.extremes[t].items()
                   if ks & allowed and (s := screen(self.stroke.region, t.world(f)))]
        return dict(extreme=(markers, f"{int(fr[0])}–{int(fr[-1])}"))
