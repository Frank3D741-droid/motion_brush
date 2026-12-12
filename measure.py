"""Filling a key path's per-key data: start_world, start_location, location, jacobian."""
import math

from mathutils import Vector

from . import pose_keeper, world_cache
from .targets import jacobian_by_nudges, jacobian_from_matrices, linear_location, world_pos


def measure_keys_by_scene(scene, view_layer, key_paths_frames):
    """Fill start_world/start_location/location/jacobian for (key path, frames) pairs: frame_set once per frame; the
    Jacobian from the matrices when linear_location(), else by unit nudges. The current frame and the un-keyed edits
    are restored afterwards."""
    cur = scene.frame_current, scene.frame_subframe
    hand = pose_keeper.remember(scene)
    by_frame = {}
    for t, frames in key_paths_frames:
        for f in frames:
            by_frame.setdefault(f, []).append(t)
    for f, key_paths in sorted(by_frame.items()):
        scene.frame_set(math.floor(f), subframe=f - math.floor(f))  # floor: subframe stays 0..1 for f < 0
        for t in key_paths:
            base, loc = world_pos(t.target), Vector(t.target.location)
            j = jacobian_from_matrices(t.target) if linear_location(t.target) else None
            t.start_world[f], t.start_location[f], t.location[f] = base, loc.copy(), loc.copy()
            t.jacobian[f] = j if j is not None else jacobian_by_nudges(t.target, view_layer, base)
            t.forget_frames()
    scene.frame_set(cur[0], subframe=cur[1])
    pose_keeper.put_back(hand)


def measure_keys(context, key_path, frames):
    """For key frames: from the cache on its up-to-date whole frames (no scene evaluation), else frame by frame. Targets
    whose Jacobian the matrices cannot give exactly are always measured frame by frame."""
    entry = world_cache.lookup(key_path.target) if linear_location(key_path.target) else None
    hit = [f for f in frames if entry and f == int(f) and entry.is_current(int(f))]
    for f in hit:
        loc = key_path.channel_location(f)
        key_path.start_world[f] = entry.position(int(f), key_path.basis_translation(f))
        key_path.start_location[f], key_path.location[f] = loc, loc.copy()
        key_path.jacobian[f] = entry.data(int(f))[2].copy()
    key_path.forget_frames()
    rest = [f for f in frames if f not in hit]
    if rest:
        measure_keys_by_scene(context.scene, context.view_layer, [(key_path, rest)])
