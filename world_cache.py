# SPDX-License-Identifier: GPL-3.0-or-later
"""Per frame world position W, basis translation B and Jacobian J of targets, gathered ahead of brushing."""
import math
import re
import time
import traceback
from contextlib import contextmanager
from functools import cache
from types import SimpleNamespace

import bpy
import numpy as np
from bpy.app.handlers import persistent

from . import pose_keeper
from .properties import user_settings
from .targets import (brush_is_active, channelbag, jacobian_by_nudges, jacobian_from_matrices, selected_targets,
                      update_builtin_paths, world_matrix)

_TICK, _QUIET, _BUDGET_MS = 0.1, 0.3, 30.0  # restoring the frame afterwards comes on top of the budget
_MODIFIERS_OFF_FROM = 4  # switching modifiers back on costs an evaluation: not worth it for a few frames
_SIMULATIONS = {'CLOTH', 'SOFT_BODY', 'FLUID', 'DYNAMIC_PAINT', 'PARTICLE_SYSTEM', 'COLLISION'}  # keep their caches
# Blender's own modal operators in these editors change keys or the frame while they run (transform, sliders, scrubbing)
_BLOCKING = ("TRANSFORM_OT_", "GRAPH_OT_", "ACTION_OT_", "ANIM_OT_", "NLA_OT_", "POSE_OT_", "POSELIB_OT_")
_OWN_STROKE = "MOTION_BRUSH_OT_stroke"
_BONE_PATH = re.compile(r'pose\.bones\["((?:[^"\\]|\\.)*)"\]')
_TRANSFORMS = ("location", "rotation_euler", "rotation_quaternion", "rotation_axis_angle", "scale")
_VOLATILE = {"rna_type", "active", "show_expanded", "is_valid", "error_location", "error_rotation",
             "is_override_data", "execution_time", "action_suitable_slots"}


class _Entry:
    def __init__(self):
        self.signature, self.wanted, self.checked = None, range(0), None
        self._samples, self._current, self._arrays = {}, set(), None

    def has(self, frame):
        return frame in self._samples

    def is_current(self, frame):
        return frame in self._current

    def data(self, frame):
        return self._samples[frame]

    def position(self, frame, location):
        w, b, j = self._samples[frame]
        return w + j @ (location - b)

    def arrays(self):
        if self._arrays is None:
            frames = sorted(self._samples)
            columns = zip(*(self._samples[f] for f in frames)) if frames else ((), (), ())
            shapes = ((-1, 3), (-1, 3), (-1, 3, 3))
            self._arrays = (np.array(frames, int),
                            *(np.array(c, float).reshape(s) for c, s in zip(columns, shapes)))
        return self._arrays

    def store(self, frame, sample):
        self._samples[frame] = sample
        self._current.add(frame)
        self._arrays = None

    def expire(self):
        self._current.clear()

    def keep_only(self, frames):
        if extra := self._samples.keys() - frames:
            self._samples = {f: s for f, s in self._samples.items() if f not in extra}
            self._current -= extra
            self._arrays = None


_entries = {}
_paths_to_refresh = set()
_state = SimpleNamespace(busy=False, pending=False, unfinished=False, revision=0, changed_at=0.0, watch=None,
                         last=(0, 0.0))


def _key(target):
    return (target.id_data.name_full, target.name if isinstance(target, bpy.types.PoseBone) else "")


def lookup(target):
    entry = _entries.get(_key(target))
    return entry if entry and entry._samples else None


def _changed():
    _state.pending, _state.changed_at = True, time.monotonic()
    _state.revision += 1


def mark_out_of_date(targets):
    for target in targets:
        if entry := _entries.get(_key(target)):
            entry.expire()
    _changed()


def stroke_finished(targets):
    _paths_to_refresh.update(_key(t) for t in targets if t.motion_path is not None)
    _changed()


def last_fill():
    return _state.last


def forget_last_fill():
    _state.last = (0, 0.0)


# ---- what a target depends on. A node is (object, bone name or None).

def _node(target):
    return (target.id_data, target.name) if isinstance(target, bpy.types.PoseBone) else (target, None)


def _reference(obj, bone):
    return (obj, bone if bone and obj.pose and bone in obj.pose.bones else None)


def _written(bone):
    """The bone name as written in data paths; "" stands for the object itself."""
    return "" if bone is None else bpy.utils.escape_identifier(bone)


def _prefix(bone):
    return "" if bone is None else f'pose.bones["{_written(bone)}"].'


