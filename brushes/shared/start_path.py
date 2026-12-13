"""The path at stroke start, which the slide brushes move keys along (spacing only; keys stay on that path)."""
import math
from bisect import bisect_right
from itertools import accumulate, pairwise

from ...segment import segment_param
from .screen import move_world, screen


def cumlen(pts):
    lengths = [0.0, *accumulate((b - a).length for a, b in pairwise(pts))]
    return lengths


def point_at(pts, lens, d):
    i = min(max(bisect_right(lens, d) - 1, 0), len(pts) - 2)
    length = lens[i + 1] - lens[i]
    fraction = (d - lens[i]) / length if length else 0.0
    return pts[i].lerp(pts[i + 1], fraction)


def sample_times(key_path, step=0.25):
    """Times from the first to the last key, every ~step frames."""
    frames = key_path.sampled_frames()
    n = max(1, round((frames[-1] - frames[0]) / step))
    first, span = frames[0], frames[-1] - frames[0]
    times = [first + span * i / n for i in range(n + 1)]
    return times


class StartPath:
    """Dense world polyline of a track's path (first..last key, every `step` frames) at stroke start,
    and each key's arc length u along it. World from F-Curve values via the nearest key's Jacobian.
    Cycle (key_path.ring()): the polyline is the loop Start..End only (it closes: End is Start's pose); u may run
    past either end and goes round (point()); End's u = Start's u + the loop length."""

    def __init__(self, key_path, step=0.25):
        ring = key_path.ring()
        frames = ring or key_path.sampled_frames()
        first, span = frames[0], frames[-1] - frames[0]
        n = max(1, round(span / step))
        self.pts = [key_path.world_at(first + span * i / n) for i in range(n + 1)]
        self.lens = cumlen(self.pts)
        self.loop = bool(ring)

        def sample_of(f):
            return round((f - first) / span * n)

        self.arc_length = {f: self.lens[sample_of(f)] for f in frames}

    def point(self, u):
        """World point at arc length u (round the loop when the path is one)."""
        if self.loop and self.lens[-1]:
            u %= self.lens[-1]
        return point_at(self.pts, self.lens, u)

    def wrap(self, d):
        """An arc length difference; on a loop the shorter way round (-half .. +half the loop length)."""
        half = self.lens[-1] / 2
        if not (self.loop and half):
            return d
        return (d + half) % self.lens[-1] - half


def slide_seam(key_path, start_path, ring, u):
    """Cycle: Start slides round the seam (between the key before End and the key after Start) and End, the same
    pose, goes with it."""
    arc, loop = start_path.arc_length, start_path.lens[-1]
    low, high = arc[ring[-2]] - loop + 1e-4, arc[ring[1]] - 1e-4
    if low < high:
        arc[ring[0]] = min(max(u, low), high)
    arc[ring[-1]] = arc[ring[0]] + loop
    delta = start_path.point(arc[ring[0]]) - key_path.world(ring[0])
    for seam_key in (ring[0], ring[-1]):
        move_world(key_path, seam_key, delta)


def slide_to(key_path, start_path, f, u):
    """Move key f to arc length u, kept between its neighbours; first/last keys stay."""
    frames = key_path.sampled_frames()
    i = key_path.order_of(f)
    ring = key_path.ring()
    if ring and f == ring[-1]:
        return  # End follows Start
    if ring and f == ring[0]:
        slide_seam(key_path, start_path, ring, u)
        return
    if i in (0, len(frames) - 1):
        return
    arc = start_path.arc_length
    low, high = arc[frames[i - 1]] + 1e-4, arc[frames[i + 1]] - 1e-4
    if low < high:
        arc[f] = min(max(u, low), high)
    move_world(key_path, f, start_path.point(arc[f]) - key_path.world(f))


def screen_tangent(region, start_path, u):
    """(unit screen direction of increasing u, arc length per px) at u, or (None, 0)."""
    total = start_path.lens[-1]
    step = max(total * 1e-3, 1e-5)
    u0, u1 = u - step, u + step
    if not start_path.loop:
        u0, u1 = max(u0, 0.0), min(u1, total)
    a, b = (screen(region, start_path.point(x)) for x in (u0, u1))
    px = (b - a).length if a and b else 0.0
    if px <= 1e-6:
        return None, 0.0
    return (b - a) / px, (u1 - u0) / px


def closest_arclen(region, start_path, c):
    """Arc length of the guide point nearest (on screen) to c."""
    points = [screen(region, p) for p in start_path.pts]

    def hit(i):
        a, b = points[i], points[i + 1]
        if not (a and b):
            return math.inf, 0.0
        t = segment_param(c, a, b)
        length = start_path.lens[i + 1] - start_path.lens[i]
        distance = (a.lerp(b, t) - c).length
        return distance, start_path.lens[i] + t * length

    nearest = min(map(hit, range(len(points) - 1)))
    return nearest[1]
