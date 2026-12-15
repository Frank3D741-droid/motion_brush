"""Mask: Circle, Box, Lasso and Extreme modes (the keyframe selection is the mask)."""
from itertools import pairwise

from mathutils import Vector

from ..constants import EXTREME_SNAP_FRAMES, EXTREME_SNAP_PX, SNAP_KINDS
from ..properties import user_settings
from ..runs import consecutive_runs
from .shared.base import Brush, DabBrush, GestureBrush
from .shared.screen import editable_frames, in_brush, nearest_key, screen, screen_dist
from .trim import inside

# ---- Circle, Box and Lasso

def box_corners(a, b):
    return [a, Vector((b.x, a.y)), b, Vector((a.x, b.y))]


def box_mask(region, key_path, a, b, deselect):
    """Box Mask: select (or deselect) the shown keys whose screen position is inside the box a-b."""
    low, high = Vector((min(a.x, b.x), min(a.y, b.y))), Vector((max(a.x, b.x), max(a.y, b.y)))
    for f in editable_frames(key_path):
        s = screen(region, key_path.world(f))
        if s and low.x <= s.x <= high.x and low.y <= s.y <= high.y:
            key_path.set_selected(f, not deselect)


def lasso_mask(region, key_path, lasso, deselect):
    """Lasso Mask: select (or deselect) the shown keys whose screen position is inside the lasso."""
    for f in editable_frames(key_path):
        if inside(lasso, screen(region, key_path.world(f))):
            key_path.set_selected(f, not deselect)


def dab_mask(region, key_path, center, r, deselect):
    """Mask brush: select (or deselect) the keys under the brush; falloff ignored, like a selection."""
    for f, _ in in_brush(region, key_path, center, r):
        key_path.set_selected(f, not deselect)


# ---- finding extremes

def runs(flags):
    """[(start, end)] index runs where flags is true."""
    true_indices = (i for i, on in enumerate(flags) if on)
    spans = [(run[0], run[-1]) for run in consecutive_runs(true_indices)]
    return spans


def whole_loop(key_path, frames):
    """The frames are a whole Cycle loop (Start .. End): no path ends."""
    ring = key_path.ring()
    is_whole = bool(ring and frames and frames[0] == ring[0] and frames[-1] == ring[-1])
    return is_whole


def speeds(frames, points):
    """Speed at every point: path length over its two segments (not the chord: a chord would cut corners and fake a
    slowdown) / frames."""
    last = len(points) - 1

    def speed(i):
        before, after = max(i - 1, 0), min(i + 1, last)
        length = (points[i] - points[before]).length + (points[after] - points[i]).length
        return length / max(frames[after] - frames[before], 1e-9)

    return [speed(i) for i in range(len(points))]


def hold_indices(points):
    """Arrival and departure of the holds (keys on the same spot, also at the path's start / end)."""
    extent = max(((p - points[0]).length for p in points), default=0.0)
    still = 1e-6 * max(extent, 1e-9)
    for a, b in runs((q - p).length <= still for p, q in pairwise(points)):
        yield a
        yield b + 1


def side_peak(speed, i, steps, eps):
    """Highest speed walking from i until the speed drops below speed[i] (topographic prominence)."""
    peak = 0.0
    for m in steps:
        if speed[m] < speed[i] - eps:
            break
        peak = max(peak, speed[m])
    return peak


def slow_indices(speed, prominence):
    """Local minima of a moving speed (speed > 0; holds are found apart) whose peaks on both sides are
    >= speed × (1 + prominence). A plateau counts once, at its middle."""
    n = len(speed)
    eps = 1e-6 * max(max(speed), 1e-9)
    i = 1
    while i < n - 1:
        j = i
        while j + 1 < n and abs(speed[j + 1] - speed[i]) <= eps:  # plateau i..j
            j += 1
        is_minimum = (speed[i] > eps and j + 1 < n
                      and speed[i - 1] > speed[i] + eps and speed[j + 1] > speed[i] + eps)
        if is_minimum:
            before = side_peak(speed, i, range(i - 1, -1, -1), eps)
            after = side_peak(speed, i, range(j + 1, n), eps)
            if min(before, after) >= speed[i] * (1.0 + prominence):
                yield (i + j) // 2
        i = j + 1


def turn_angle(points, i, window):
    """Angle between P[i-window]→P[i] and P[i]→P[i+window]; 0 near the ends and on a hold."""
    if not window <= i < len(points) - window:
        return 0.0
    incoming, outgoing = points[i] - points[i - window], points[i + window] - points[i]
    if incoming.length <= 1e-9 or outgoing.length <= 1e-9:
        return 0.0
    return incoming.angle(outgoing, 0.0)


def sharp_indices(points, angle, window):
    """The sharpest point of every run turning more than angle."""
    turn = [turn_angle(points, i, max(1, window)) for i in range(len(points))]
    for a, b in runs(t > angle for t in turn):
        yield max(range(a, b + 1), key=lambda i: turn[i])