def _owner(path):
    match = _BONE_PATH.match(path)
    return match[1] if match else ""


def _parent(node):
    obj, bone = node
    if bone is not None:
        parent = obj.pose.bones[bone].parent
        return (obj, parent.name if parent else None)
    if obj.parent is None:
        return None
    return _reference(obj.parent, obj.parent_bone if obj.parent_type == 'BONE' else None)


def _chain(node):
    while node:
        yield node
        node = _parent(node)


def _constraints(node):
    obj, bone = node
    return obj.constraints if bone is None else obj.pose.bones[bone].constraints


def _constraint_references(constraint):
    pairs = [(t.target, t.subtarget) for t in constraint.targets] if constraint.type == 'ARMATURE' else \
        [(getattr(constraint, "target", None), getattr(constraint, "subtarget", "")),
         (getattr(constraint, "pole_target", None), getattr(constraint, "pole_subtarget", ""))]
    if 'CUSTOM' in (constraint.owner_space, constraint.target_space):
        pairs.append((constraint.space_object, constraint.space_subtarget))
    return [_reference(obj, bone) for obj, bone in pairs if obj]


def _curves_of(channelbags):
    return (curve for bag in channelbags if bag for curve in bag.fcurves)


def _drivers(idb):
    ad = getattr(idb, "animation_data", None)
    return ad.drivers if ad else ()


def _driver_targets(curve):
    return ((v, t) for v in curve.driver.variables for t in v.targets if t.id)


def _driver_reference(variable, target):
    if variable.type != 'SINGLE_PROP':
        return _reference(target.id, target.bone_target)
    match = _BONE_PATH.match(target.data_path)
    return _reference(target.id, match and bpy.utils.unescape_identifier(match[1]))


# ---- signatures: equal as long as the gathered data of a target stays valid

def _plain(value, path="", animated=frozenset()):
    """A hashable copy of an RNA value; animated properties inside collections are left out."""
    if isinstance(value, (str, int, float, type(None))):
        return value
    if isinstance(value, bpy.types.ID):
        return (value.name_full, getattr(value, "session_uid", 0))
    if isinstance(value, set):
        return frozenset(value)
    if isinstance(value, bpy.types.bpy_struct) and not hasattr(value, "__len__"):
        return getattr(value, "identifier", getattr(value, "name", ""))
    return tuple(_props(v, f"{path}[{i}]", animated) if hasattr(v, "bl_rna") else _plain(v)
                 for i, v in enumerate(value))


def _props(struct, path="", animated=frozenset()):
    names = (p.identifier for p in struct.bl_rna.properties if p.identifier not in _VOLATILE)
    return tuple((n, _plain(getattr(struct, n), f"{path}.{n}", animated))
                 for n in names if f"{path}.{n}" not in animated)


def _bulk(points, attr, size):
    values = np.empty(len(points) * size, np.float32)
    points.foreach_get(attr, values)
    return values.tobytes()


def _curve_signature(curve):
    keys = curve.keyframe_points
    return (curve.data_path, curve.array_index, curve.mute, curve.extrapolation,
            *(_bulk(keys, a, 2) for a in ("co", "handle_left", "handle_right")),
            *(_bulk(keys, a, 1) for a in ("back", "amplitude", "period")),
            _bulk(curve.sampled_points, "co", 2),
            tuple((k.interpolation, k.easing) for k in keys),
            tuple(_props(m) for m in curve.modifiers))


def _driver_signature(curve):
    driver = curve.driver
    return (_curve_signature(curve), driver.type, driver.expression,
            tuple((v.name, v.type, _plain(t.id), t.data_path, t.bone_target, t.transform_type, t.transform_space,
                   t.rotation_mode) for v, t in _driver_targets(curve)))


def _strips(idb):
    ad = idb.animation_data
    return [(track, strip) for track in ad.nla_tracks for strip in track.strips] if ad else []


