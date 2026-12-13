"""Filling a key path's per-key data: start_world, start_location, location, jacobian."""
import math

from mathutils import Vector

from . import pose_keeper, world_cache
from .targets import (
    jacobian_by_nudges,
    jacobian_from_matrices,
    linear_location,
    world_pos,
)


def paths_by_frame(key_paths_frames):
    """{frame: [key paths that want it]} from (key path, frames) pairs."""
    by_frame = {}
    for key_path, frames in key_paths_frames:
        for f in frames:
            by_frame.setdefault(f, []).append(key_path)
    return by_frame


def measure_now(view_layer, key_path, f):
    """Fill key frame f from the evaluated scene (which must be on f): the Jacobian from the matrices when
    linear_location(), else by unit nudges."""
    target = key_path.target
    base, location = world_pos(target), Vector(target.location)
    jacobian = jacobian_from_matrices(target) if linear_location(target) else None
    if jacobian is None:
        jacobian = jacobian_by_nudges(target, view_layer, base)
    key_path.start_world[f], key_path.start_location[f], key_path.location[f] = base, location.copy(), location.copy()
    key_path.jacobian[f] = jacobian
    key_path.forget_frames()


def measure_keys_by_scene(scene, view_layer, key_paths_frames):
    """Fill the per-key data of (key path, frames) pairs: frame_set once per frame. The current frame and the un-keyed
    edits are restored afterwards."""
    current = scene.frame_current, scene.frame_subframe
    hand = pose_keeper.remember(scene)
    for f, key_paths in sorted(paths_by_frame(key_paths_frames).items()):
        scene.frame_set(math.floor(f), subframe=f - math.floor(f))  # floor: subframe stays 0..1 for f < 0
        for key_path in key_paths:
            measure_now(view_layer, key_path, f)
    scene.frame_set(current[0], subframe=current[1])
    pose_keeper.put_back(hand)


def measure_from_cache(key_path, entry, f):
    location = key_path.channel_location(f)
    key_path.start_world[f] = entry.position(int(f), key_path.basis_translation(f))
    key_path.start_location[f], key_path.location[f] = location, location.copy()
    key_path.jacobian[f] = entry.data(int(f))[2].copy()


def measure_keys(context, key_path, frames):
    """For key frames: from the cache on its up-to-date whole frames (no scene evaluation), else frame by frame. Targets
    whose Jacobian the matrices cannot give exactly are always measured frame by frame."""
    entry = world_cache.lookup(key_path.target) if linear_location(key_path.target) else None

    def cached(f):
        return entry and f == int(f) and entry.is_current(int(f))

    hit = [f for f in frames if cached(f)]
    for f in hit:
        measure_from_cache(key_path, entry, f)
    key_path.forget_frames()
    rest = [f for f in frames if f not in hit]
    if rest:
        measure_keys_by_scene(context.scene, context.view_layer, [(key_path, rest)])
