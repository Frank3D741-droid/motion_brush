"""The stroke operator: the course of one stroke (press, drag, release); what the brush does is in brushes/."""
from typing import ClassVar

import bpy
import numpy as np
from mathutils import Vector

from . import pose_keeper, world_cache
from .brushes.complex import Complex
from .brushes.curve_project import CurveProject
from .brushes.extend import Extend
from .brushes.grab import Grab
from .brushes.line_project import LineProject
from .brushes.mask import Mask, MaskBox, MaskExtreme
from .brushes.overshoot import Overshoot
from .brushes.pinch import Pinch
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
from .brushes.twist import Twist
from .constants import (
    AUTO_SMOOTH,
    BRUSH_INDEX,
    LOCK_NOTICE_BRUSHES,
    MASK_BRUSHES,
    NEW_KEY_BRUSHES,
    SELECT_BRUSHES,
    SLIDES,
    SPACE_BRUSHES,
    TIME_BRUSHES,
)
from .draw import hide, mask_display, show
from .hotkeys import goes_to_blender, pressed_item
from .key_path import build_key_paths, is_shown, key_restore, key_snapshot
from .keymap import tool_keymap_name
from .properties import file_settings, session_settings, stroke_kind, user_settings
from .stroke_settings import stabilized
from .targets import linear_location

# brushes whose Invert is their own opposite (Mask deselects, Slide Pinch magnifies): the stroke reads `invert`
OWN_INVERT = {'MASK', 'SLIDE_PINCH', 'PINCH'}

# brush -> what Invert (Shift) runs instead; the others: Relax for slides, else Smooth
OPPOSITES = {
    'SMOOTH': 'RANDOMIZE',
    'RANDOMIZE': 'SMOOTH',
    'COMPLEX': 'SIMPLIFY',
    'SIMPLIFY': 'COMPLEX',
    'RELAX': 'SLIDE_PINCH',
}

# effective brush id (properties.stroke_kind) -> class
BRUSH_CLASSES = {
    'GRAB': Grab,
    'SMOOTH': Smooth,
    'RANDOMIZE': Randomize,
    'SIMPLIFY': Simplify,
    'COMPLEX': Complex,
    'LINE_PROJECT': LineProject,
    'CURVE_PROJECT': CurveProject,
    'TRIM': Trim,
    'OVERSHOOT': Overshoot,
    'TWIST': Twist,
    'SLIDE_NUDGE': SlideNudge,
    'SLIDE_GRAB': SlideGrab,
    'SLIDE_PINCH': SlidePinch,
    'RELAX': Relax,
    'EXTEND': Extend,
    'PINCH': Pinch,
    'MASK': Mask,
    'MASK_BOX': MaskBox,
    'MASK_EXTREME': MaskExtreme,
}

# what a stroke puts in the overlay and takes out again at its end
STROKE_OVERLAY = ("lines", "keys", "current", "gesture", "stroke", "follow", "cursor", "mask", "pivot", "extreme",
                  "overshoot", "kind", "strength")


def refusal(brush, swapped, settings):
    """Why a stroke of this brush cannot start with these settings (the Scene's), or None."""
    if swapped or brush not in NEW_KEY_BRUSHES:
        return None
    if settings.mirror_mode == 'HALF_OFFSET':
        return "Extend / Overshoot change the timing: turn Mirror off"
    if settings.cycle_on:
        return "Extend / Overshoot start from a path end; a Cycle has none: turn Cycle off"
    return None


def locked_names(key_path):
    for i, is_locked in enumerate(key_path.locked()):
        if is_locked:
            yield f"{key_path.target.name} {'XYZ'[i]} Location"


def locked_channels(key_paths):
    """'TORSO-ROOT Z Location, ...' for the locked location channels of the stroke's tracks ('' for none)."""
    names = ", ".join(name for key_path in key_paths for name in locked_names(key_path))
    return names


def inverse_brush(brush):
    """The brush a stroke runs with Invert (Shift), like sculpt's Shift; the brushes in OWN_INVERT stay themselves."""
    if brush in OWN_INVERT:
        return brush
    smoothing = 'RELAX' if brush in SLIDES else 'SMOOTH'
    return OPPOSITES.get(brush, smoothing)


def with_pressure(value, use_pressure, event):
    """value × pen pressure when its pressure toggle is on (a mouse reports pressure 0: counted as 1)."""
    pressed = use_pressure and event.pressure > 0
    return value * (event.pressure if pressed else 1.0)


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


# ---- what the overlay shows of a running stroke