def _scanner():
    """signature(target) and wanted_frames(scene, target), reading every F-Curve list only once however many targets
    share it."""

    @cache
    def index(obj):
        """bone name as written in data paths ("" = the object itself) -> (action curves, NLA curves, drivers)"""
        nla = [channelbag(SimpleNamespace(animation_data=s)) for _, s in _strips(obj) if s.action]
        sources = ([channelbag(obj)], nla)
        lists = [*map(_curves_of, sources), _drivers(obj)]
        found = {}
        for kind, curves in enumerate(lists):
            for c in curves:
                found.setdefault(_owner(c.data_path), ([], [], []))[kind].append(c)
        return found

    @cache
    def animated(obj, owner):
        return frozenset((c.data_path, c.array_index) for curves in index(obj).get(owner, ()) for c in curves)

    @cache
    def animated_paths(obj, owner):
        return frozenset(path for path, _ in animated(obj, owner))

    def curves(node):
        return index(node[0]).get(_written(node[1]), ((), (), ()))

    def static_values(node, names):
        """The channels that no animation overwrites: their present value is what gathering sees."""
        obj, bone = node
        holder, prefix = (obj if bone is None else obj.pose.bones[bone]), _prefix(bone)
        return tuple((n, i, v) for n in names for i, v in enumerate(getattr(holder, n))
                     if (prefix + n, i) not in animated(obj, _written(bone)))

    def object_state(obj):
        ad = obj.animation_data
        return (_plain(obj.parent), obj.parent_type, obj.parent_bone, tuple(obj.parent_vertices),
                _plain(obj.matrix_parent_inverse), obj.rotation_mode,
                static_values((obj, None), ("delta_location", "delta_rotation_euler", "delta_rotation_quaternion",
                                            "delta_scale")),
                obj.pose and obj.data.pose_position,
                ad and (ad.use_nla, ad.action_influence, ad.action_blend_type),
                tuple((t.mute, t.is_solo, s.mute, s.frame_start, s.frame_end, s.action_frame_start,
                       s.action_frame_end, s.scale, s.repeat, s.blend_type, s.extrapolation, s.use_reverse)
                      for t, s in _strips(obj)),
                curve_shape(obj.data) if obj.type == 'CURVE' else None)

    def curve_shape(data):
        return (data.path_duration, data.use_path_follow,
                tuple((_bulk(s.points, "co", 4), _bulk(s.bezier_points, "co", 3),
                       _bulk(s.bezier_points, "handle_left", 3), _bulk(s.bezier_points, "handle_right", 3))
                      for s in data.splines))

    def bone_state(obj, name):
        pose_bone = obj.pose.bones[name]
        bone = pose_bone.bone
        return (bone.parent and bone.parent.name, _plain(bone.matrix_local), bone.use_connect, bone.inherit_scale,
                bone.use_inherit_rotation, bone.use_local_location, bone.use_relative_parent, pose_bone.rotation_mode,
                pose_bone.ik_stretch, pose_bone.lock_ik_x, pose_bone.lock_ik_y, pose_bone.lock_ik_z)

    @cache
    def node_signature(node, is_own):
        obj, bone = node
        action, nla, drivers = curves(node)
        own_paths = {_prefix(bone) + n for n in _TRANSFORMS} if is_own else set()
        rotation = (obj if bone is None else obj.pose.bones[bone]).rotation_mode
        rotation = {"QUATERNION": "rotation_quaternion", "AXIS_ANGLE": "rotation_axis_angle"}.get(rotation,
                                                                                                "rotation_euler")
        return (_plain(obj), bone,
                object_state(obj) if bone is None else bone_state(obj, bone),
                tuple(_props(c, c.path_from_id(), animated_paths(obj, _written(bone))) for c in _constraints(node)),
                tuple(_curve_signature(c) for c in (*action, *nla) if c.data_path not in own_paths),
                tuple(map(_driver_signature, drivers)),
                () if is_own else static_values(node, ("location", rotation, "scale")))

    def references(node):
        yield from (r for c in _constraints(node) for r in _constraint_references(c))
        yield from (_driver_reference(v, t) for d in curves(node)[2] for v, t in _driver_targets(d)
                    if isinstance(t.id, bpy.types.Object))

    def driver_inputs(node):
        """Present values of un-animated properties that drivers read."""
        return tuple((t.data_path, _plain(t.id.path_resolve(t.data_path)))
                     for d in curves(node)[2] for v, t in _driver_targets(d)
                     if v.type == 'SINGLE_PROP' and isinstance(t.id, bpy.types.Object) and d.is_valid
                     and t.data_path not in animated_paths(t.id, _owner(t.data_path))
                     and not t.data_path.rpartition(".")[2].startswith(_TRANSFORMS))

    def signature(target):
        own = _node(target)
        chain = list(_chain(own))
        referenced = [n for link in chain for r in references(link) for n in _chain(r)]
        nodes = dict.fromkeys(chain + referenced)  # each once, in order
        render = target.id_data.users_scene[:1]
        return hash((tuple((s.render.frame_map_old, s.render.frame_map_new) for s in render),
                     tuple(node_signature(n, n == own) for n in nodes),
                     tuple(map(driver_inputs, nodes))))

    def wanted_frames(scene, target):
        """The preview or scene range, extended over the keys of the target's own action."""
        first, last = _scene_range(scene)
        ranges = [c.range() for c in curves(_node(target))[0] if len(c.keyframe_points)]
        return range(min([first, *(math.floor(r[0]) for r in ranges)]),
                     max([last, *(math.ceil(r[1]) for r in ranges)]) + 1)

    return signature, wanted_frames


