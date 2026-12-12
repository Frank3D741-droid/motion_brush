"""The settings, in three places (never on objects, so duplicating an object copies none):
user (add-on preferences): what the user likes in every file; file (Scene): what belongs to the work in this .blend;
session (WindowManager): view state that need not survive."""
import math

import bpy

from .graph.mode import leave_brush_mode
from .graph.settings import MotionBrushGraphSettings
from .falloff import falloff_property
from .stroke_settings import StrokeSettings
from .constants import (
    AUTO_SMOOTH,
    BRUSHES,
    BRUSH_INDEX,
    DEFAULT_SIZE,
    DEFAULT_STRENGTH,
    EXTEND_AFFECT,
    EXTEND_TIMING,
    EXTREME_SNAPS,
    PLACEMENTS,
    SELECT_SHAPES,
    LINE_SIDES,
    NUDGE_DIRECTIONS,
    CURVE_SIDES,
    PINCH_TARGETS,
    TWIST_SIDES,
    MASK_BRUSHES,
    MASK_MODES,
    MIRROR_MODES,
    MIRROR_PIVOTS,
    NO_STRENGTH_PRESSURE,
    PATH_RANGES,
    TWIST_PIVOTS,
    SLIDES,
    ONLY_WITH_SPACE_SWITCH,
    SPACE_BRUSHES,
    STROKE_BRUSHES)


def user_settings():
    return bpy.context.preferences.addons[__package__].preferences


def file_settings():
    return bpy.context.scene.motion_brush


def cycle_range():
    """(Start, End) of the Cycle: its own numbers, or the scene's Start / End while it follows the scene (read here,
    not copied)."""
    fs, scene = file_settings(), bpy.context.scene
    if fs.cycle_use_scene_range:
        return scene.frame_start, scene.frame_end
    return fs.cycle_start, fs.cycle_end


def session_settings():
    return bpy.context.window_manager.motion_brush


def redraw_views(settings, context):
    for a in (a for w in context.window_manager.windows for a in w.screen.areas if a.type == 'VIEW_3D'):
        a.tag_redraw()


def current_slot():
    """The current brush's place in the per-brush vectors (Space Switch brushes have none: the first)."""
    i = BRUSH_INDEX[session_settings().brush]
    return i if i < len(STROKE_BRUSHES) else 0


def current_brush_slot(store):
    """get / set of the current brush's entry in the per-brush vector `store`."""
    def get(settings):
        return getattr(settings, store)[current_slot()]

    def set(settings, value):
        if session_settings().brush not in SPACE_BRUSHES:  # no settings of its own: F must not change another's
            getattr(settings, store)[current_slot()] = value

    return dict(get=get, set=set)


def display_size(scale):
    """The Empty Size as an empty's own display size: it is drawn at its scale, so the scale is divided out and every
    Space Switch empty is the same size on screen."""
    return user_settings().empty_size / (max(map(abs, scale)) or 1.0)


def resize_empties(settings, context):
    """Empty Size changed: every Space Switch empty follows, in every scene."""
    for scene in bpy.data.scenes:
        for link in (x for x in scene.motion_brush.space_switch_links if x.empty):
            shown = link.target if link.kind == 'IK' else link.empty  # an IK link: the pole (its empty is the armature)
            shown.empty_display_size = display_size(shown.matrix_world.to_scale())
    redraw_views(settings, context)


