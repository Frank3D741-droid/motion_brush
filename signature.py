"""What a target's motion path depends on, as a number that stays equal as long as the gathered path stays valid.

A node is (object, bone name or None): the target itself, its parents, and what constraints and drivers read."""
import math
import re
from functools import cache
from types import SimpleNamespace

import bpy
import numpy as np

from .targets import channelbag

_BONE_PATH = re.compile(r'pose\.bones\["((?:[^"\\]|\\.)*)"\]')
_TRANSFORMS = ("location", "rotation_euler", "rotation_quaternion", "rotation_axis_angle", "scale")
_VOLATILE = {"rna_type", "active", "show_expanded", "is_valid", "error_location", "error_rotation",
             "is_override_data", "execution_time", "action_suitable_slots"}
_ROTATION_PATHS = {"QUATERNION": "rotation_quaternion", "AXIS_ANGLE": "rotation_axis_angle"}
_DELTAS = ("delta_location", "delta_rotation_euler", "delta_rotation_quaternion", "delta_scale")


# ---- nodes

def node_of(target):
    node = (target.id_data, target.name) if isinstance(target, bpy.types.PoseBone) else (target, None)
    return node


def reference(obj, bone):
    node = (obj, bone if bone and obj.pose and bone in obj.pose.bones else None)
    return node


def written(bone):
    """The bone name as written in data paths; "" stands for the object itself."""
    name = "" if bone is None else bpy.utils.escape_identifier(bone)
    return name


def path_prefix(bone):
    prefix = "" if bone is None else f'pose.bones["{written(bone)}"].'
    return prefix


def bone_in_path(path):
    """The bone (as written) a data path belongs to; "" for the object's own."""
    match = _BONE_PATH.match(path)
    return match[1] if match else ""


def holder_of(node):
    """The object or pose bone itself."""
    obj, bone = node
    return obj if bone is None else obj.pose.bones[bone]


def parent_of(node):
    obj, bone = node
    if bone is not None:
        parent = obj.pose.bones[bone].parent
        return (obj, parent.name if parent else None)
    if obj.parent is None:
        return None
    parent = reference(obj.parent, obj.parent_bone if obj.parent_type == 'BONE' else None)
    return parent


def chain_of(node):
    """The node and everything above it."""
    while node:
        yield node
        node = parent_of(node)


# ---- what constraints, drivers and NLA read

def constraint_targets(constraint):
    """(object, bone) pairs as the constraint names them."""
    if constraint.type == 'ARMATURE':
        pairs = [(t.target, t.subtarget) for t in constraint.targets]
    else:
        pairs = [(getattr(constraint, "target", None), getattr(constraint, "subtarget", "")),
                 (getattr(constraint, "pole_target", None), getattr(constraint, "pole_subtarget", ""))]
    if 'CUSTOM' in (constraint.owner_space, constraint.target_space):
        pairs.append((constraint.space_object, constraint.space_subtarget))
    return pairs


def constraint_references(constraint):
    """The nodes a constraint reads."""
    nodes = [reference(obj, bone) for obj, bone in constraint_targets(constraint) if obj]
    return nodes


def drivers_of(idb):
    animation = getattr(idb, "animation_data", None)
    return animation.drivers if animation else ()


def driver_targets(curve):
    """(variable, target) of a driver that read a data-block."""
    for variable in curve.driver.variables:
        for target in variable.targets:
            if target.id:
                yield variable, target


def driver_reference(variable, target):
    """The node a driver variable's target reads."""
    if variable.type != 'SINGLE_PROP':
        return reference(target.id, target.bone_target)
    match = _BONE_PATH.match(target.data_path)
    node = reference(target.id, match and bpy.utils.unescape_identifier(match[1]))
    return node


def nla_strips(idb):
    animation = idb.animation_data
    if not animation:
        return []
    strips = [(track, strip) for track in animation.nla_tracks for strip in track.strips]
    return strips


# ---- hashable copies of what is read

def _plain(value, path="", animated=frozenset()):
    """A hashable copy of an RNA value; animated properties inside collections are left out."""
    if isinstance(value, (str, int, float, type(None))):
        return value
    if isinstance(value, bpy.types.ID):
        return (value.name_full, getattr(value, "session_uid", 0))
    if isinstance(value, set):
        return frozenset(value)
    if isinstance(value, bpy.types.bpy_struct) and not hasattr(value, "__len__"):
        label = getattr(value, "identifier", getattr(value, "name", ""))
        return label

    def item(i, v):
        copy = _props(v, f"{path}[{i}]", animated) if hasattr(v, "bl_rna") else _plain(v)
        return copy

    return tuple(item(i, v) for i, v in enumerate(value))


