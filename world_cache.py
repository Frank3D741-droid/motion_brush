# SPDX-License-Identifier: GPL-3.0-or-later
"""Per frame world position W, basis translation B and Jacobian J of targets, gathered ahead of brushing."""
import time
import traceback
from contextlib import contextmanager
from types import SimpleNamespace

import bpy
import numpy as np
from bpy.app.handlers import persistent

from . import pose_keeper
from .properties import user_settings
from .signature import (
    Scan,
    constraint_references,
    driver_targets,
    drivers_of,
    scene_range,
)
from .targets import (
    brush_is_active,
    jacobian_by_nudges,
    jacobian_from_matrices,
    selected_targets,
    update_builtin_paths,
    world_matrix,
)

_TICK, _QUIET, _BUDGET_MS = 0.1, 0.3, 30.0  # restoring the frame afterwards comes on top of the budget
_MODIFIERS_OFF_FROM = 4  # switching modifiers back on costs an evaluation: not worth it for a few frames
_SIMULATIONS = {'CLOTH', 'SOFT_BODY', 'FLUID', 'DYNAMIC_PAINT', 'PARTICLE_SYSTEM', 'COLLISION'}  # keep their caches
# Blender's own modal operators in these editors change keys or the frame while they run (transform, sliders, scrubbing)
_BLOCKING = ("TRANSFORM_OT_", "GRAPH_OT_", "ACTION_OT_", "ANIM_OT_", "NLA_OT_", "POSE_OT_", "POSELIB_OT_")
_OWN_STROKE = "MOTION_BRUSH_OT_stroke"


# ---- the cache

class _Entry:
    """One target's samples {frame: (W, B, J)}."""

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
        """(frames, W n×3, B n×3, J n×3×3)."""
        if self._arrays is None:
            frames = sorted(self._samples)
            columns = zip(*(self._samples[f] for f in frames)) if frames else ((), (), ())
            shapes = ((-1, 3), (-1, 3), (-1, 3, 3))
            values = (np.array(c, float).reshape(s) for c, s in zip(columns, shapes))
            self._arrays = (np.array(frames, int), *values)
        return self._arrays

    def store(self, frame, sample):
        self._samples[frame] = sample
        self._current.add(frame)
        self._arrays = None

    def expire(self):
        self._current.clear()

    def keep_only(self, frames):
        extra = self._samples.keys() - frames
        if not extra:
            return
        self._samples = {f: s for f, s in self._samples.items() if f not in extra}
        self._current -= extra
        self._arrays = None


_entries = {}
_paths_to_refresh = set()
_state = SimpleNamespace(busy=False, pending=False, unfinished=False, revision=0, changed_at=0.0, watch=None)


def _key(target):
    key = (target.id_data.name_full, target.name if isinstance(target, bpy.types.PoseBone) else "")
    return key


def lookup(target):
    entry = _entries.get(_key(target))
    return entry if entry and entry._samples else None


def _changed():
    _state.pending, _state.changed_at = True, time.monotonic()
    _state.revision += 1


def mark_out_of_date(targets):
    for target in targets:
        entry = _entries.get(_key(target))
        if entry:
            entry.expire()
    _changed()


def stroke_finished(targets):
    _paths_to_refresh.update(_key(t) for t in targets if t.motion_path is not None)
    _changed()


def _inspect(scene, targets, trust_notifications):
    """Entries of the targets, expired where their dependencies changed. With trust_notifications (and our handlers
    installed) this is only looked at again after a notified change: it costs tens of ms on a rig with thousands of
    F-Curves. Not every edit is notified (one flushed by a frame change sends no depsgraph update)."""
    trusted = trust_notifications and _on_update in bpy.app.handlers.depsgraph_update_post
    stamp = (_state.revision, scene_range(scene))
    scan = Scan()

    def inspect(target):
        entry = _entries.setdefault(_key(target), _Entry())
        if trusted and entry.checked == stamp:
            return entry
        signature = scan.signature(target)
        if signature != entry.signature:
            entry.expire()
            entry.signature = signature
        entry.wanted, entry.checked = scan.wanted_frames(scene, target), stamp
        entry.keep_only(set(entry.wanted))
        return entry

    return [(t, inspect(t)) for t in targets]


# ---- gathering

def _pointer_values(modifier):
    for prop in modifier.bl_rna.properties:
        if prop.type == 'POINTER':
            yield getattr(modifier, prop.identifier)


def _read_by(obj):
    """What obj's transform or geometry may read: parent, constraint targets, driver inputs, modifier pointers."""
    yield obj.parent
    bones = obj.pose.bones if obj.pose else ()
    for constraint in [*obj.constraints, *(c for bone in bones for c in bone.constraints)]:
        yield from (node[0] for node in constraint_references(constraint))
    data = obj.data
    for idb in (obj, data, getattr(data, "shape_keys", None)):
        for driver in drivers_of(idb):
            yield from (target.id for _, target in driver_targets(driver))
    for modifier in obj.modifiers:
        yield from _pointer_values(modifier)


def _influences(obj):
    """Objects that obj's transform or geometry may read."""
    objects = {o for o in _read_by(obj) if isinstance(o, bpy.types.Object)}
    return objects


def _needed_for(targeted):
    """The targeted objects and everything they read, directly or not."""
    needed, todo = set(), set(targeted)
    while todo:
        obj = todo.pop()
        needed.add(obj)
        todo |= _influences(obj) - needed
    return needed