class MotionBrushPreferences(StrokeSettings, bpy.types.AddonPreferences):
    """Size / Strength / Falloff and the pen pressures are per brush, like sculpt: stored in hidden vectors, and size /
    strength read and write the current brush's slot (so the UI and F / Shift+F act on the current brush)."""
    bl_idname = __package__

    sizes: bpy.props.IntVectorProperty(size=len(STROKE_BRUSHES), default=[DEFAULT_SIZE] * len(STROKE_BRUSHES),
                                                  min=1, options={'HIDDEN'})
    strengths: bpy.props.FloatVectorProperty(
        size=len(STROKE_BRUSHES), default=[DEFAULT_STRENGTH.get(b[0], 0.5) for b in STROKE_BRUSHES], min=0.0, max=1.0,
        options={'HIDDEN'})
    size: bpy.props.IntProperty(name="Size", description="Brush radius (per brush)", min=1, soft_max=500,
                                           subtype='PIXEL', **current_brush_slot("sizes"))
    strength: bpy.props.FloatProperty(name="Strength", description="Brush strength (per brush)",
                                                 min=0.0, max=1.0, subtype='FACTOR', **current_brush_slot("strengths"))
    falloffs: bpy.props.IntVectorProperty(size=len(STROKE_BRUSHES), default=[0] * len(STROKE_BRUSHES), options={'HIDDEN'})
    falloff: falloff_property(current_brush_slot("falloffs"))
    use_pressure_sizes: bpy.props.BoolVectorProperty(size=len(STROKE_BRUSHES), default=[False] * len(STROKE_BRUSHES),
                                                               options={'HIDDEN'})
    use_pressure_strengths: bpy.props.BoolVectorProperty(
        size=len(STROKE_BRUSHES), default=[b[0] not in NO_STRENGTH_PRESSURE for b in STROKE_BRUSHES], options={'HIDDEN'})
    use_pressure_size: bpy.props.BoolProperty(
        name="Size Pressure", description="Pen pressure scales the size (per brush)",
        **current_brush_slot("use_pressure_sizes"))
    use_pressure_strength: bpy.props.BoolProperty(
        name="Strength Pressure", description="Pen pressure scales the strength (per brush; off for Grab, Slide Grab, "
                                              "Twist, as Blender's Grab / Thumb / Pose)",
        **current_brush_slot("use_pressure_strengths"))
    # colors (display values, COLOR_GAMMA) laid out so the layers don't blend. Default theme: viewport 0.239,
    # grid 0.329 (neutral) -> the path is a muted blue-gray (separated from the grid by hue, value ~0.35-0.45),
    # masked keys neutral 0.45, editable keys / segments 1.0 (far brighter than everything else)
    path_before: bpy.props.FloatVectorProperty(
        name="Path Before", description="Color of the path before the current frame",
        subtype='COLOR_GAMMA', size=3, min=0.0, max=1.0, default=(0.26, 0.34, 0.46), update=redraw_views)
    path_after: bpy.props.FloatVectorProperty(
        name="Path After", description="Color of the path after the current frame",
        subtype='COLOR_GAMMA', size=3, min=0.0, max=1.0, default=(0.34, 0.44, 0.58), update=redraw_views)
    mask_editable: bpy.props.FloatVectorProperty(
        name="Editable", description="Color of the keys and path segments a mask leaves editable",
        subtype='COLOR_GAMMA', size=3, min=0.0, max=1.0, default=(1.0, 1.0, 1.0))
    mask_masked: bpy.props.FloatVectorProperty(
        name="Masked", description="Color of the keys a mask protects",
        subtype='COLOR_GAMMA', size=3, min=0.0, max=1.0, default=(0.45, 0.45, 0.45))
    cycle_seam: bpy.props.FloatVectorProperty(
        name="Cycle Seam", description="Color of the Cycle's Start and End keys",
        subtype='COLOR_GAMMA', size=3, min=0.0, max=1.0, default=(0.9, 0.25, 0.9), update=redraw_views)

    show_path: bpy.props.BoolProperty(
        name="Show Path", description="Draw the selected objects' / bones' paths, whichever tool is active",
        default=False, update=redraw_views)
    debug_log: bpy.props.BoolProperty(
        name="Debug Log", description="Show the Debug Log button in the Settings panel (for finding bugs)",
        default=False)

    space_switch: bpy.props.BoolProperty(
        name="Space Switch", description="Add the Space Switch brushes (Aim, World Location, World Transform, FK, IK, Select Empties): edit a "
                                         "rotation by moving an aim point, a location or the whole transform by "
                                         "editing a world-space empty (empties can go under one another: FK, IK), "
                                         "then bake it back",
        default=False)
    graph_brushes: bpy.props.BoolProperty(
        name="Graph Editor Brushes (experimental)",
        description="Add brushes for F-Curve values to the Graph Editor: a Motion Brush tab in its sidebar and a key "
                    "that switches brushing on", default=False, update=lambda self, context: leave_brush_mode(self))
    # how the brushes work: the same in every .blend and every Scene
    auto_smooth: bpy.props.FloatProperty(
        name="Auto-Smooth", description="Smoothing after each dab (Relax for slide brushes)",
        default=0.0, min=0.0, max=1.0, subtype='FACTOR')
    use_pressure_auto_smooth: bpy.props.BoolProperty(name="Auto-Smooth Pressure", description="Pen pressure scales Auto-Smooth", default=False)
    keep_mask_ends: bpy.props.BoolProperty(
        name="Keep Ends", description="With Use Mask: the first and last key of each run of editable keys stay where "
                                      "they are (no brush moves or deletes them); Complex can still split next to them",
        default=True)
    mask_mode: bpy.props.EnumProperty(description="How the Mask brush picks keys", name="Mask Mode", items=MASK_MODES, default='BRUSH')
    extreme_snap: bpy.props.EnumProperty(
        name="Snap To", description="Extremes the Extreme mask mode snaps to (path ends always count)",
        items=EXTREME_SNAPS, default='BOTH')
    extreme_prominence: bpy.props.FloatProperty(
        name="Speed Prominence", description="A speed minimum counts if the speed on both sides rises by this "
                                             "fraction (filters jitter on dense keys)", default=0.3, min=0.0,
        soft_max=2.0)
    extreme_angle: bpy.props.FloatProperty(
        name="Turn Angle", description="A direction extreme turns more than this", subtype='ANGLE',
        default=math.radians(45.0), min=math.radians(5.0), max=math.radians(175.0))
    extreme_window: bpy.props.IntProperty(
        name="Window", description="Keys on each side used to measure the turn (larger = less sensitive to jitter)",
        default=2, min=1, soft_max=10)
    twist_pivot: bpy.props.EnumProperty(description="What the keys turn around", name="Pivot", items=TWIST_PIVOTS, default='AUTO')
    twist_side: bpy.props.EnumProperty(description="Which keys turn, counted in time from the pivot key", name="Side", items=TWIST_SIDES, default='AFTER')
    pinch_target: bpy.props.EnumProperty(description="The line the keys are gathered onto", name="Target", items=PINCH_TARGETS, default='PATH')
    curve_side: bpy.props.EnumProperty(description="Which keys move onto the drawn curve", name="Side", items=CURVE_SIDES, default='BOTH')
    curve_retrace: bpy.props.FloatProperty(
        name="Retrace Distance",
        description="Moving back to within this many pixels of the curve you already drew erases the curve back to "
                    "there. 0 = never erase: the curve may cross itself, and then keys near a crossing can land on "
                    "either part",
        default=8.0, min=0.0, subtype='PIXEL', unit='NONE')
    line_side: bpy.props.EnumProperty(description="Which keys move onto the line", name="Side", items=LINE_SIDES, default='RIGHT')
    empty_size: bpy.props.FloatProperty(
        name="Empty Size", description="Size of the empties of all the Space Switches (Aim, World Location, World "
                                       "Transform, FK): they all change together. Mouse wheel while dragging a Space "
                                       "Switch (Hotkeys panel)",
        default=0.2, min=0.01, soft_max=5.0, unit='LENGTH', update=resize_empties)
    select_empties_shape: bpy.props.EnumProperty(description="The shape Select Empties selects with", name="Shape", items=SELECT_SHAPES, default='LASSO')
    world_location_placement: bpy.props.EnumProperty(description="Where World Location puts its empty", name="Placement", items=PLACEMENTS, default='OFFSET')
    world_transform_placement: bpy.props.EnumProperty(description="Where World Transform puts its empty", name="Placement", items=PLACEMENTS, default='SAME_PLACE')
    nudge_direction: bpy.props.EnumProperty(description="Which way in time the keys are pushed", name="Direction", items=NUDGE_DIRECTIONS, default='STROKE')
    extend_affect: bpy.props.EnumProperty(description="Which paths get new keys", name="Affect", items=EXTEND_AFFECT, default='UNDER')
    # timing of the drawn brushes, one set per brush; Extend and Overshoot (like a smear) default to Shape Only, 1 frame
    extend_timing: bpy.props.EnumProperty(description="How the new keys are spread over frames", name="Timing", items=EXTEND_TIMING, default='SHAPE')
    extend_time_scale: bpy.props.FloatProperty(
        name="Time Scale", description="Hand Speed: 2 = the motion takes twice as long as the stroke",
        default=1.0, min=0.05, soft_max=10.0)
    extend_frames: bpy.props.IntProperty(name="Frames", description="Shape Only: how many frames to add", default=1, min=1,
                                              soft_max=240)
    overshoot_timing: bpy.props.EnumProperty(description="How the new keys are spread over frames", name="Timing", items=EXTEND_TIMING, default='SHAPE')
    overshoot_time_scale: bpy.props.FloatProperty(
        name="Time Scale", description="Hand Speed: 2 = the motion takes twice as long as the stroke",
        default=1.0, min=0.05, soft_max=10.0)
    overshoot_frames: bpy.props.IntProperty(name="Frames", description="Shape Only: how many frames to add", default=1, min=1,
                                                 soft_max=240)
    graph: bpy.props.PointerProperty(type=MotionBrushGraphSettings)  # the Graph Editor brushes

    def draw(self, context):
        col = self.layout.column()
        col.prop(self, "debug_log")
        col.prop(self, "space_switch")
        col.prop(self, "graph_brushes")
        for name in ("path_before", "path_after", "mask_editable", "mask_masked", "cycle_seam"):
            col.prop(self, name)