def find_extremes(points, prominence, angle, window, ends=True):
    """{frame: kinds} for a path [(frame, world point)] in frame order; kinds ⊂ {'SPEED', 'DIRECTION', 'END'}.
    SPEED: hold arrivals and departures, and slow points. DIRECTION: sharp turns (angle in radians). END: first and
    last key (not with ends=False: a whole Cycle loop has no ends)."""
    if not points:
        return {}
    frames, positions = [f for f, _ in points], [p for _, p in points]
    kinds = {f: set() for f in frames}
    if ends:
        kinds[frames[0]].add('END')
        kinds[frames[-1]].add('END')
    for i in [*hold_indices(positions), *slow_indices(speeds(frames, positions), prominence)]:
        kinds[frames[i]].add('SPEED')
    for i in sharp_indices(positions, angle, window):
        kinds[frames[i]].add('DIRECTION')
    return {f: found for f, found in kinds.items() if found}


def extreme_climb(dist, i, n):
    """Index nearest the cursor reached by stepping one key at a time from i (dist(j) = screen distance), so
    the end never jumps to another part of the path that overlaps on screen."""
    while True:
        best = min((j for j in (i - 1, i, i + 1) if 0 <= j < n), key=dist)
        if best == i:
            return i
        i = best


# ---- the brushes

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


class MaskLasso(GestureBrush):
    def move(self, context, event):
        if (self.stroke.pos - self.gesture[-1]).length >= 3.0:
            self.gesture.append(self.stroke.pos)

    def apply(self, key_path):
        if len(self.gesture) > 2:
            lasso_mask(self.stroke.region, key_path, self.gesture, deselect=self.stroke.invert)


class MaskExtreme(Brush):
    """Press: anchor on an extreme; slide along the path to grow the range; release selects it."""

    def snap_kinds(self):
        return SNAP_KINDS[user_settings().extreme_snap]

    def extremes_of(self, key_path, frames):
        user = user_settings()
        points = [(f, key_path.world(f)) for f in frames]
        ends = not whole_loop(key_path, frames)
        return find_extremes(points, user.extreme_prominence, user.extreme_angle, user.extreme_window, ends=ends)

    def press(self, context, event):
        """Find the extremes of the shown keys (the Path Range ends count as path ends), anchor on the one nearest the
        press (any key with Snap To None); the range grows over the shown keys only."""
        stroke, allowed = self.stroke, self.snap_kinds()
        shown = {t: editable_frames(t) for t in stroke.key_paths}
        self.extremes = {t: self.extremes_of(t, frames) for t, frames in shown.items()}

        def can_start(t, f):
            allows = not allowed or self.extremes[t].get(f, set()) & allowed
            return allows

        candidates = [(t, f) for t in stroke.key_paths for f in shown[t] if can_start(t, f)]
        if not candidates:
            return "No extreme to start from (try Snap To: None, or check the mask)"
        current = context.scene.frame_current
        _, t, f = nearest_key(stroke.region, candidates, stroke.start, current)
        self.key_path, self.frames = t, shown[t]
        self.anchor = self.end = self.frames.index(f)
        return None

    def move(self, context, event):
        """Grow the range one key at a time toward the cursor, then snap to an allowed extreme close to it."""
        t, frames = self.key_path, self.frames

        def distance(i):
            pixels = screen_dist(self.stroke.region, t.world(frames[i]), self.stroke.pos)
            return pixels

        i = extreme_climb(distance, self.end, len(frames))
        allowed = self.snap_kinds()

        def snaps(j):
            snappable = self.extremes[t].get(frames[j], set()) & allowed and distance(j) <= EXTREME_SNAP_PX
            return snappable

        first, past = max(0, i - EXTREME_SNAP_FRAMES), min(len(frames), i + EXTREME_SNAP_FRAMES + 1)
        near = [j for j in range(first, past) if snaps(j)]
        self.end = min(near, key=distance) if near else i

    def selected_range(self):
        low, high = sorted((self.anchor, self.end))
        return self.frames[low:high + 1]

    def release(self, context):
        for f in self.selected_range():
            self.key_path.set_selected(f, not self.stroke.invert)

    def selected_after_release(self, key_path, f, selected):
        if key_path is self.key_path and f in self.selected_range():
            return not self.stroke.invert
        return selected

    def markers(self):
        """[(screen point, kinds)] of the extremes of the snapped kinds."""
        t, allowed = self.key_path, self.snap_kinds()
        for f, kinds in self.extremes[t].items():
            if not kinds & allowed:
                continue
            s = screen(self.stroke.region, t.world(f))
            if s:
                yield s, kinds & allowed

    def overlay(self, context):
        """The markers and the range label; the range itself shows in the mask."""
        frames = self.selected_range()
        label = f"{int(frames[0])}–{int(frames[-1])}"
        return {"extreme": (list(self.markers()), label)}