def _scene_range(scene):
    return (scene.frame_preview_start, scene.frame_preview_end) if scene.use_preview_range \
        else (scene.frame_start, scene.frame_end)


def _inspect(scene, targets, trust_notifications):
    """Entries of the targets, expired where their dependencies changed. With trust_notifications (and our handlers
    installed) this is only looked at again after a notified change: it costs tens of ms on a rig with thousands of
    F-Curves. Not every edit is notified (one flushed by a frame change sends no depsgraph update)."""
    trusted = trust_notifications and _on_update in bpy.app.handlers.depsgraph_update_post
    stamp = (_state.revision, _scene_range(scene))
    signature, wanted_frames = _scanner()

    def inspect(target):
        entry = _entries.setdefault(_key(target), _Entry())
        if not trusted or entry.checked != stamp:
            if (new := signature(target)) != entry.signature:
                entry.expire()
                entry.signature = new
            entry.wanted, entry.checked = wanted_frames(scene, target), stamp
            entry.keep_only(set(entry.wanted))
        return entry

    return [(t, inspect(t)) for t in targets]


# ---- gathering

def _influences(obj):
    """Objects that obj's transform or geometry may read."""
    bones = obj.pose.bones if obj.pose else ()
    constraints = [*obj.constraints, *(c for b in bones for c in b.constraints)]
    data = obj.data
    drivers = (d for idb in (obj, data, getattr(data, "shape_keys", None)) for d in _drivers(idb))
    modifier_objects = (getattr(m, p.identifier) for m in obj.modifiers for p in m.bl_rna.properties
                        if p.type == 'POINTER')
    found = [obj.parent,
             *(r[0] for c in constraints for r in _constraint_references(c)),
             *(t.id for d in drivers for _, t in _driver_targets(d)),
             *modifier_objects]
    return {o for o in found if isinstance(o, bpy.types.Object)}


def _unneeded_modifiers(scene, targets):
    targeted = {t.id_data for t in targets}
    if not any(m.show_viewport for o in scene.objects if o not in targeted for m in o.modifiers):
        return []
    needed, todo = set(), set(targeted)
    while todo:
        obj = todo.pop()
        needed.add(obj)
        todo |= _influences(obj) - needed
    # Geometry Nodes can read objects through sockets and node trees that are not followed here
    if any(m.type == 'NODES' for o in needed for m in o.modifiers):
        return []
    return [m for o in scene.objects if o not in needed for m in o.modifiers
            if m.show_viewport and m.type not in _SIMULATIONS]


@contextmanager
def _unseen(context, modifiers_off=()):
    """Frames may be stepped inside; frame, hand-made transforms and modifiers are restored afterwards."""
    scene = context.scene
    frame, subframe = scene.frame_current, scene.frame_subframe
    remembered = pose_keeper.remember(scene)
    _state.busy = True
    try:
        for m in modifiers_off:
            m.show_viewport = False
        yield
    finally:
        try:
            for m in modifiers_off:
                m.show_viewport = True
            scene.frame_set(frame, subframe=subframe)
            pose_keeper.put_back(remembered)
            context.view_layer.update()  # flush now, while our own updates are still ignored
        finally:
            _state.busy = False


def _nudged(target, view_layer, world):
    location = target.location.copy()
    try:
        return jacobian_by_nudges(target, view_layer, world)
    finally:
        target.location = location  # +1 -1 is not exact in floats


def _sample(target, view_layer):
    world = world_matrix(target).translation.copy()
    basis = target.matrix_basis.translation.copy()
    jacobian = jacobian_from_matrices(target)
    return world, basis, jacobian if jacobian is not None else _nudged(target, view_layer, world)


