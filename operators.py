"""The other operators."""
import math

from mathutils import Vector
import bpy

from .constants import BRUSHES, PLACEMENTS, CURVE_SIDES, SELECT_SHAPES, LINE_SIDES, NUDGE_DIRECTIONS, PINCH_TARGETS, TWIST_SIDES, ONLY_WITH_SPACE_SWITCH
from .debug_log import log_entry
from .draw import _ui
from .key_path import KeyPath, Mirror, build_key_paths, is_shown, mirror_origin, shown_range
from .stroke import finish_stroke
from .properties import file_settings, redraw_views, session_settings, user_settings
from .measure import measure_keys
from .targets import selected_targets


class MOTION_BRUSH_OT_set(bpy.types.Operator):
    """Set the Motion Brush type"""
    bl_idname = "motion_brush.set"
    bl_label = "Set Motion Brush"
    bl_options = {'INTERNAL'}

    brush: bpy.props.EnumProperty(name="Brush", items=BRUSHES)

    @classmethod
    def description(cls, context, props):
        return next(b[2] for b in BRUSHES if b[0] == props.brush)

    def execute(self, context):
        if self.brush in ONLY_WITH_SPACE_SWITCH and not user_settings().space_switch:
            return {'PASS_THROUGH'}
        session_settings().brush = self.brush
        log_entry(set_brush=self.brush)
        return {'FINISHED'}


# the setting a brush's option key cycles: brush -> (setting, its items)
BRUSH_OPTIONS = {'SLIDE_NUDGE': ("nudge_direction", NUDGE_DIRECTIONS), 'TWIST': ("twist_side", TWIST_SIDES),
                 'PINCH': ("pinch_target", PINCH_TARGETS), 'CURVE_PROJECT': ("curve_side", CURVE_SIDES),
                 'LINE_PROJECT': ("line_side", LINE_SIDES), 'WORLD_TRANSFORM': ("world_transform_placement", PLACEMENTS),
                 'WORLD_LOCATION': ("world_location_placement", PLACEMENTS),
                 'SELECT_EMPTIES': ("select_empties_shape", SELECT_SHAPES)}


class MOTION_BRUSH_OT_empty_size_step(bpy.types.Operator):
    bl_description = ("Make the Space Switch empties larger or smaller while dragging a Space Switch (the drag "
                      "reads this key; it never runs on its own, so the wheel keeps zooming the view)")
    bl_idname = "motion_brush.empty_size_step"
    bl_label = "Empty Size Step"
    bl_options = {'INTERNAL'}

    factor: bpy.props.FloatProperty(default=1.1)

    @classmethod
    def poll(cls, context):
        return False

    def execute(self, context):
        return {'CANCELLED'}


class MOTION_BRUSH_OT_cycle_option(bpy.types.Operator):
    """Cycle the current brush's option: Slide Nudge's Direction, Twist's Side, Pinch's Target, Curve / Line Project's Side, World Location / World Transform's Placement, Select Empties' shape"""
    bl_idname = "motion_brush.cycle_option"
    bl_label = "Cycle Brush Option"
    bl_options = {'INTERNAL'}

    @classmethod
    def poll(cls, context):
        """Only with a brush that has an option chosen; otherwise the key stays Blender's."""
        return session_settings().brush in BRUSH_OPTIONS

    def execute(self, context):
        name, items = BRUSH_OPTIONS[session_settings().brush]
        ids = [i[0] for i in items]
        setattr(user_settings(), name, ids[(ids.index(getattr(user_settings(), name)) + 1) % len(ids)])
        redraw_views(None, context)
        return {'FINISHED'}


class MOTION_BRUSH_OT_mask(bpy.types.Operator):
    """Set the mask (keyframe selection of the location keys) of the selected objects/bones"""
    bl_idname = "motion_brush.mask"
    bl_label = "Motion Brush Mask"
    bl_options = {'REGISTER', 'UNDO'}

    action: bpy.props.EnumProperty(name="Action", items=[('ALL', "Select All", ""), ('NONE', "Clear", ""),
                                                        ('INVERT', "Invert", "")])

    @classmethod
    def description(cls, context, properties):
        return {'ALL': "Select every location key of the selected objects or bones",
                'NONE': "Deselect every location key of the selected objects or bones",
                'INVERT': "Swap which location keys are selected"}[properties.action]

    def execute(self, context):
        rng = shown_range(context)  # only the keys in Path Range
        for t in map(KeyPath, selected_targets(context)):
            sel = t.selected_frames()  # one pass, not is_selected per key
            for f in (f for f in t.fcurve_frames() if is_shown(rng, f)):
                t.set_selected(f, {'ALL': True, 'NONE': False}.get(self.action, round(f, 3) not in sel))
        for area in context.screen.areas:
            area.tag_redraw()
        return {'FINISHED'}


def selected_key_frames(context):
    """The selected key frames (rounded, sorted) of the selected objects / bones."""
    return sorted({round(f) for t in map(KeyPath, selected_targets(context)) for f in t.selected_frames()})


class MOTION_BRUSH_OT_cycle_range(bpy.types.Operator):
    """Set the Cycle from two selected keys that are one pose (the loop's seam): Start = the earlier, End = the later"""
    bl_idname = "motion_brush.cycle_range"
    bl_label = "Set Cycle from 2 Selected Keys"
    bl_options = {'INTERNAL', 'UNDO'}  # writes Scene settings

    def execute(self, context):
        fr = selected_key_frames(context)
        if len(fr) != 2:
            self.report({'WARNING'}, f"Select the 2 keys that are one pose ({len(fr)} frames selected)")
            return {'CANCELLED'}
        file_settings().cycle_start, file_settings().cycle_end = fr
        return {'FINISHED'}


