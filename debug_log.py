"""Debug Log (add-on preference "Debug Log"): while recording, one JSON line per brush stroke (with timings), per
Blender operator and per change of state; Stop & Save writes them to a Text."""
import json
import time

import bpy

from .brushes.shared.screen import screen
from .properties import file_settings, session_settings, user_settings
from . import world_cache
from .targets import selected_targets


POLL = 0.1  # s between looks at the operator list and the state
_log = {}  # while recording: "lines" (the entries), "operators" and "state" (as last seen)
_recording = []  # the DebugLog of the stroke in progress, if any (draw_overlay adds its draw times)


def log_entry(**data):
    if "lines" in _log:
        _log["lines"].append(json.dumps(dict(time=time.strftime("%H:%M:%S"), **data), default=str) + "\n")


# --- Blender operators and state ---

def plain(value):
    """An operator property or setting as JSON data."""
    if isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, set):
        return sorted(value)
    try:
        return [plain(v) for v in value]
    except TypeError:
        return str(value)


def values(struct, only_set=False):
    return {p.identifier: plain(getattr(struct, p.identifier)) for p in struct.bl_rna.properties
            if p.identifier not in {"rna_type", "name"} and not p.is_hidden
            and (not only_set or struct.is_property_set(p.identifier))}


def operator_list():
    """[(identity, operator)] of Blender's operator list (the last 32 registered operators; undo empties it)."""
    return [((o.as_pointer(), o.bl_idname), o) for o in bpy.context.window_manager.operators]


def appended(before, now):
    """How many entries at the start of `now` were already at the end of `before`."""
    return next((n for n in range(min(len(before), len(now)), 0, -1) if before[-n:] == now[:n]), 0)


def state():
    """What changes without an operator: mode, frame, tool, selection and this add-on's settings."""
    window = bpy.context.window_manager.windows[0]
    with bpy.context.temp_override(window=window):
        context = bpy.context
        tool = context.workspace.tools.from_space_view3d_mode(context.mode, create=False)
        playing = window.screen.is_animation_playing
        settings = {f"{group}.{k}": v for group, struct in (("user", user_settings()), ("file", file_settings()),
                                                           ("session", session_settings()))
                    for k, v in values(struct).items()}
        return dict(mode=context.mode, playing=playing, frame=None if playing else context.scene.frame_current,
                    tool=tool.idname if tool else None, selected=[t.name for t in selected_targets(context)],
                    **settings)


def poll():
    """Log the operators and state changes since the last look (timer while recording)."""
    if "lines" not in _log:
        return None
    ops = operator_list()
    ids = [i for i, _ in ops]
    for _, o in ops[appended(_log["operators"], ids):]:
        log_entry(operator=o.bl_idname, properties=values(o.properties, only_set=True))
    now = state()
    changed = {k: v for k, v in now.items() if _log["state"].get(k) != v}
    if changed:
        log_entry(changed=changed)
    _log["operators"], _log["state"] = ids, now
    return POLL


@bpy.app.handlers.persistent
def note_undo(*_):
    log_entry(event="undo")


@bpy.app.handlers.persistent
def note_redo(*_):
    log_entry(event="redo")


HANDLERS = ((bpy.app.handlers.undo_post, note_undo), (bpy.app.handlers.redo_post, note_redo))


def start():
    _log.update(lines=[], operators=[i for i, _ in operator_list()], state=state())
    log_entry(event="start", blender=bpy.app.version_string, file=bpy.data.filepath, state=_log["state"])
    for handlers, f in HANDLERS:
        handlers.append(f)
    bpy.app.timers.register(poll, first_interval=POLL, persistent=True)


def stop():
    """Stop recording; returns the entries."""
    poll()
    for handlers, f in HANDLERS:
        if f in handlers:
            handlers.remove(f)
    if bpy.app.timers.is_registered(poll):
        bpy.app.timers.unregister(poll)
    lines = _log.pop("lines", [])
    _log.clear()
    return lines


# --- one stroke ---

class DebugLog:
    """Records one stroke: the brush settings; every input event the stroke operator receives (time
    since the press, type, region position, pressure, tablet, whether it was handled or skipped); for handled ones
    how long the brush work, the current-frame update and the overlay build took and how far the keys moved on
    screen; every overlay draw; the press and release costs (release includes the built-in paths_update)."""

    def __init__(self, op, context, press_ms):
        self.t0, self.key_paths, self.region, self.pose_ms = time.perf_counter(), op.key_paths, op.region, 0.0
        self.data = dict(time=time.strftime("%Y-%m-%d %H:%M:%S"), brush=op.brush,
                         targets=[t.target.name for t in op.key_paths],
                         keys=[len(t.sampled_frames()) for t in op.key_paths],
                         size=user_settings().size, strength=round(user_settings().strength, 3),
                         falloff=user_settings().falloff, auto_smooth=round(user_settings().auto_smooth, 3),
                         stabilize=user_settings().use_stabilize, use_mask=file_settings().use_mask,
                         press_ms=round(press_ms, 2), press_bake_frames=world_cache.last_fill()[0],
                         press_bake_ms=round(world_cache.last_fill()[1], 1), events=[], draws=[])
        self.last = self.key_screens()

    def now(self):
        return round(time.perf_counter() - self.t0, 4)

    def key_screens(self):
        return {(i, f): s for i, t in enumerate(self.key_paths) for f in t.sampled_frames()
                if (s := screen(self.region, t.world(f)))}

    def event(self, event, handled, work_ms=0.0, ui_ms=0.0):
        """work_ms includes the current-frame update (pose_ms, added up by refresh()); it is reported apart."""
        moved = 0.0
        if handled:
            cur = self.key_screens()
            moved = max(((cur[k] - self.last[k]).length for k in cur.keys() & self.last.keys()), default=0.0)
            self.last = cur
        self.data["events"].append(dict(
            t=self.now(), type=event.type, value=event.value, x=event.mouse_region_x, y=event.mouse_region_y,
            pressure=round(event.pressure, 3), tablet=event.is_tablet, handled=handled,
            work_ms=round(work_ms - self.pose_ms, 2), pose_ms=round(self.pose_ms, 2), ui_ms=round(ui_ms, 2),
            moved_px=round(moved, 1)))
        self.pose_ms = 0.0

    def draw(self, milliseconds):
        self.data["draws"].append(dict(t=self.now(), ms=round(milliseconds, 2)))

    def write_entry(self, cancelled, release_ms, paths_ms):
        self.data.update(cancelled=cancelled, release_ms=round(release_ms, 1), release_pose_ms=round(paths_ms, 1),
                         total_s=self.now())
        log_entry(stroke=self.data)


class MOTION_BRUSH_OT_debug_log(bpy.types.Operator):
    bl_description = ("Record strokes, Blender operators and state changes; press again to stop and save them "
                      "as a Text (open it in the Text Editor)")
    bl_idname = "motion_brush.debug_log"
    bl_label = "Debug Log"
    bl_options = {'INTERNAL', 'UNDO'}  # undo step: a later undo keeps the saved Text

    def execute(self, context):
        if "lines" not in _log:
            start()
            return {'FINISHED'}
        lines = stop()
        text = bpy.data.texts.new(time.strftime("motion_brush_debug_log_%Y-%m-%d_%H-%M-%S"))
        text.write("".join(lines))
        self.report({'INFO'}, f"Saved Text: {text.name} ({len(lines)} entries)")
        return {'FINISHED'}