def fill(context, targets, budget_ms=None):
    """Gather missing and out of date frames; returns (frames evaluated, milliseconds). Without a budget the
    dependencies are always compared anew."""
    start = time.perf_counter()
    elapsed = lambda: (time.perf_counter() - start) * 1000.0
    scene, view_layer = context.scene, context.view_layer
    jobs = {}
    for target, entry in _inspect(scene, targets, trust_notifications=budget_ms is not None):
        for frame in entry.wanted:
            if not entry.is_current(frame):
                jobs.setdefault(frame, []).append((target, entry))
    frames = sorted(jobs, key=lambda f: (abs(f - scene.frame_current), f))
    done = 0
    if frames:
        needing = list({_key(t): t for job in jobs.values() for t, _ in job}.values())
        off = _unneeded_modifiers(scene, needing) if len(frames) >= _MODIFIERS_OFF_FROM else []
        with _unseen(context, off):
            for frame in frames:
                if done and budget_ms is not None and elapsed() >= budget_ms:
                    break
                scene.frame_set(frame)
                for target, entry in jobs[frame]:
                    entry.store(frame, _sample(target, view_layer))
                done += 1
    _state.unfinished = done < len(frames)
    result = (done, elapsed())
    if done:
        _state.last = result
    return result


# ---- background

def _blocks(op):
    """A running modal operator the gathering waits for: this add-on's stroke, or one of Blender's own in the editors
    of _BLOCKING (defined in C: its Python object is a plain bpy.types.Operator; measured on 5.3 with a live G move).
    Other add-ons' modal tools never count, whatever they are called (each is an instance of its own subclass)."""
    return op.bl_idname == _OWN_STROKE or (type(op) is bpy.types.Operator and op.bl_idname.startswith(_BLOCKING))


def _user_is_busy(windows):
    modal_operators = (op for w in windows for op in getattr(w, "modal_operators", ()))
    return any(w.screen.is_animation_playing for w in windows) or any(map(_blocks, modal_operators))


def _redraw(windows):
    for area in (a for w in windows for a in w.screen.areas if a.type == 'VIEW_3D'):
        area.tag_redraw()


def _refresh_paths(context):
    targets = [t for t in selected_targets(context) if _key(t) in _paths_to_refresh]
    if targets:
        _paths_to_refresh.difference_update(map(_key, targets))
        with _unseen(context):
            update_builtin_paths(context, targets)


def _step():
    windows = bpy.context.window_manager.windows
    window = bpy.context.window or next(iter(windows), None)
    if window is None:
        return
    with bpy.context.temp_override(window=window):
        context, scene = bpy.context, bpy.context.scene
        editing = context.mode in {'OBJECT', 'POSE'}
        active = editing and (user_settings().show_path or brush_is_active(context))
        targets = list(selected_targets(context)) if active else []
        keys = tuple(map(_key, targets))
        watch = (active, keys, scene.name, scene.use_preview_range, scene.frame_start, scene.frame_end,
                 scene.frame_preview_start, scene.frame_preview_end)
        if watch != _state.watch:
            _state.watch, _state.pending = watch, True
            if active:
                for key in _entries.keys() - set(keys):
                    del _entries[key]
        if not (_state.pending and active or _paths_to_refresh and editing):
            return
        if time.monotonic() - _state.changed_at < _QUIET or _user_is_busy(windows):
            return
        if editing:
            _refresh_paths(context)
        if active and _state.pending:
            _state.pending = False  # after an error: wait for the next change instead of failing ten times a second
            frames, _ = fill(context, targets, _BUDGET_MS)
            _state.pending = _state.unfinished
            if frames:
                _redraw(windows)


def _tick():
    try:
        _step()
    except Exception:
        traceback.print_exc()
    return _TICK


@persistent
def _on_update(*_):
    if not _state.busy:
        _changed()


@persistent
def _on_load(*_):
    _entries.clear()
    _paths_to_refresh.clear()
    _state.watch, _state.last = None, (0, 0.0)
    _changed()


def _handlers():
    app_handlers = bpy.app.handlers
    changes = (app_handlers.depsgraph_update_post, app_handlers.frame_change_post,
               app_handlers.undo_post, app_handlers.redo_post)
    return (*((handlers, _on_update) for handlers in changes), (app_handlers.load_post, _on_load))


def register():
    for handlers, function in _handlers():
        if function not in handlers:
            handlers.append(function)
    if not bpy.app.timers.is_registered(_tick):
        bpy.app.timers.register(_tick, first_interval=_TICK, persistent=True)


def unregister():
    if bpy.app.timers.is_registered(_tick):
        bpy.app.timers.unregister(_tick)
    for handlers, function in _handlers():
        if function in handlers:
            handlers.remove(function)
    _on_load()