def symmetrize(t, forward):
    """Make the mirror range [a, b] of track t symmetric (location keys): the keys of the source half (forward: the
    earlier one) are reflected onto their mirrored frames; keys of the other half without a source key are deleted.
    Only shown keys change (Path Range); the mask is ignored, like sculpt's Symmetrize. The cycle's end key (only if it has one)
    gets the start key's position."""
    m, R, eps = t.mirror, t.reflect, 1e-4
    if not m.whole_frames():
        return
    a, b = m.a, m.b
    mid, inside = (a + b) / 2, (lambda f: a - eps <= f <= b + eps)
    first = (lambda f: f < mid - eps) if forward else (lambda f: f > mid + eps)
    in_cycle = lambda f: a - eps <= f < b - eps
    is_source = (lambda f: in_cycle(f) and first(f)) if forward else (lambda f: in_cycle(f) and f >= mid - eps)
    is_target = lambda f: in_cycle(f) and not is_source(f)
    # where the planes are (the Pivot setting). Origin and 3D Cursor do not depend on the keys, so running again
    # changes nothing. Median Point: the mean midpoint of the key pairs both
    # halves already have: after one run every pair is mirrored about it, so running again changes nothing either
    # (a mean of the in-between frames follows the F-Curve interpolation and would move the plane at every run)
    mids = [(t.world(f) + t.world(g)) / 2 for f in t.sampled_frames()
            if inside(f) and is_source(f) and (g := m.mirrored_frame(f)) in t.location]
    def median():
        if mids:
            return sum(mids, Vector()) / len(mids)
        return sum((t.world_at(f) for f in range(math.ceil(a), math.floor(b))), Vector()) / max(1, int(b - a))

    o = {'ORIGIN': lambda: mirror_origin(t.target), 'MEDIAN': median,
         'CURSOR': lambda: Vector(bpy.context.scene.cursor.location)}[file_settings().mirror_pivot]()
    editable = lambda f: f not in t.protected and is_shown(t.shown, f)
    targets = {m.mirrored_frame(f): o + R @ (t.world(f) - o) for f in t.sampled_frames() if inside(f) and is_source(f)}
    for g in [g for g in t.sampled_frames() if is_target(g) and g not in targets and editable(g)]:
        t.remove(g, mirrored=False)

    def put(g, q):
        if g is None or not editable(g):
            return
        if g not in t.location:
            t.flush()
            measure_keys(bpy.context, t, [g])
        t.store(g, t.start_location[g] + t.jacobian[g].inverted_safe() @ (q - t.start_world[g]))

    for g, q in targets.items():
        put(g, q)
    if b in t.location and (a in targets or a in t.location):
        put(b, targets.get(a, t.world(a) if a in t.location else None))  # the cycle's end = its start; no new key


class MOTION_BRUSH_OT_symmetrize(bpy.types.Operator):
    """Make the mirror range symmetric (location keys): one half is copied, mirrored, onto the other"""
    bl_idname = "motion_brush.symmetrize"
    bl_label = "Symmetrize"
    bl_options = {'REGISTER', 'UNDO'}

    direction: bpy.props.EnumProperty(name="Direction", items=[
        ('FORWARD', "Earlier → Later", "The earlier half is the source"),
        ('BACKWARD', "Later → Earlier", "The later half is the source")])

    @classmethod
    def description(cls, context, properties):
        return {'FORWARD': "Copy the earlier half of the cycle, mirrored, onto the later half (location keys)",
                'BACKWARD': "Copy the later half of the cycle, mirrored, onto the earlier half (location keys)"}[properties.direction]

    def execute(self, context):
        if file_settings().mirror_mode != 'HALF_OFFSET':
            self.report({'WARNING'}, "Turn Mirror on first")
            return {'CANCELLED'}
        m = Mirror.from_settings()
        if m.b - m.a < 1:
            self.report({'WARNING'}, "Cycle range is empty: set Start < End")
            return {'CANCELLED'}
        if not m.whole_frames():
            self.report({'WARNING'}, f"Mirror Half needs an even length (End - Start is {int(m.b - m.a)}): "
                                     "its pairs would be half frames")
            return {'CANCELLED'}
        # the mask is ignored, like sculpt's Symmetrize; Path Range not
        key_paths = build_key_paths(context, masked=False)
        if not key_paths:
            self.report({'WARNING'}, "Select objects/bones with location keys")
            return {'CANCELLED'}
        for t in key_paths:
            symmetrize(t, self.direction == 'FORWARD')
        finish_stroke(context, key_paths)
        for area in context.screen.areas:
            area.tag_redraw()
        return {'FINISHED'}


class MOTION_BRUSH_OT_hover(bpy.types.Operator):
    """Follow the mouse to draw the brush circle"""
    bl_idname = "motion_brush.hover"
    bl_label = "Motion Brush Hover"
    bl_options = {'INTERNAL'}

    def invoke(self, context, event):
        _ui["mouse"] = (event.mouse_x, event.mouse_y)
        if context.area:
            context.area.tag_redraw()
        return {'PASS_THROUGH'}