def _props(struct, path="", animated=frozenset()):
    """((name, value)) of the properties that are not animated and can change what is gathered."""
    found = []
    for prop in struct.bl_rna.properties:
        name = prop.identifier
        full = f"{path}.{name}"
        if name not in _VOLATILE and full not in animated:
            found.append((name, _plain(getattr(struct, name), full, animated)))
    return tuple(found)


def _bulk(points, attribute, size):
    values = np.empty(len(points) * size, np.float32)
    points.foreach_get(attribute, values)
    return values.tobytes()


def _curve_signature(curve):
    keys = curve.keyframe_points
    handles = (_bulk(keys, name, 2) for name in ("co", "handle_left", "handle_right"))
    easing = (_bulk(keys, name, 1) for name in ("back", "amplitude", "period"))
    described = (curve.data_path, curve.array_index, curve.mute, curve.extrapolation,
                 *handles,
                 *easing,
                 _bulk(curve.sampled_points, "co", 2),
                 tuple((k.interpolation, k.easing) for k in keys),
                 tuple(_props(m) for m in curve.modifiers))
    return described


def _variable_signature(variable, target):
    described = (variable.name, variable.type, _plain(target.id), target.data_path, target.bone_target,
                 target.transform_type, target.transform_space, target.rotation_mode)
    return described


def _driver_signature(curve):
    driver = curve.driver
    variables = tuple(_variable_signature(v, t) for v, t in driver_targets(curve))
    described = (_curve_signature(curve), driver.type, driver.expression, variables)
    return described


def _spline_points(spline):
    points = (_bulk(spline.points, "co", 4), _bulk(spline.bezier_points, "co", 3),
              _bulk(spline.bezier_points, "handle_left", 3), _bulk(spline.bezier_points, "handle_right", 3))
    return points


def _curve_shape(data):
    """What a Follow Path reads of a curve."""
    shape = (data.path_duration, data.use_path_follow, tuple(map(_spline_points, data.splines)))
    return shape


def _strip_state(track, strip):
    return (track.mute, track.is_solo, strip.mute, strip.frame_start, strip.frame_end, strip.action_frame_start,
            strip.action_frame_end, strip.scale, strip.repeat, strip.blend_type, strip.extrapolation,
            strip.use_reverse)


def _bone_state(obj, name):
    pose_bone = obj.pose.bones[name]
    bone = pose_bone.bone
    state = (bone.parent and bone.parent.name, _plain(bone.matrix_local), bone.use_connect, bone.inherit_scale,
             bone.use_inherit_rotation, bone.use_local_location, bone.use_relative_parent, pose_bone.rotation_mode,
             pose_bone.ik_stretch, pose_bone.lock_ik_x, pose_bone.lock_ik_y, pose_bone.lock_ik_z)
    return state


def _curves_in(channelbags):
    for bag in channelbags:
        if bag:
            yield from bag.fcurves


def _curves_by_owner(obj):
    """bone name as written in data paths ("" = the object itself) -> (action curves, NLA curves, drivers)"""
    in_nla = [channelbag(SimpleNamespace(animation_data=s)) for _, s in nla_strips(obj) if s.action]
    bags_per_kind = ([channelbag(obj)], in_nla)
    action, nla = map(_curves_in, bags_per_kind)
    found = {}
    for kind, curves in enumerate((action, nla, drivers_of(obj))):
        for curve in curves:
            found.setdefault(bone_in_path(curve.data_path), ([], [], []))[kind].append(curve)
    return found


def scene_range(scene):
    if scene.use_preview_range:
        return scene.frame_preview_start, scene.frame_preview_end
    return scene.frame_start, scene.frame_end


