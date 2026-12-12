"""Screen-space helpers shared by the brushes."""
import math

from bpy_extras.view3d_utils import location_3d_to_region_2d, region_2d_to_location_3d
from mathutils import Vector
import numpy as np

from ... import falloff as presets
from ...properties import user_settings, file_settings


# --- brush math ---

def falloff(x):
    """Strength at x (0 center .. 1 edge) for the chosen Falloff preset."""
    return presets.falloff(x, user_settings().falloff)


def screen(region, p):
    return location_3d_to_region_2d(region, region.data, p)


def screen_array(region, pts):
    """screen() for n world points at once (numpy, as view3d_utils.location_3d_to_region_2d): (n×2 region points,
    n bools: in front of the view -- the others have no screen point)."""
    pts = np.asarray(pts, dtype=float).reshape(-1, 3)
    homogeneous = np.c_[pts, np.ones(len(pts))] @ np.array(region.data.perspective_matrix).T
    ok = homogeneous[:, 3] > 0.0
    half = np.array([region.width / 2.0, region.height / 2.0])
    return half + half * homogeneous[:, :2] / np.where(ok, homogeneous[:, 3], 1.0)[:, None], ok


def view_point(region, xy, depth):
    return region_2d_to_location_3d(region, region.data, xy, depth)


def screen_dist(region, p, c):
    """Screen distance (px) from world point p to region point c; inf when p doesn't project (behind the view)."""
    s = screen(region, p)
    return (s - c).length if s else math.inf


def nearest_key(region, keys, center, cur):
    """(screen distance, track, frame) of the (track, frame) in keys nearest to center; keys on the same spot
    (a hold) go to the one nearest frame cur. (inf, None, None) if keys is empty."""
    hits = [(screen_dist(region, t.point(f), center), t, f) for t, f in keys]
    return min(hits, key=lambda hit: (round(hit[0]), abs(hit[2] - cur)), default=(math.inf, None, None))


def world_radius(region, center, r, depth):
    return (view_point(region, center + Vector((r, 0)), depth) - view_point(region, center, depth)).length


def in_brush(region, key_path, center, r, frozen=None):
    """[(frame, weight 0..1)] of keys inside the brush (masked keys left out, or the frames in `frozen`)."""
    frozen = key_path.protected if frozen is None else frozen
    pts = ((f, screen(region, key_path.world(f))) for f in key_path.sampled_frames() if f not in frozen)
    return [(f, falloff((s - center).length / r)) for f, s in pts if s and (s - center).length < r]


def move_world(key_path, f, delta):
    key_path.write(f, key_path.location[f] + key_path.channel_offset(f, delta))


def segment_param(p, a, b):
    """Parameter (0..1, clamped) of the point on segment a-b nearest to p (2D or 3D)."""
    ab = b - a
    return max(0.0, min(1.0, (p - a).dot(ab) / ab.length_squared)) if ab.length_squared else 0.0


def seg_dist(p, a, b):
    return (p - a.lerp(b, segment_param(p, a, b))).length


def keys_with_neighbours(key_path):
    """{key frame: (previous key frame, next key frame)} for every key except the first and the last. Cycle: the
    two seam keys (one pose) both get the key before End and the key after Start."""
    fr = key_path.sampled_frames()
    nb = {f: (a, b) for a, f, b in zip(fr, fr[1:], fr[2:])}
    ring = key_path.ring()
    if ring:
        nb[ring[0]] = nb[ring[-1]] = (ring[-2], ring[1])
    return nb


def keys_near(region, key_paths, center, reach):
    """[(track, frame, screen distance)] of the editable keys within reach (px) of center."""
    return [(t, f, d) for t in key_paths for f in t.sampled_frames()
            if f not in t.protected and (d := screen_dist(region, t.world(f), center)) < reach]