def preview_path(region, key_path):
    """The path in Path Range on screen (path cache + F-Curves, every frame; without a cache the keys' range from
    the nearest key's Jacobian)."""
    frames, points = key_path.path_array()
    if not len(frames):
        frames = np.array(sample_times(key_path))
        points = [key_path.world_at(x) for x in frames.tolist()]
    xy, ok = screen_array(region, points)
    path = [s for f, s, visible in zip(frames.tolist(), xy, ok) if visible and is_shown(key_path.shown, f)]
    return path


def shown_keys(region, key_path):
    """[(frame, screen point)] of the keys in Path Range that are on screen."""
    frames = (f for f in key_path.sampled_frames() if is_shown(key_path.shown, f))
    on_screen = ((f, screen(region, key_path.world(f))) for f in frames)
    return [(f, s) for f, s in on_screen if s]


def current_points(region, key_paths, frame):
    points = (screen(region, key_path.world_at(frame)) for key_path in key_paths)
    return [s for s in points if s]


def path_preview(context, region, key_paths):
    """Lines, keys and the current frame's points of the stroke's paths."""
    lines = [preview_path(region, key_path) for key_path in key_paths]
    keys = [s for key_path in key_paths for _, s in shown_keys(region, key_path)]
    current = current_points(region, key_paths, context.scene.frame_current)
    return {"lines": lines, "keys": keys, "current": current}


def mask_keys(region, key_path, tool, painting):
    """One track's entries for draw.mask_display. While painting the mask: live from the selection, as it will be
    after release."""
    selected = key_path.selected_frames() if painting else ()  # one pass per key path and move
    invert = file_settings().mask_invert

    def editable(f):
        if not painting:
            return f not in key_path.protected
        after = tool.selected_after_release(key_path, f, round(f, 3) in selected) != invert
        return after

    entries = [(f, editable(f), s, None) for f, s in shown_keys(region, key_path)]
    return entries


