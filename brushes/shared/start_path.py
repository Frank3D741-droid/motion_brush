"""The path at stroke start, which the slide brushes move keys along."""
from bisect import bisect_right
from itertools import accumulate, pairwise
import math

from .screen import move_world, screen, segment_param


# --- slide along the path (spacing only; keys stay on the stroke-start path) ---

def cumlen(pts):
    return [0.0, *accumulate((b - a).length for a, b in pairwise(pts))]


def point_at(pts, lens, d):
    i = min(max(bisect_right(lens, d) - 1, 0), len(pts) - 2)
    seg = lens[i + 1] - lens[i]
    return pts[i].lerp(pts[i + 1], (d - lens[i]) / seg if seg else 0.0)


def sample_times(key_path, step=0.25):
    """Times from the first to the last key, every ~step frames."""
    fr = key_path.sampled_frames()
    n = max(1, round((fr[-1] - fr[0]) / step))
    return [fr[0] + (fr[-1] - fr[0]) * i / n for i in range(n + 1)]


class StartPath:
    """Dense world polyline of a track's path (first..last key, every `step` frames) at stroke start,
    and each key's arc length u along it. World from F-Curve values via the nearest key's Jacobian.
    Cycle (key_path.ring()): the polyline is the loop Start..End only (it closes: End is Start's pose); u may run
    past either end and goes round (point()); End's u = Start's u + the loop length."""

    def __init__(self, key_path, step=0.25):
        ring = key_path.ring()
        fr = ring or key_path.sampled_frames()
        n = max(1, round((fr[-1] - fr[0]) / step))
        self.pts = [key_path.world_at(fr[0] + (fr[-1] - fr[0]) * i / n) for i in range(n + 1)]
        self.lens = cumlen(self.pts)
        self.loop = bool(ring)
        self.arc_length = {f: self.lens[round((f - fr[0]) / (fr[-1] - fr[0]) * n)] for f in fr}

    def point(self, u):
        """World point at arc length u (round the loop when the path is one)."""
        return point_at(self.pts, self.lens, u % self.lens[-1] if self.loop and self.lens[-1] else u)

    def wrap(self, d):
        """An arc length difference; on a loop the shorter way round (-half .. +half the loop length)."""
        half = self.lens[-1] / 2
        return (d + half) % self.lens[-1] - half if self.loop and half else d


def slide_to(key_path, start_path, f, u):
    """Move key f to arc length u, kept between its neighbours; first/last keys stay. Cycle seam: Start slides
    round the seam (between the key before End and the key after Start) and End, the same pose, goes with it."""
    fr = key_path.sampled_frames()
    i = key_path.order_of(f)
    ring = key_path.ring()
    if ring and f == ring[-1]:
        return  # End follows Start
    if ring and f == ring[0]:
        g, loop = start_path.arc_length, start_path.lens[-1]
        lo, hi = g[ring[-2]] - loop + 1e-4, g[ring[1]] - 1e-4
        g[f] = min(max(u, lo), hi) if lo < hi else g[f]
        g[ring[-1]] = g[f] + loop
        delta = start_path.point(g[f]) - key_path.world(f)
        for seam_key in (ring[0], ring[-1]):
            move_world(key_path, seam_key, delta)
        return
    if i in (0, len(fr) - 1):
        return
    lo, hi = start_path.arc_length[fr[i - 1]] + 1e-4, start_path.arc_length[fr[i + 1]] - 1e-4
    start_path.arc_length[f] = min(max(u, lo), hi) if lo < hi else start_path.arc_length[f]
    move_world(key_path, f, start_path.point(start_path.arc_length[f]) - key_path.world(f))


def screen_tangent(region, start_path, u):
    """(unit screen direction of increasing u, arc length per px) at u, or (None, 0)."""
    step = max(start_path.lens[-1] * 1e-3, 1e-5)
    u0, u1 = (u - step, u + step) if start_path.loop else (max(u - step, 0.0), min(u + step, start_path.lens[-1]))
    a, b = (screen(region, start_path.point(x)) for x in (u0, u1))
    px = (b - a).length if a and b else 0.0
    return ((b - a) / px, (u1 - u0) / px) if px > 1e-6 else (None, 0.0)


def closest_arclen(region, start_path, c):
    """Arc length of the guide point nearest (on screen) to c."""
    scr = [screen(region, p) for p in start_path.pts]

    def hit(i):
        a, b = scr[i], scr[i + 1]
        if not (a and b):
            return math.inf, 0.0
        t = segment_param(c, a, b)
        return (a.lerp(b, t) - c).length, start_path.lens[i] + t * (start_path.lens[i + 1] - start_path.lens[i])

    return min(map(hit, range(len(scr) - 1)))[1]