def _has_nodes(obj):
    return any(m.type == 'NODES' for m in obj.modifiers)


def _unneeded_modifiers(scene, targets):
    """The modifiers that can stay off while the frames are stepped."""
    targeted = {t.id_data for t in targets}
    others = (o for o in scene.objects if o not in targeted)
    if not any(m.show_viewport for o in others for m in o.modifiers):
        return []
    needed = _needed_for(targeted)
    # Geometry Nodes can read objects through sockets and node trees that are not followed here
    if any(map(_has_nodes, needed)):
        return []
    unread = (m for o in scene.objects if o not in needed for m in o.modifiers)
    unneeded = [m for m in unread if m.show_viewport and m.type not in _SIMULATIONS]
    return unneeded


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
    if jacobian is None:
        jacobian = _nudged(target, view_layer, world)
    return world, basis, jacobian


def _missing(scene, targets, trust_notifications):
    """{frame: [(target, entry)]} still to gather."""
    jobs = {}
    for target, entry in _inspect(scene, targets, trust_notifications):
        for frame in entry.wanted:
            if not entry.is_current(frame):
                jobs.setdefault(frame, []).append((target, entry))
    return jobs


def _targets_in(jobs):
    """Every target with a job, once."""
    found = {_key(t): t for job in jobs.values() for t, _ in job}
    return list(found.values())


def fill(context, targets, budget_ms=None):
    """Gather missing and out of date frames; returns (frames evaluated, milliseconds). Without a budget the
    dependencies are always compared anew."""
    start = time.perf_counter()

    def elapsed():
        return (time.perf_counter() - start) * 1000.0

    scene, view_layer = context.scene, context.view_layer
    jobs = _missing(scene, targets, trust_notifications=budget_ms is not None)

    def nearest_first(f):
        return abs(f - scene.frame_current), f

    frames = sorted(jobs, key=nearest_first)
    done = 0
    if frames:
        off = []
        if len(frames) >= _MODIFIERS_OFF_FROM:
            off = _unneeded_modifiers(scene, _targets_in(jobs))
        with _unseen(context, off):
            for frame in frames:
                if done and budget_ms is not None and elapsed() >= budget_ms:
                    break
                scene.frame_set(frame)
                for target, entry in jobs[frame]:
                    entry.store(frame, _sample(target, view_layer))
                done += 1
    _state.unfinished = done < len(frames)
    return done, elapsed()


# ---- background

def _blocks(op):
    """A running modal operator the gathering waits for: this add-on's stroke, or one of Blender's own in the editors
    of _BLOCKING (defined in C: its Python object is a plain bpy.types.Operator; measured on 5.3 with a live G move).
    Other add-ons' modal tools never count, whatever they are called (each is an instance of its own subclass)."""
    if op.bl_idname == _OWN_STROKE:
        return True
    is_blender_edit = type(op) is bpy.types.Operator and op.bl_idname.startswith(_BLOCKING)
    return is_blender_edit


def _user_is_busy(windows):
    if any(w.screen.is_animation_playing for w in windows):
        return True
    modal_operators = (op for w in windows for op in getattr(w, "modal_operators", ()))
    return any(map(_blocks, modal_operators))


def _redraw(windows):
    for window in windows:
        for area in window.screen.areas:
            if area.type == 'VIEW_3D':
                area.tag_redraw()


def _refresh_paths(context):
    targets = [t for t in selected_targets(context) if _key(t) in _paths_to_refresh]
    if targets:
        _paths_to_refresh.difference_update(map(_key, targets))
        with _unseen(context):
            update_builtin_paths(context, targets)


def _watch(scene, active, targets):
    """Note a change of what is shown (selection, scene, range): it needs gathering, and the others are dropped."""
    keys = tuple(map(_key, targets))
    watch = (active, keys, scene.name, scene.use_preview_range, scene.frame_start, scene.frame_end,
             scene.frame_preview_start, scene.frame_preview_end)
    if watch == _state.watch:
        return
    _state.watch, _state.pending = watch, True
    if active:
        for key in _entries.keys() - set(keys):
            del _entries[key]


def _has_work(active, editing):
    waiting = _state.pending and active or _paths_to_refresh and editing
    return waiting


def _gather_some(context, windows, targets):
    """One budget's worth of the pending frames."""
    _state.pending = False  # after an error: wait for the next change instead of failing ten times a second
    frames, _ = fill(context, targets, _BUDGET_MS)
    _state.pending = _state.unfinished
    if frames:
        _redraw(windows)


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
        _watch(scene, active, targets)
        if not _has_work(active, editing):
            return
        if time.monotonic() - _state.changed_at < _QUIET or _user_is_busy(windows):
            return
        if editing:
            _refresh_paths(context)
        if active and _state.pending:
            _gather_some(context, windows, targets)


def _tick():
    try:
        _step()
    except Exception:  # noqa: BLE001 -- an error must not stop the timer; printed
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
    _state.watch = None
    _changed()


def _handlers():
    app_handlers = bpy.app.handlers
    changes = (app_handlers.depsgraph_update_post, app_handlers.frame_change_post,
               app_handlers.undo_post, app_handlers.redo_post)
    handlers = (*((handlers, _on_update) for handlers in changes), (app_handlers.load_post, _on_load))
    return handlers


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
