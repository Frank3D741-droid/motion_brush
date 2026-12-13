# SPDX-License-Identifier: GPL-3.0-or-later
"""Keep hand-made (unkeyed) transforms across frame stepping."""
import bpy
import numpy as np

_SIZES = {"location": 3, "rotation_euler": 3, "rotation_quaternion": 4, "rotation_axis_angle": 4, "scale": 3}


def _read(bones, attr):
    values = np.empty(len(bones) * _SIZES[attr], np.float32)
    bones.foreach_get(attr, values)
    return values.reshape(-1, _SIZES[attr])


def _object_values(obj):
    return {attr: tuple(getattr(obj, attr)) for attr in _SIZES}


def _bone_values(obj):
    if not obj.pose:
        return {}
    return {attr: _read(obj.pose.bones, attr) for attr in _SIZES}


def remember(scene):
    """The current transforms of every animated object of the scene and of its pose bones."""
    animated = (obj for obj in scene.objects if obj.animation_data)
    kept = [(obj, _object_values(obj), _bone_values(obj)) for obj in animated]
    return kept


def _keyed(target):
    """(object, bone name or None) of a target."""
    if isinstance(target, bpy.types.PoseBone):
        return target.id_data, target.name
    return target, None


def put_back(remembered, location_from_keys=()):
    """Restore remember()'s transforms, except the location of the objects / pose bones in location_from_keys."""
    keyed = set(map(_keyed, location_from_keys))
    for obj, own, bones in remembered:
        _put_back_object(obj, own, (obj, None) in keyed)
        keyed_bones = [name for owner, name in keyed if owner == obj and name is not None]
        _put_back_bones(obj, bones, keyed_bones)


def _put_back_object(obj, own, keep_location):
    for attr, value in own.items():
        if keep_location and attr == "location":
            continue
        if tuple(getattr(obj, attr)) != value:
            setattr(obj, attr, value)


def _put_back_bones(obj, remembered, keyed_names):
    changed = False
    for attr, old in remembered.items():
        now = _read(obj.pose.bones, attr)
        wanted = old.copy()
        if attr == "location":
            rows = [i for i in map(obj.pose.bones.find, keyed_names) if i >= 0]
            wanted[rows] = now[rows]
        if not np.array_equal(now, wanted):
            obj.pose.bones.foreach_set(attr, wanted.ravel())
            changed = True
    if changed:  # foreach_set tags nothing; 'DATA' re-evaluates the pose without re-applying animation
        obj.update_tag(refresh={'DATA'})
