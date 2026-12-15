"""The other operators."""
import math
from typing import ClassVar

import bpy
from mathutils import Vector

from .constants import (
    BRUSHES,
    CURVE_SIDES,
    EXTEND_TIMING,
    LINE_SIDES,
    MASK_MODES,
    NUDGE_DIRECTIONS,
    ONLY_WITH_SPACE_SWITCH,
    PINCH_TARGETS,
    PLACEMENTS,
    SELECT_SHAPES,
    TWIST_SIDES,
)
from .draw import show
from .key_path import (
    KeyPath,
    Mirror,
    build_key_paths,
    is_shown,
    mirror_origin,
    shown_range,
)
from .measure import measure_keys
from .properties import (
    cycle_setting,
    file_settings,
    redraw_views,
    session_settings,
    user_settings,
)
from .stroke import finish_stroke
from .targets import selected_targets

EPSILON = 1e-4  # frames


def redraw_screen(context):
    for area in context.screen.areas:
        area.tag_redraw()


# ---- choosing a brush and its option

class MOTION_BRUSH_OT_set(bpy.types.Operator):
    """Set the Motion Brush type"""
    bl_idname = "motion_brush.set"
    bl_label = "Set Motion Brush"
    bl_options: ClassVar = {'INTERNAL'}

    brush: bpy.props.EnumProperty(name="Brush", items=BRUSHES)

    @classmethod
    def description(cls, _context, props):
        tooltips = {brush[0]: brush[2] for brush in BRUSHES}
        return tooltips[props.brush]

    def execute(self, _context):
        if self.brush in ONLY_WITH_SPACE_SWITCH and not user_settings().space_switch:
            return {'PASS_THROUGH'}
        session_settings().brush = self.brush
        return {'FINISHED'}


# the setting a brush's Sub-brush key cycles: brush -> (setting, its items)
BRUSH_OPTIONS = {
    'MASK': ("mask_mode", MASK_MODES),
    'EXTEND': ("extend_timing", EXTEND_TIMING),
    'OVERSHOOT': ("overshoot_timing", EXTEND_TIMING),
    'SLIDE_NUDGE': ("nudge_direction", NUDGE_DIRECTIONS),
    'TWIST': ("twist_side", TWIST_SIDES),
    'PINCH': ("pinch_target", PINCH_TARGETS),
    'CURVE_PROJECT': ("curve_side", CURVE_SIDES),
    'LINE_PROJECT': ("line_side", LINE_SIDES),
    'WORLD_TRANSFORM': ("world_transform_placement", PLACEMENTS),
    'WORLD_LOCATION': ("world_location_placement", PLACEMENTS),
    'SELECT_EMPTIES': ("select_empties_shape", SELECT_SHAPES),
}


class MOTION_BRUSH_OT_empty_size_step(bpy.types.Operator):
    bl_description = ("Make the Space Switch empties larger or smaller while dragging a Space Switch (the drag "
                      "reads this key; it never runs on its own, so the wheel keeps zooming the view)")
    bl_idname = "motion_brush.empty_size_step"
    bl_label = "Empty Size Step"
    bl_options: ClassVar = {'INTERNAL'}

    factor: bpy.props.FloatProperty(default=1.1)

    @classmethod
    def poll(cls, _context):
        return False

    def execute(self, _context):
        return {'CANCELLED'}


class MOTION_BRUSH_OT_cycle_option(bpy.types.Operator):
    bl_description = ("Cycle the current brush's sub-brush: Mask's Mode, Extend / Overshoot's Timing, Slide Nudge's Direction, Twist's Side, "
                      "Pinch's Target, "
                      "Curve / Line Project's Side, World Location / World Transform's Placement, "
                      "Select Empties' shape")
    bl_idname = "motion_brush.cycle_option"
    bl_label = "Cycle Sub-brush"
    bl_options: ClassVar = {'INTERNAL'}

    @classmethod
    def poll(cls, _context):
        """Only with a brush that has an option shown; otherwise the key stays Blender's."""
        brush = session_settings().brush
        side_hidden = brush == 'TWIST' and user_settings().twist_pivot != 'AUTO'  # see ui.draw_twist
        has_option = brush in BRUSH_OPTIONS and not side_hidden
        return has_option

    def execute(self, context):
        cycle_setting(*BRUSH_OPTIONS[session_settings().brush])
        redraw_views(None, context)
        return {'FINISHED'}


# ---- mask and cycle, from the selected keys