class MOTION_BRUSH_OT_stroke(bpy.types.Operator):
    """Sculpt the selected objects'/bones' location keys on their motion paths"""
    bl_idname = "motion_brush.stroke"
    bl_label = "Motion Brush Stroke"
    bl_options: ClassVar = {'REGISTER', 'UNDO'}

    invert: bpy.props.BoolProperty(
        name="Invert",
        description=(
            "The opposite of the brush for this stroke: Mask deselects, Slide Pinch magnifies, "
            "Smooth <-> Randomize, the others smooth (Relax with a slide brush)"
        ),
        options={'SKIP_SAVE'},
    )

    @classmethod
    def poll(cls, context):
        if not (context.region and context.region.type == 'WINDOW' and context.region_data):
            return False
        return stroke_kind() not in SPACE_BRUSHES | SELECT_BRUSHES

    # ---- what the brushes ask

    def mouse(self, event):
        return Vector((event.mouse_region_x, event.mouse_region_y))

    def pointer(self, context, event):
        """Brush position: the mouse, or the lagging point of Stabilize Stroke."""
        point = stabilized(self.pos, self.mouse(event), user_settings())
        return point

    def auto_smooth(self, context, event, center=None):
        """Sculpt-like Auto-Smooth after each dab / spacing mark: Smooth, or Relax for slide brushes."""
        user = user_settings()
        amount = with_pressure(user.auto_smooth, user.use_pressure_auto_smooth, event)
        if amount <= 0.0 or self.brush not in AUTO_SMOOTH or self.swapped:
            return
        r, _ = self.radius_strength(context, event)
        for key_path in self.key_paths:
            self.tool.smooth_key_path(key_path, self.pos if center is None else center, r, amount)

    def strength_setting(self):
        """(strength, pen pressure on) of the brush the stroke runs: when inverted into another brush, its own."""
        user = user_settings()
        if not self.swapped:
            return user.strength, user.use_pressure_strength
        i = BRUSH_INDEX[self.brush]
        return user.strengths[i], user.use_pressure_strengths[i]

    def radius_strength(self, context, event):
        user = user_settings()
        radius = with_pressure(user.size, user.use_pressure_size, event)
        return radius, with_pressure(*self.strength_setting(), event)

    def flush(self):
        for key_path in self.key_paths:
            key_path.flush()

    def refresh(self, context, force=False):
        """Like sculpt's flush_update_step / flush_update_done. During the stroke nothing is evaluated: the overlay
        draws the path from the path cache and the F-Curves (update_ui). force (on release): the current frame is
        evaluated once (the pose catches up); the built-in motion paths are refreshed later by world_cache."""
        self.flush()
        if force:
            finish_stroke(context, self.key_paths)

    # ---- the overlay

    def update_ui(self, context, event):
        painting = self.brush in MASK_BRUSHES  # mask brushes show the mask itself: a preview would cover its colors
        preview = {"lines": [], "keys": [], "current": []}
        if not painting:
            preview = path_preview(context, self.region, self.key_paths)
        mask = None
        if file_settings().use_mask or painting:
            mask = mask_display([mask_keys(self.region, t, self.tool, painting) for t in self.key_paths])
        cursor = (event.mouse_x, event.mouse_y) if user_settings().use_stabilize else None
        mouse = (self.region.x + self.pos.x, self.region.y + self.pos.y)
        show(mask=mask)
        show(gesture=[], stroke=[], follow=[], overshoot=[], pivot=None, extreme=None, mouse=mouse, cursor=cursor,
             **preview)
        show(**self.tool.overlay(context), kind=self.brush, strength=self.strength_setting()[0])
        context.area.tag_redraw()

    # ---- press

    def start_refusal(self, context, selected):
        """Why the stroke cannot start, before its paths are built."""
        self.swapped = self.invert and inverse_brush(selected) != selected  # the stroke runs another brush
        return refusal(selected, self.swapped, file_settings())

    def locked_refusal(self):
        """Refuse or say what a locked location channel means for this brush."""
        locked = locked_channels(self.key_paths)
        if locked and self.brush in TIME_BRUSHES:
            return f"{locked} locked: this brush moves key times on every channel, unlock it first"
        if locked and self.brush in LOCK_NOTICE_BRUSHES:
            self.report({'WARNING'}, f"{locked} locked: kept as it is")
        return None

    def press(self, context, event, selected):
        """Build the paths and start the brush; returns a warning text when the stroke cannot go on."""
        # the mask protects keys from every brush but the Mask brush itself
        self.key_paths = build_key_paths(context, masked=selected != 'MASK')
        if not self.key_paths:
            return "Select objects/bones with location keys"
        self.region = context.region
        self.brush = inverse_brush(selected) if self.swapped else stroke_kind()
        why = self.locked_refusal()
        if why:
            return why
        self.key_snapshots = [(t, key_snapshot(t)) for t in self.key_paths]  # restored on Esc / right-click
        self.start = self.pos = self.mouse(event)
        # what the stroke acts on is picked with this (the first) step's pen pressure
        self.tool = BRUSH_CLASSES[self.brush](self)
        return self.tool.press(context, event)

    def invoke(self, context, event):
        selected = session_settings().brush
        why = self.start_refusal(context, selected)
        if not why:
            # the hand pose (un-keyed edits) as the stroke starts: editing an action re-applies its keys over them
            # (Blender does that for the Graph Editor too); put back on release, except the brushed locations
            self.press_frame = context.scene.frame_current
            self.hand_pose = pose_keeper.remember(context.scene)
            why = self.press(context, event, selected)
        if why:
            self.report({'WARNING'}, why)
            return {'CANCELLED'}
        self.update_ui(context, event)
        context.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    # ---- drag and release

    def move(self, context, event):
        self.pos = self.pointer(context, event)
        self.tool.move(context, event)
        self.flush()
        self.update_ui(context, event)

    def end(self, context, cancel):
        if cancel:  # undo everything the drag already wrote (keys, new F-Curves, mask selection)
            for key_path, snapshot in self.key_snapshots:
                key_restore(key_path, snapshot)
        else:
            self.tool.release(context)
        hide(*STROKE_OVERLAY)
        self.flush()
        self.refresh(context, force=True)  # no frame_set: it re-applied every object's keys over hand poses
        if context.scene.frame_current == self.press_frame:  # played on: that frame's hand pose is gone
            pose_keeper.put_back(self.hand_pose, location_from_keys=[t.target for t in self.key_paths])
        for area in context.screen.areas:  # a mask change also shows in the Dope Sheet / Graph Editor
            area.tag_redraw()

    def modal(self, context, event):
        if goes_to_blender(event):
            return {'PASS_THROUGH'}
        keymap = tool_keymap_name(context.mode)
        if pressed_item(event, keymap, "wm.context_toggle"):  # Stabilize Stroke
            user_settings().use_stabilize = not user_settings().use_stabilize
            self.update_ui(context, event)
        elif pressed_item(event, keymap, "motion_brush.cycle_option") and self.tool.cycle_option(context):
            self.update_ui(context, event)
        elif event.type == 'MOUSEMOVE':  # INBETWEEN_MOUSEMOVE (dense tablet samples) skipped: latest position only
            self.move(context, event)
        elif event.type in {'ESC', 'RIGHTMOUSE'}:
            self.end(context, cancel=True)
            return {'CANCELLED'}  # no undo step
        elif event.type in {'LEFTMOUSE', 'PEN'} and event.value == 'RELEASE':
            self.end(context, cancel=False)
            return {'FINISHED'}
        return {'RUNNING_MODAL'}
