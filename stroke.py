"""The stroke operator: the course of one stroke (press, drag, release); what the brush does is in brushes/."""
import time

from mathutils import Vector
import bpy
import numpy as np

from .hotkeys import goes_to_blender, pressed_item
from .keymap import tool_keymap_name
from .stroke_settings import stabilized
from .brushes.complex import Complex
from .brushes.curve_project import CurveProject
from .brushes.extend import Extend
from .brushes.grab import Grab
from .brushes.line_project import LineProject
from .brushes.mask import Mask, MaskBox, MaskExtreme
from .brushes.overshoot import Overshoot
from .brushes.pinch import Pinch
from .brushes.twist import Twist
from .brushes.randomize import Randomize
from .brushes.relax import Relax
from .brushes.shared.screen import screen, screen_array
from .brushes.shared.start_path import sample_times
from .brushes.simplify import Simplify
from .brushes.slide_grab import SlideGrab
from .brushes.slide_nudge import SlideNudge
from .brushes.slide_pinch import SlidePinch
from .brushes.smooth import Smooth
from .brushes.trim import Trim
from .constants import (AUTO_SMOOTH, BRUSH_INDEX, LOCK_NOTICE_BRUSHES, MASK_BRUSHES, NEW_KEY_BRUSHES, SLIDES,
                        SELECT_BRUSHES, SPACE_BRUSHES, TIME_BRUSHES)
from .debug_log import DebugLog, _log, _recording
from .draw import _ui, mask_display
from .key_path import build_key_paths, is_shown, key_restore, key_snapshot
from .properties import file_settings, session_settings, stroke_kind, user_settings
from . import pose_keeper, world_cache
from .targets import linear_location


# brushes whose Invert is their own opposite (Mask deselects, Slide Pinch magnifies): the stroke reads `invert`
OWN_INVERT = {'MASK', 'SLIDE_PINCH', 'PINCH'}


def refusal(brush, swapped, fs):
    """Why a stroke of this brush cannot start with these settings (fs: the Scene settings), or None."""
    if not swapped and brush in NEW_KEY_BRUSHES:
        if fs.mirror_mode == 'HALF_OFFSET':
            return "Extend / Overshoot change the timing: turn Mirror off"
        if fs.cycle_on:
            return "Extend / Overshoot start from a path end; a Cycle has none: turn Cycle off"
    return None


def locked_channels(key_paths):
    """'TORSO-ROOT Z Location, ...' for the locked location channels of the stroke's tracks ('' for none)."""
    return ", ".join(f"{t.target.name} {'XYZ'[i]} Location" for t in key_paths for i, lk in enumerate(t.locked()) if lk)


def inverse_brush(brush):
    """The brush a stroke runs with Invert (Shift): Smooth <-> Randomize, Complex <-> Simplify, Relax -> Slide Pinch;
    the brushes in OWN_INVERT stay themselves; the rest Smooth (Relax for slides), like sculpt's Shift."""
    if brush in OWN_INVERT:
        return brush
    opposite = {'SMOOTH': 'RANDOMIZE', 'RANDOMIZE': 'SMOOTH', 'COMPLEX': 'SIMPLIFY', 'SIMPLIFY': 'COMPLEX',
                'RELAX': 'SLIDE_PINCH'}
    return opposite.get(brush, 'RELAX' if brush in SLIDES else 'SMOOTH')


# effective brush id (properties.stroke_kind) -> class
BRUSH_CLASSES = {'GRAB': Grab, 'SMOOTH': Smooth, 'RANDOMIZE': Randomize, 'SIMPLIFY': Simplify, 'COMPLEX': Complex,
                 'LINE_PROJECT': LineProject, 'CURVE_PROJECT': CurveProject, 'TRIM': Trim, 'OVERSHOOT': Overshoot,
                 'TWIST': Twist,
                 'SLIDE_NUDGE': SlideNudge, 'SLIDE_GRAB': SlideGrab, 'SLIDE_PINCH': SlidePinch, 'RELAX': Relax,
                 'EXTEND': Extend, 'PINCH': Pinch, 'MASK': Mask, 'MASK_BOX': MaskBox, 'MASK_EXTREME': MaskExtreme}


# --- operators ---

def with_pressure(value, use_pressure, event):
    """value × pen pressure when its pressure toggle is on (a mouse reports pressure 0: counted as 1)."""
    return value * (event.pressure if use_pressure and event.pressure > 0 else 1.0)


def finish_stroke(context, key_paths):
    """After an edit: fc.update() once per F-Curve (sort, auto handles), the current frame evaluated once; the
    built-in motion paths are refreshed later by world_cache."""
    for t in key_paths:
        t.update_fcurves()
    for action in {t.owner.animation_data.action for t in key_paths if t.owner.animation_data}:
        action.update_tag()
    context.view_layer.update()
    world_cache.stroke_finished([t.target for t in key_paths])
    # bones / objects whose cached J is only the matrices' approximation (linear_location False): gather again after
    # the stroke so the shown path is exact
    world_cache.mark_out_of_date([t.target for t in key_paths if not linear_location(t.target)])