class Scan:
    """One pass over several targets: every object's F-Curve lists are read once however many targets share it. Make a
    new one for every pass: it remembers what it read."""

    def __init__(self):
        self.index = cache(_curves_by_owner)
        self.animated = cache(self._animated)
        self.animated_paths = cache(self._animated_paths)
        self.node_signature = cache(self._node_signature)

    def curves(self, node):
        """(action curves, NLA curves, drivers) of a node."""
        return self.index(node[0]).get(written(node[1]), ((), (), ()))

    def _animated(self, obj, owner):
        kinds = self.index(obj).get(owner, ())
        channels = frozenset((c.data_path, c.array_index) for curves in kinds for c in curves)
        return channels

    def _animated_paths(self, obj, owner):
        paths = frozenset(path for path, _ in self.animated(obj, owner))
        return paths

    def static_values(self, node, names):
        """The channels that no animation overwrites: their present value is what gathering sees."""
        obj, bone = node
        holder, prefix = holder_of(node), path_prefix(bone)
        animated = self.animated(obj, written(bone))
        found = []
        for name in names:
            for i, value in enumerate(getattr(holder, name)):
                if (prefix + name, i) not in animated:
                    found.append((name, i, value))
        return tuple(found)

    def object_state(self, obj):
        animation = obj.animation_data
        state = (_plain(obj.parent), obj.parent_type, obj.parent_bone, tuple(obj.parent_vertices),
                 _plain(obj.matrix_parent_inverse), obj.rotation_mode,
                 self.static_values((obj, None), _DELTAS),
                 obj.pose and obj.data.pose_position,
                 animation and (animation.use_nla, animation.action_influence, animation.action_blend_type),
                 tuple(_strip_state(track, strip) for track, strip in nla_strips(obj)),
                 _curve_shape(obj.data) if obj.type == 'CURVE' else None)
        return state

    def constraint_signature(self, node, constraint):
        obj, bone = node
        animated = self.animated_paths(obj, written(bone))
        return _props(constraint, constraint.path_from_id(), animated)

    def _node_signature(self, node, is_own):
        """Everything of one node; is_own: the target itself, whose own location / rotation / scale curves are what
        gets brushed, so they are left out."""
        obj, bone = node
        action, nla, drivers = self.curves(node)
        own_paths = {path_prefix(bone) + n for n in _TRANSFORMS} if is_own else set()
        holder = holder_of(node)
        rotation = _ROTATION_PATHS.get(holder.rotation_mode, "rotation_euler")
        state = self.object_state(obj) if bone is None else _bone_state(obj, bone)
        constraints = tuple(self.constraint_signature(node, c) for c in holder.constraints)
        curves = tuple(_curve_signature(c) for c in (*action, *nla) if c.data_path not in own_paths)
        static = () if is_own else self.static_values(node, ("location", rotation, "scale"))
        described = (_plain(obj), bone, state, constraints, curves, tuple(map(_driver_signature, drivers)), static)
        return described

    def references(self, node):
        """The nodes this node reads through constraints and drivers."""
        for constraint in holder_of(node).constraints:
            yield from constraint_references(constraint)
        for driver in self.curves(node)[2]:
            for variable, target in driver_targets(driver):
                if isinstance(target.id, bpy.types.Object):
                    yield driver_reference(variable, target)

    def is_static_input(self, driver, variable, target):
        """A property a driver reads that no animation changes and that is not a transform."""
        if variable.type != 'SINGLE_PROP' or not isinstance(target.id, bpy.types.Object) or not driver.is_valid:
            return False
        if target.data_path in self.animated_paths(target.id, bone_in_path(target.data_path)):
            return False
        is_other = not target.data_path.rpartition(".")[2].startswith(_TRANSFORMS)
        return is_other

    def driver_inputs(self, node):
        """Present values of un-animated properties that drivers read."""
        found = []
        for driver in self.curves(node)[2]:
            for variable, target in driver_targets(driver):
                if self.is_static_input(driver, variable, target):
                    found.append((target.data_path, _plain(target.id.path_resolve(target.data_path))))
        return tuple(found)

    def signature(self, target):
        own = node_of(target)
        chain = list(chain_of(own))
        referenced = [n for link in chain for r in self.references(link) for n in chain_of(r)]
        nodes = dict.fromkeys(chain + referenced)  # each once, in order
        render = target.id_data.users_scene[:1]
        remapped = tuple((s.render.frame_map_old, s.render.frame_map_new) for s in render)
        described = tuple(self.node_signature(n, n == own) for n in nodes)
        number = hash((remapped, described, tuple(map(self.driver_inputs, nodes))))
        return number

    def wanted_frames(self, scene, target):
        """The preview or scene range, extended over the keys of the target's own action."""
        first, last = scene_range(scene)
        action = self.curves(node_of(target))[0]
        ranges = [c.range() for c in action if len(c.keyframe_points)]
        first = min([first, *(math.floor(r[0]) for r in ranges)])
        last = max([last, *(math.ceil(r[1]) for r in ranges)])
        return range(first, last + 1)