def remember_changes(*classes):
    """Blender saves the preferences only when they are marked changed, which a change by a key or an operator does
    not do: every setting of these classes marks it (on top of its own update)."""
    def chained(update):
        def changed(settings, context):
            context.preferences.is_dirty = True
            if update:
                update(settings, context)
        return changed

    own_and_mixed = (p for c in classes for base in c.__mro__ for p in base.__dict__.get("__annotations__", {}).values())
    for prop in {id(p): p for p in own_and_mixed if getattr(p, "function", None) not in
                 (None, bpy.props.PointerProperty)}.values():
        prop.keywords["update"] = chained(prop.keywords.get("update"))


remember_changes(MotionBrushPreferences, MotionBrushGraphSettings)


class MotionBrushSpaceSwitchLink(bpy.types.PropertyGroup):
    """An aim that is not baked back yet: its empty and the object whose constraints target it."""
    empty: bpy.props.PointerProperty(type=bpy.types.Object)
    target: bpy.props.PointerProperty(type=bpy.types.Object)
    kind: bpy.props.StringProperty()  # the brush that made it (space_switch/kinds.py); empty: unknown, guessed from the constraints


class MotionBrushFileSettings(bpy.types.PropertyGroup):
    space_switch_links: bpy.props.CollectionProperty(type=MotionBrushSpaceSwitchLink)
    path_range: bpy.props.EnumProperty(description="Which part of the paths is drawn and edited", 
        name="Path Range", items=PATH_RANGES, default='ALL', update=redraw_views)
    range_before: bpy.props.IntProperty(
        name="Before", description="Around Frame: frames shown and edited before the current frame",
        default=10, min=0, soft_max=100, update=redraw_views)
    range_after: bpy.props.IntProperty(
        name="After", description="Around Frame: frames shown and edited after the current frame",
        default=10, min=0, soft_max=100, update=redraw_views)
    mirror_mode: bpy.props.EnumProperty(description="Whether editing one half of the range also edits the other", 
        name="Mirror", items=MIRROR_MODES, default='OFF', update=redraw_views)
    mirror_half: bpy.props.BoolProperty(  # the checkbox for mirror_mode: stores nothing of its own
        name="Mirror Half", description="Location keys: mirrored over time inside Start / End, frame f <-> f + half "
                                        "the range (Cycle does not need to be on)",
        get=lambda s: s.mirror_mode == 'HALF_OFFSET',
        set=lambda s, on: setattr(s, "mirror_mode", 'HALF_OFFSET' if on else 'OFF'))
    mirror_axes: bpy.props.BoolVectorProperty(
        name="Mirror Axes", description="Reflect across these planes of the armature / parent space (none: time only)",
        size=3, default=(True, False, False), update=redraw_views)
    mirror_pivot: bpy.props.EnumProperty(
        name="Pivot", description="Where Symmetrize puts the mirror planes (the axes above give their directions)",
        items=MIRROR_PIVOTS, default='ORIGIN', update=redraw_views)
    cycle_on: bpy.props.BoolProperty(
        name="Cycle", description="Start and End are one pose (the loop's seam): the keys from Start to End are a loop "
                                  "(Mirror Half uses the same Start / End without it)", default=False, update=redraw_views)
    cycle_start: bpy.props.IntProperty(
        name="Start", description="Cycle: first frame (the same pose as End)", default=1, update=redraw_views)
    cycle_end: bpy.props.IntProperty(
        name="End", description="Cycle: last frame (the same pose as Start)", default=25, update=redraw_views)
    cycle_use_scene_range: bpy.props.BoolProperty(
        name="Scene Range", description="Cycle = the scene's Start / End", default=False, update=redraw_views)
    use_mask: bpy.props.BoolProperty(
        name="Use Mask", description="Brushes only edit selected keys (keyframe selection); "
                                     "unselected keys are protected", default=False)
    mask_invert: bpy.props.BoolProperty(
        name="Invert Mask", description="Protect the selected keys instead (sculpt-style: selected = masked)",
        default=False)