class MOTION_BRUSH_OT_stroke(bpy.types.Operator):
    """Sculpt the selected objects'/bones' location keys on their motion paths"""
    bl_idname = "motion_brush.stroke"
    bl_label = "Motion Brush Stroke"
    bl_options = {'REGISTER', 'UNDO'}

    invert: bpy.props.BoolProperty(
        name="Invert", description="The opposite of the brush for this stroke: Mask deselects, Slide Pinch magnifies, "
                                   "Smooth <-> Randomize, the others smooth (Relax with a slide brush)",
        options={'SKIP_SAVE'})

    @classmethod
    def poll(cls, context):
        return (context.region and context.region.type == 'WINDOW' and context.region_data
                and stroke_kind() not in SPACE_BRUSHES | SELECT_BRUSHES)

    def mouse(self, event):
        return Vector((event.mouse_region_x, event.mouse_region_y))

    def pointer(self, context, event):
        """Brush position: the mouse, or the lagging point of Stabilize Stroke."""
        return stabilized(self.pos, self.mouse(event), user_settings())

    def auto_smooth(self, context, event, center=None):
        """Sculpt-like Auto-Smooth after each dab / spacing mark: Smooth, or Relax for slide brushes."""
        a = with_pressure(user_settings().auto_smooth, user_settings().use_pressure_auto_smooth, event)
        if a <= 0.0 or self.brush not in AUTO_SMOOTH or self.swapped:
            return
        r, _ = self.radius_strength(context, event)
        for t in self.key_paths:
            self.tool.smooth_key_path(t, self.pos if center is None else center, r, a)

    def strength_setting(self):
        """(strength, pen pressure on) of the brush the stroke runs: when inverted into another brush, its own."""
        us = user_settings()
        if not self.swapped:
            return us.strength, us.use_pressure_strength
        i = BRUSH_INDEX[self.brush]
        return us.strengths[i], us.use_pressure_strengths[i]

    def radius_strength(self, context, event):
        return (with_pressure(user_settings().size, user_settings().use_pressure_size, event),
                with_pressure(*self.strength_setting(), event))

    def invoke(self, context, event):
        t_press, self.debug_log, self.paths_ms = time.perf_counter(), None, 0.0  # debug_log: DebugLog while recording
        world_cache.forget_last_fill()  # so the Debug Log gets what this press had to gather
        selected = session_settings().brush
        self.swapped = self.invert and inverse_brush(selected) != selected  # the stroke runs another brush
        why = refusal(selected, self.swapped, file_settings())
        if why:
            self.report({'WARNING'}, why)
            return {'CANCELLED'}
        # the hand pose (un-keyed edits) as the stroke starts: editing an action re-applies its keys over them
        # (Blender does that for the Graph Editor too); put back on release, except the brushed locations
        self.press_frame = context.scene.frame_current
        self.hand_pose = pose_keeper.remember(context.scene)
        # the mask protects keys from every brush but the Mask brush itself
        self.key_paths = build_key_paths(context, masked=selected != 'MASK')
        if not self.key_paths:
            self.report({'WARNING'}, "Select objects/bones with location keys")
            return {'CANCELLED'}
        self.region = context.region
        self.brush = inverse_brush(selected) if self.swapped else stroke_kind()
        locked = locked_channels(self.key_paths)
        if locked and self.brush in TIME_BRUSHES:
            self.report({'WARNING'}, f"{locked} locked: this brush moves key times on every channel, unlock it first")
            return {'CANCELLED'}
        if locked and self.brush in LOCK_NOTICE_BRUSHES:
            self.report({'WARNING'}, f"{locked} locked: kept as it is")
        self.key_snapshots = [(t, key_snapshot(t)) for t in self.key_paths]  # restored on Esc / right-click
        self.start = self.pos = self.mouse(event)
        # what the stroke acts on is picked with this (the first) step's pen pressure
        self.tool = BRUSH_CLASSES[self.brush](self)
        warning = self.tool.press(context, event)
        if warning:
            self.report({'WARNING'}, warning)
            return {'CANCELLED'}
        self.update_ui(context, event)
        if "lines" in _log:
            self.debug_log = DebugLog(self, context, (time.perf_counter() - t_press) * 1000)
            _recording[:] = [self.debug_log]
        context.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def flush(self):
        for t in self.key_paths:
            t.flush()

    def refresh(self, context, force=False):
        """Like sculpt's flush_update_step / flush_update_done. During the stroke nothing is evaluated: the overlay
        draws the path from the path cache and the F-Curves (update_ui). force (on release): the current frame is
        evaluated once (the pose catches up); the built-in motion paths are refreshed later by world_cache."""
        self.flush()
        if not force:
            return
        start = time.perf_counter()
        finish_stroke(context, self.key_paths)
        self.paths_ms = (time.perf_counter() - start) * 1000

    def update_ui(self, context, event):
        masking = self.brush in MASK_BRUSHES
        # live preview: the path in Path Range (path cache + F-Curves, every frame; without a cache the keys' range
        # from the nearest key's Jacobian), its keys and the current frame's point; mask brushes show the mask
        # itself, the preview would cover its colors
        def path(t):
            fr, pts = t.path_array()
            if not len(fr):  # no cache: the keys' range from the nearest key's Jacobian
                fr = np.array(sample_times(t))
                pts = [t.world_at(x) for x in fr.tolist()]
            xy, ok = screen_array(self.region, pts)
            return [s for f, s, k in zip(fr.tolist(), xy, ok) if k and is_shown(t.shown, f)]

        lines = [] if masking else list(map(path, self.key_paths))
        keys = [] if masking else [s for t in self.key_paths for f in t.sampled_frames()
                                   if is_shown(t.shown, f) and (s := screen(self.region, t.world(f)))]
        now = context.scene.frame_current
        current = [] if masking else [s for t in self.key_paths if (s := screen(self.region, t.world_at(now)))]
        sel = {t: t.selected_frames() for t in self.key_paths} if masking else {}  # one pass per key path and move

        def editable(t, f):
            """Mask state as it will be after release."""
            return self.tool.selected_after_release(t, f, round(f, 3) in sel[t]) != file_settings().mask_invert

        def keys_of(t):  # live from the selection while painting the mask
            return [(f, editable(t, f) if masking else f not in t.protected, s, None)
                    for f in t.sampled_frames() if is_shown(t.shown, f) and (s := screen(self.region, t.world(f)))]

        _ui["mask"] = mask_display([keys_of(t) for t in self.key_paths]) \
            if file_settings().use_mask or masking else None
        _ui.update(dict(gesture=[], stroke=[], follow=[], overshoot=[], pivot=None, extreme=None),
                   mouse=(self.region.x + self.pos.x, self.region.y + self.pos.y), lines=lines, keys=keys,
                   current=current,
                   cursor=(event.mouse_x, event.mouse_y) if user_settings().use_stabilize else None)
        _ui.update(self.tool.overlay(context), kind=self.brush, strength=self.strength_setting()[0])
        context.area.tag_redraw()

    def modal(self, context, event):
        if goes_to_blender(event):
            return {'PASS_THROUGH'}
        t_in = time.perf_counter()
        if pressed_item(event, tool_keymap_name(context.mode), "wm.context_toggle"):  # Stabilize Stroke
            user_settings().use_stabilize = not user_settings().use_stabilize
            self.update_ui(context, event)
        elif (pressed_item(event, tool_keymap_name(context.mode), "motion_brush.cycle_option")
                and self.tool.cycle_option(context)):
            self.update_ui(context, event)
        elif event.type == 'MOUSEMOVE':  # INBETWEEN_MOUSEMOVE (dense tablet samples) skipped: latest position only
            self.pos = self.pointer(context, event)
            self.tool.move(context, event)
            self.flush()
            t_work = time.perf_counter()
            self.update_ui(context, event)
            if self.debug_log:
                self.debug_log.event(event, True, (t_work - t_in) * 1000, (time.perf_counter() - t_work) * 1000)
        elif event.type in {'LEFTMOUSE', 'PEN'} and event.value == 'RELEASE' or event.type in {'ESC', 'RIGHTMOUSE'}:
            cancel = event.type in {'ESC', 'RIGHTMOUSE'}
            if cancel:  # undo everything the drag already wrote (keys, new F-Curves, mask selection)
                for t, snap in self.key_snapshots:
                    key_restore(t, snap)
            else:
                self.tool.release(context)
            for k in ("lines", "keys", "current", "gesture", "stroke", "follow", "cursor", "mask", "pivot", "extreme",
                      "overshoot", "kind", "strength"):
                _ui.pop(k, None)
            self.flush()
            self.refresh(context, force=True)  # no frame_set: it re-applied every object's keys over hand poses
            if context.scene.frame_current == self.press_frame:  # played on: that frame's hand pose is gone
                pose_keeper.put_back(self.hand_pose, location_from_keys=[t.target for t in self.key_paths])
            for area in context.screen.areas:  # a mask change also shows in the Dope Sheet / Graph Editor
                area.tag_redraw()
            if self.debug_log:
                self.debug_log.event(event, True)
                self.debug_log.write_entry(cancel, (time.perf_counter() - t_in) * 1000, self.paths_ms)
                _recording.clear()
            return {'CANCELLED'} if cancel else {'FINISHED'}  # cancelled: no undo step
        elif self.debug_log:  # skipped events (e.g. INBETWEEN_MOUSEMOVE tablet samples) are logged too
            self.debug_log.event(event, False)
        return {'RUNNING_MODAL'}