# (action, name, tooltip)
MASK_ACTIONS = (
    ('ALL', "Select All", "Select every location key of the selected objects or bones"),
    ('NONE', "Clear", "Deselect every location key of the selected objects or bones"),
    ('INVERT', "Invert", "Swap which location keys are selected"),
)


def set_mask(key_path, action, shown):
    """Select / deselect / invert the location keys of one target that are inside the shown range."""
    selected = key_path.selected_frames()  # one pass, not is_selected per key
    for frame in key_path.fcurve_frames():
        if not is_shown(shown, frame):
            continue
        match action:
            case 'ALL':
                key_path.set_selected(frame, True)
            case 'NONE':
                key_path.set_selected(frame, False)
            case _:
                key_path.set_selected(frame, round(frame, 3) not in selected)


class MOTION_BRUSH_OT_mask(bpy.types.Operator):
    """Set the mask (keyframe selection of the location keys) of the selected objects/bones"""
    bl_idname = "motion_brush.mask"
    bl_label = "Motion Brush Mask"
    bl_options: ClassVar = {'REGISTER', 'UNDO'}

    action: bpy.props.EnumProperty(name="Action", items=[(action, name, "") for action, name, _ in MASK_ACTIONS])

    @classmethod
    def description(cls, _context, properties):
        tooltips = {action: tooltip for action, _, tooltip in MASK_ACTIONS}
        return tooltips[properties.action]

    def execute(self, context):
        shown = shown_range(context)  # only the keys in Path Range
        for key_path in map(KeyPath, selected_targets(context)):
            set_mask(key_path, self.action, shown)
        redraw_screen(context)
        return {'FINISHED'}


def selected_key_frames(context):
    """The selected key frames (rounded, sorted) of the selected objects / bones."""
    key_paths = map(KeyPath, selected_targets(context))
    frames = {round(frame) for key_path in key_paths for frame in key_path.selected_frames()}
    return sorted(frames)


class MOTION_BRUSH_OT_cycle_range(bpy.types.Operator):
    """Set the Cycle from two selected keys that are one pose (the loop's seam): Start = the earlier, End = the later"""
    bl_idname = "motion_brush.cycle_range"
    bl_label = "Set Cycle from 2 Selected Keys"
    bl_options: ClassVar = {'INTERNAL', 'UNDO'}  # writes Scene settings

    def execute(self, context):
        frames = selected_key_frames(context)
        if len(frames) != 2:
            self.report({'WARNING'}, f"Select the 2 keys that are one pose ({len(frames)} frames selected)")
            return {'CANCELLED'}
        file_settings().cycle_start, file_settings().cycle_end = frames
        return {'FINISHED'}


# ---- Symmetrize

def source_and_target_tests(mirror, forward):
    """(is_source(frame), is_target(frame)): which half of the cycle [a, b) is copied onto which."""
    a, b = mirror.a, mirror.b
    middle = (a + b) / 2

    def in_cycle(frame):
        return a - EPSILON <= frame < b - EPSILON

    def is_source(frame):
        if not in_cycle(frame):
            return False
        if forward:
            return frame < middle - EPSILON
        return frame >= middle - EPSILON

    def is_target(frame):
        return in_cycle(frame) and not is_source(frame)

    return is_source, is_target


def median_point(key_path, source_frames):
    """The mean midpoint of the key pairs both halves already have: after one run every pair is mirrored about it, so
    running again changes nothing. (A mean of the in-between frames follows the F-Curve interpolation and would move
    the plane at every run; it is only the fallback without pairs.)"""
    mirror = key_path.mirror
    pairs = ((frame, mirror.mirrored_frame(frame)) for frame in source_frames)

    def middle(f, g):
        return (key_path.world(f) + key_path.world(g)) / 2

    middles = [middle(f, g) for f, g in pairs if g in key_path.location]
    if middles:
        return sum(middles, Vector()) / len(middles)
    every_frame = range(math.ceil(mirror.a), math.floor(mirror.b))
    total = sum((key_path.world_at(frame) for frame in every_frame), Vector())
    return total / max(1, int(mirror.b - mirror.a))


def mirror_point(key_path, source_frames):
    """Where the mirror planes are (the Pivot setting); Origin and 3D Cursor do not depend on the keys."""
    match file_settings().mirror_pivot:
        case 'ORIGIN':
            return mirror_origin(key_path.target)
        case 'MEDIAN':
            return median_point(key_path, source_frames)
        case _:
            return Vector(bpy.context.scene.cursor.location)