class MotionBrushSessionSettings(bpy.types.PropertyGroup):
    brush: bpy.props.EnumProperty(name="Brush", items=BRUSHES, default='GRAB')


def stroke_kind():
    """The brush a stroke runs: Mask in Box / Extreme mode is the internal gesture 'MASK_BOX' / 'MASK_EXTREME'
    (not in BRUSHES)."""
    brush, mode = session_settings().brush, user_settings().mask_mode
    if brush in ONLY_WITH_SPACE_SWITCH and not user_settings().space_switch:
        return 'GRAB'  # switched off in the preferences while chosen
    if brush == 'SELECT_EMPTIES' and user_settings().select_empties_shape != 'CIRCLE':
        return f"SELECT_{user_settings().select_empties_shape}"
    return f"MASK_{mode}" if brush == 'MASK' and mode != 'BRUSH' else brush


def brush_uses(setting):
    """Does the current brush (and its mode) use this setting? Unused settings are hidden, not greyed out
    (changing a visible setting that does nothing is counter-intuitive)."""
    b = stroke_kind()
    falloff_brushes = {'GRAB', 'SMOOTH', 'RANDOMIZE', 'TWIST', 'PINCH'} | SLIDES
    return {
        'SIZE': b not in {'LINE_PROJECT', 'CURVE_PROJECT', 'TRIM', 'MASK_BOX', 'MASK_EXTREME', 'SELECT_BOX',
                          'SELECT_LASSO'} | SPACE_BRUSHES,
        'STRENGTH': b not in {'LINE_PROJECT', 'CURVE_PROJECT', 'TRIM', 'EXTEND', 'OVERSHOOT', 'SELECT_EMPTIES',
                              'SELECT_BOX', 'SELECT_LASSO'} | MASK_BRUSHES | SPACE_BRUSHES,
        'FALLOFF': b in falloff_brushes or (b == 'EXTEND' and user_settings().extend_affect == 'FALLOFF'),
        'AUTO_SMOOTH': b in AUTO_SMOOTH,
    }[setting]


# (class, owner of the pointer) -- the preferences class has no pointer
PROPERTY_CLASSES = ((MotionBrushPreferences, None), (MotionBrushSpaceSwitchLink, None),
                    (MotionBrushFileSettings, bpy.types.Scene),
                    (MotionBrushSessionSettings, bpy.types.WindowManager))
