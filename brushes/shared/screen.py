"""Screen-space helpers shared by the brushes."""
import math

import numpy as np
from bpy_extras.view3d_utils import location_3d_to_region_2d, region_2d_to_location_3d
from mathutils import Vector

from ... import falloff as presets
from ...properties import user_settings

# ---- projecting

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
    depth = np.where(ok, homogeneous[:, 3], 1.0)[:, None]
    return half + half * homogeneous[:, :2] / depth, ok


def view_point(region, xy, depth):
    return region_2d_to_location_3d(region, region.data, xy, depth)


def screen_dist(region, p, c):
    """Screen distance (px) from world point p to region point c; inf when p doesn't project (behind the view)."""
    s = screen(region, p)
    return (s - c).length if s else math.inf


def world_radius(region, center, r, depth):
    edge = view_point(region, center + Vector((r, 0)), depth)
    return (edge - view_point(region, center, depth)).length


# ---- picking keys

def editable_frames(key_path):
    """The key frames no mask protects."""
    frames = [f for f in key_path.sampled_frames() if f not in key_path.protected]
    return frames


def nearest_key(region, keys, center, cur):
    """(screen distance, track, frame) of the (track, frame) in keys nearest to center; keys on the same spot
    (a hold) go to the one nearest frame cur. (inf, None, None) if keys is empty."""
    hits = [(screen_dist(region, t.point(f), center), t, f) for t, f in keys]

    def closest_then_current(hit):
        return round(hit[0]), abs(hit[2] - cur)

    nearest = min(hits, key=closest_then_current, default=(math.inf, None, None))
    return nearest


def in_brush(region, key_path, center, r, frozen=None):
    """[(frame, weight 0..1)] of keys inside the brush (masked keys left out, or the frames in `frozen`)."""
    frozen = key_path.protected if frozen is None else frozen
    points = ((f, screen(region, key_path.world(f))) for f in key_path.sampled_frames() if f not in frozen)
    distances = ((f, (s - center).length) for f, s in points if s)
    weights = [(f, falloff(distance / r)) for f, distance in distances if distance < r]
    return weights


def keys_near(region, key_paths, center, reach):
    """[(track, frame, screen distance)] of the editable keys within reach (px) of center."""
    distances = ((t, f, screen_dist(region, t.world(f), center)) for t in key_paths for f in editable_frames(t))
    near = [(t, f, distance) for t, f, distance in distances if distance < reach]
    return near


def keys_with_neighbours(key_path):
    """{key frame: (previous key frame, next key frame)} for every key except the first and the last. Cycle: the
    two seam keys (one pose) both get the key before End and the key after Start."""
    frames = key_path.sampled_frames()
    neighbours = {f: (a, b) for a, f, b in zip(frames, frames[1:], frames[2:])}
    ring = key_path.ring()
    if ring:
        neighbours[ring[0]] = neighbours[ring[-1]] = (ring[-2], ring[1])
    return neighbours


# ---- moving keys

def move_world(key_path, f, delta):
    key_path.write(f, key_path.location[f] + key_path.channel_offset(f, delta))