def move_key(key_path, frame, world_point):
    """Put the key of this frame at world_point, making the key if there is none."""
    if frame not in key_path.location:
        key_path.flush()
        measure_keys(bpy.context, key_path, [frame])
    offset = key_path.jacobian[frame].inverted_safe() @ (world_point - key_path.start_world[frame])
    key_path.store(frame, key_path.start_location[frame] + offset)


def symmetrize(key_path, forward):
    """Make the mirror range [a, b] of one target symmetric (location keys): the keys of the source half (forward: the
    earlier one) are reflected onto their mirrored frames; keys of the other half without a source key are deleted.
    Only shown keys change (Path Range); the mask is ignored, like sculpt's Symmetrize. The cycle's end key (only if
    it has one) gets the start key's position."""
    mirror = key_path.mirror
    if not mirror.whole_frames():
        return
    a, b = mirror.a, mirror.b
    is_source, is_target = source_and_target_tests(mirror, forward)
    sources = [frame for frame in key_path.sampled_frames() if is_source(frame)]
    origin = mirror_point(key_path, sources)

    def editable(frame):
        if frame in key_path.protected:
            return False
        return is_shown(key_path.shown, frame)

    def reflected(frame):
        offset = key_path.world(frame) - origin
        return origin + key_path.reflect @ offset

    targets = {mirror.mirrored_frame(frame): reflected(frame) for frame in sources}
    unmatched = [g for g in key_path.sampled_frames() if is_target(g) and g not in targets and editable(g)]
    for frame in unmatched:
        key_path.remove(frame, mirrored=False)
    for frame, point in targets.items():
        if frame is not None and editable(frame):
            move_key(key_path, frame, point)
    if b in key_path.location and (a in targets or a in key_path.location):  # the cycle's end = its start
        start = targets.get(a, key_path.world(a) if a in key_path.location else None)
        if editable(b):
            move_key(key_path, b, start)


def why_not_symmetrize():
    """The warning to show instead of running, or None."""
    if file_settings().mirror_mode != 'HALF_OFFSET':
        return "Turn Mirror on first"
    mirror = Mirror.from_settings()
    if mirror.b - mirror.a < 1:
        return "Cycle range is empty: set Start < End"
    if not mirror.whole_frames():
        length = int(mirror.b - mirror.a)
        return f"Mirror Half needs an even length (End - Start is {length}): its pairs would be half frames"
    return None


# (direction, name, short, tooltip)
DIRECTIONS = (
    ('FORWARD', "Earlier → Later", "The earlier half is the source",
     "Copy the earlier half of the cycle, mirrored, onto the later half (location keys)"),
    ('BACKWARD', "Later → Earlier", "The later half is the source",
     "Copy the later half of the cycle, mirrored, onto the earlier half (location keys)"),
)


class MOTION_BRUSH_OT_symmetrize(bpy.types.Operator):
    """Make the mirror range symmetric (location keys): one half is copied, mirrored, onto the other"""
    bl_idname = "motion_brush.symmetrize"
    bl_label = "Symmetrize"
    bl_options: ClassVar = {'REGISTER', 'UNDO'}

    direction: bpy.props.EnumProperty(name="Direction", items=[row[:3] for row in DIRECTIONS])

    @classmethod
    def description(cls, _context, properties):
        tooltips = {row[0]: row[3] for row in DIRECTIONS}
        return tooltips[properties.direction]

    def execute(self, context):
        warning = why_not_symmetrize()
        if warning:
            self.report({'WARNING'}, warning)
            return {'CANCELLED'}
        key_paths = build_key_paths(context, masked=False)  # the mask is ignored, Path Range not
        if not key_paths:
            self.report({'WARNING'}, "Select objects/bones with location keys")
            return {'CANCELLED'}
        for key_path in key_paths:
            symmetrize(key_path, self.direction == 'FORWARD')
        finish_stroke(context, key_paths)
        redraw_screen(context)
        return {'FINISHED'}


# ---- the brush circle

class MOTION_BRUSH_OT_hover(bpy.types.Operator):
    """Follow the mouse to draw the brush circle"""
    bl_idname = "motion_brush.hover"
    bl_label = "Motion Brush Hover"
    bl_options: ClassVar = {'INTERNAL'}

    def invoke(self, context, event):
        show(mouse=(event.mouse_x, event.mouse_y))
        if context.area:
            context.area.tag_redraw()
        return {'PASS_THROUGH'}
