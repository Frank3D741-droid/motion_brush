"""The settings, in three places (never on objects, so duplicating an object copies none):
user (add-on preferences): what the user likes in every file; file (Scene): what belongs to the work in this .blend;
session (WindowManager): view state that need not survive."""
import inspect
import itertools
import math

import bpy

from .constants import (
    AUTO_SMOOTH,
    BRUSH_INDEX,
    BRUSHES,
    CURVE_SIDES,
    DEFAULT_SIZE,
    DEFAULT_STRENGTH,
    EXTEND_AFFECT,
    EXTEND_TIMING,
    EXTREME_SNAPS,
    LINE_SIDES,
    MASK_MODES,
    MIRROR_MODES,
    MIRROR_PIVOTS,
    NO_STRENGTH_PRESSURE,
    NUDGE_DIRECTIONS,
    ONLY_WITH_SPACE_SWITCH,
    PATH_RANGES,
    PINCH_TARGETS,
    PLACEMENTS,
    SELECT_SHAPES,
    SPACE_BRUSHES,
    STROKE_BRUSHES,
    TWIST_PIVOTS,
    TWIST_SIDES,
    WITH_FALLOFF,
    WITHOUT_SIZE,
    WITHOUT_STRENGTH,
)
from .falloff import falloff_property
from .graph.mode import leave_brush_mode
from .graph.settings import MotionBrushGraphSettings
from .stroke_settings import StrokeSettings


def user_settings():
    return bpy.context.preferences.addons[__package__].preferences


def file_settings():
    return bpy.context.scene.motion_brush


def session_settings():
    return bpy.context.window_manager.motion_brush


def cycle_setting(name, items):
    """Set the choice setting `name` of the preferences to the item after the current one."""
    choices = [item[0] for item in items]
    following = choices.index(getattr(user_settings(), name)) + 1
    setattr(user_settings(), name, choices[following % len(choices)])


def cycle_range():
    """(Start, End) of the Cycle: its own numbers, or the scene's Start / End while it follows the scene."""
    settings, scene = file_settings(), bpy.context.scene
    if settings.cycle_use_scene_range:
        return scene.frame_start, scene.frame_end
    return settings.cycle_start, settings.cycle_end


def areas(context):
    for window in context.window_manager.windows:
        yield from window.screen.areas


def redraw_views(_settings, context):
    for area in areas(context):
        if area.type == 'VIEW_3D':
            area.tag_redraw()


# ---- per-brush values: size, strength... are kept per brush in hidden vectors; the visible property is the
# current brush's entry, so the UI and F / Shift+F act on the current brush

def current_slot():
    """The current brush's place in the per-brush vectors (Space Switch brushes have none: the first)."""
    index = BRUSH_INDEX[session_settings().brush]
    return index if index < len(STROKE_BRUSHES) else 0


def current_brush_slot(vector):
    """get / set of the current brush's entry in the per-brush vector named `vector`."""
    def get_value(settings):
        return getattr(settings, vector)[current_slot()]

    def set_value(settings, value):
        if session_settings().brush not in SPACE_BRUSHES:  # no entry of its own: F must not change another's
            getattr(settings, vector)[current_slot()] = value

    return {"get": get_value, "set": set_value}


def per_brush(kind, default, **options):
    """A hidden vector with one entry per stroke brush; default: brush ID -> value."""
    defaults = [default(b[0]) for b in STROKE_BRUSHES]
    return kind(size=len(STROKE_BRUSHES), default=defaults, options={'HIDDEN'}, **options)


# ---- declarations used more than once

def color(name, description, default, **options):
    return bpy.props.FloatVectorProperty(
        name=name,
        description=description,
        default=default,
        subtype='COLOR_GAMMA',
        size=3,
        min=0.0,
        max=1.0,
        **options,
    )


def choice(name, description, items, default):
    return bpy.props.EnumProperty(name=name, description=description, items=items, default=default)


def timing():
    return choice("Timing", "How the new keys are spread over frames", EXTEND_TIMING, 'SHAPE')


def time_scale():
    return bpy.props.FloatProperty(
        name="Time Scale",
        description="Hand Speed: 2 = the motion takes twice as long as the stroke",
        default=1.0,
        min=0.05,
        soft_max=10.0,
    )


def frame_count():
    return bpy.props.IntProperty(
        name="Frames",
        description="Shape Only: how many frames to add",
        default=1,
        min=1,
        soft_max=240,
    )


def around_frame(name, side):
    return bpy.props.IntProperty(
        name=name,
        description=f"Around Frame: frames shown and edited {side} the current frame",
        default=10,
        min=0,
        soft_max=100,
        update=redraw_views,
    )


# ---- the Empty Size

def display_size(scale):
    """The Empty Size as an empty's own display size: it is drawn at its scale, so the scale is divided out and every
    Space Switch empty is the same size on screen."""
    largest = max(map(abs, scale)) or 1.0
    return user_settings().empty_size / largest


def space_switch_links():
    for scene in bpy.data.scenes:
        yield from scene.motion_brush.space_switch_links


def resize_empties(settings, context):
    """Empty Size changed: every Space Switch empty follows, in every scene."""
    for link in space_switch_links():
        if not link.empty:
            continue
        shown = link.target if link.kind == 'IK' else link.empty  # IK: the pole (the link's empty is the armature)
        shown.empty_display_size = display_size(shown.matrix_world.to_scale())
    redraw_views(settings, context)


# ---- user settings (preferences)

class MotionBrushPreferences(StrokeSettings, bpy.types.AddonPreferences):
    bl_idname = __package__

    # per brush
    sizes: per_brush(bpy.props.IntVectorProperty, lambda _: DEFAULT_SIZE, min=1)
    strengths: per_brush(bpy.props.FloatVectorProperty, lambda b: DEFAULT_STRENGTH.get(b, 0.5), min=0.0, max=1.0)
    size: bpy.props.IntProperty(
        name="Size",
        description="Brush radius (per brush)",
        min=1,
        soft_max=500,
        subtype='PIXEL',
        **current_brush_slot("sizes"),
    )
    strength: bpy.props.FloatProperty(
        name="Strength",
        description="Brush strength (per brush)",
        min=0.0,
        max=1.0,
        subtype='FACTOR',
        **current_brush_slot("strengths"),
    )
    falloffs: per_brush(bpy.props.IntVectorProperty, lambda _: 0)
    falloff: falloff_property(current_brush_slot("falloffs"))
    use_pressure_sizes: per_brush(bpy.props.BoolVectorProperty, lambda _: False)
    use_pressure_strengths: per_brush(bpy.props.BoolVectorProperty, lambda b: b not in NO_STRENGTH_PRESSURE)
    use_pressure_size: bpy.props.BoolProperty(
        name="Size Pressure",
        description="Pen pressure scales the size (per brush)",
        **current_brush_slot("use_pressure_sizes"),
    )
    use_pressure_strength: bpy.props.BoolProperty(
        name="Strength Pressure",
        description=(
            "Pen pressure scales the strength (per brush; off for Grab, Slide Grab, Twist, "
            "as Blender's Grab / Thumb / Pose)"
        ),
        **current_brush_slot("use_pressure_strengths"),
    )

    # colors (display values) laid out so the layers don't blend. Default theme: viewport 0.239, grid 0.329 ->
    # the path is a muted blue-gray, masked keys neutral 0.45, editable keys / segments 1.0
    path_before: color(
        "Path Before",
        "Color of the path before the current frame",
        (0.26, 0.34, 0.46),
        update=redraw_views,
    )
    path_after: color(
        "Path After",
        "Color of the path after the current frame",
        (0.34, 0.44, 0.58),
        update=redraw_views,
    )
    mask_editable: color("Editable", "Color of the keys and path segments a mask leaves editable", (1.0, 1.0, 1.0))
    mask_masked: color("Masked", "Color of the keys a mask protects", (0.45, 0.45, 0.45))
    cycle_seam: color("Cycle Seam", "Color of the Cycle's Start and End keys", (0.9, 0.25, 0.9), update=redraw_views)

    show_path: bpy.props.BoolProperty(
        name="Show Path",
        description="Draw the selected objects' / bones' paths, whichever tool is active",
        default=False,
        update=redraw_views,
    )

    # optional features
    space_switch: bpy.props.BoolProperty(
        name="Space Switch",
        description=(
            "Add the Space Switch brushes (Aim, World Location, World Transform, FK, IK, Select Empties): "
            "edit a rotation by moving an aim point, a location or the whole transform by editing a "
            "world-space empty (empties can go under one another: FK, IK), then bake it back"
        ),
        default=False,
    )
    graph_brushes: bpy.props.BoolProperty(
        name="Graph Editor Brushes (experimental)",
        description=(
            "Add brushes for F-Curve values to the Graph Editor: a Motion Brush tab in its sidebar and a key "
            "that switches brushing on"
        ),
        default=False,
        update=lambda self, _context: leave_brush_mode(self),
    )

    # how the brushes work
    auto_smooth: bpy.props.FloatProperty(
        name="Auto-Smooth",
        description="Smoothing after each dab (Relax for slide brushes)",
        default=0.0,
        min=0.0,
        max=1.0,
        subtype='FACTOR',
    )
    use_pressure_auto_smooth: bpy.props.BoolProperty(
        name="Auto-Smooth Pressure",
        description="Pen pressure scales Auto-Smooth",
        default=False,
    )
    keep_mask_ends: bpy.props.BoolProperty(
        name="Keep Ends",
        description=(
            "With Use Mask: the first and last key of each run of editable keys stay where they are "
            "(no brush moves or deletes them); Complex can still split next to them"
        ),
        default=True,
    )
    mask_mode: choice("Mask Mode", "How the Mask brush picks keys", MASK_MODES, 'BRUSH')
    extreme_snap: choice(
        "Snap To",
        "Extremes the Extreme mask mode snaps to (path ends always count)",
        EXTREME_SNAPS,
        'BOTH',
    )
    extreme_prominence: bpy.props.FloatProperty(
        name="Speed Prominence",
        description=(
            "A speed minimum counts if the speed on both sides rises by this fraction "
            "(filters jitter on dense keys)"
        ),
        default=0.3,
        min=0.0,
        soft_max=2.0,
    )
    extreme_angle: bpy.props.FloatProperty(
        name="Turn Angle",
        description="A direction extreme turns more than this",
        subtype='ANGLE',
        default=math.radians(45.0),
        min=math.radians(5.0),
        max=math.radians(175.0),
    )
    extreme_window: bpy.props.IntProperty(
        name="Window",
        description="Keys on each side used to measure the turn (larger = less sensitive to jitter)",
        default=2,
        min=1,
        soft_max=10,
    )
    twist_pivot: choice("Pivot", "What the keys turn around", TWIST_PIVOTS, 'AUTO')
    twist_side: choice("Side", "Which keys turn, counted in time from the pivot key", TWIST_SIDES, 'AFTER')
    pinch_target: choice("Target", "The line the keys are gathered onto", PINCH_TARGETS, 'PATH')
    curve_side: choice("Side", "Which keys move onto the drawn curve", CURVE_SIDES, 'BOTH')
    curve_retrace: bpy.props.FloatProperty(
        name="Retrace Distance",
        description=(
            "Moving back to within this many pixels of the curve you already drew erases the curve back to "
            "there. 0 = never erase: the curve may cross itself, and then keys near a crossing can land on "
            "either part"
        ),
        default=8.0,
        min=0.0,
        subtype='PIXEL',
        unit='NONE',
    )
    line_side: choice("Side", "Which keys move onto the line", LINE_SIDES, 'RIGHT')
    empty_size: bpy.props.FloatProperty(
        name="Empty Size",
        description=(
            "Size of the empties of all the Space Switches (Aim, World Location, World Transform, FK): they "
            "all change together. Mouse wheel while dragging a Space Switch (Preferences > Keymap)"
        ),
        default=0.2,
        min=0.01,
        soft_max=5.0,
        unit='LENGTH',
        update=resize_empties,
    )
    select_empties_shape: choice("Shape", "The shape Select Empties selects with", SELECT_SHAPES, 'LASSO')
    world_location_placement: choice("Placement", "Where World Location puts its empty", PLACEMENTS, 'OFFSET')
    world_transform_placement: choice("Placement", "Where World Transform puts its empty", PLACEMENTS, 'SAME_PLACE')
    nudge_direction: choice("Direction", "Which way in time the keys are pushed", NUDGE_DIRECTIONS, 'STROKE')
    extend_affect: choice("Affect", "Which paths get new keys", EXTEND_AFFECT, 'UNDER')

    # timing of the drawn brushes, one set per brush; Shape Only, 1 frame by default (like a smear)
    extend_timing: timing()
    extend_time_scale: time_scale()
    extend_frames: frame_count()
    overshoot_timing: timing()
    overshoot_time_scale: time_scale()
    overshoot_frames: frame_count()

    graph: bpy.props.PointerProperty(type=MotionBrushGraphSettings)  # the Graph Editor brushes

    def draw(self, _context):
        col = self.layout.column()
        for name in ("space_switch", "graph_brushes", "path_before", "path_after", "mask_editable", "mask_masked",
                     "cycle_seam"):
            col.prop(self, name)


def marking_dirty(update):
    def changed(settings, context):
        context.preferences.is_dirty = True
        if update:
            update(settings, context)
    return changed


def declarations(cls):
    """What cls and the classes it mixes in annotate: the bpy.props declarations among them."""
    for base in cls.__mro__:
        yield from inspect.get_annotations(base).values()


def is_setting(declared):
    """A bpy.props value (a pointer to a settings group is not one: its own properties are)."""
    function = getattr(declared, "function", None)
    return function not in (None, bpy.props.PointerProperty)


def settings_of(classes):
    """The classes' settings, each once (a mixed-in declaration is met once per class)."""
    declared = itertools.chain.from_iterable(map(declarations, classes))
    unique = {id(prop): prop for prop in filter(is_setting, declared)}
    return unique.values()


def remember_changes(*classes):
    """Blender saves the preferences only when they are marked changed, which a change by a key or an operator does
    not do: every setting of these classes marks it (on top of its own update)."""
    for prop in settings_of(classes):
        prop.keywords["update"] = marking_dirty(prop.keywords.get("update"))


remember_changes(MotionBrushPreferences, MotionBrushGraphSettings)


# ---- file settings (Scene)

class MotionBrushSpaceSwitchLink(bpy.types.PropertyGroup):
    """An aim that is not baked back yet: its empty and the object whose constraints target it."""
    empty: bpy.props.PointerProperty(type=bpy.types.Object)
    target: bpy.props.PointerProperty(type=bpy.types.Object)
    kind: bpy.props.StringProperty()  # the brush that made it (space_switch/kinds.py); empty: guessed from constraints


class MotionBrushFileSettings(bpy.types.PropertyGroup):
    space_switch_links: bpy.props.CollectionProperty(type=MotionBrushSpaceSwitchLink)

    path_range: bpy.props.EnumProperty(
        name="Path Range",
        description="Which part of the paths is drawn and edited",
        items=PATH_RANGES,
        default='ALL',
        update=redraw_views,
    )
    range_before: around_frame("Before", "before")
    range_after: around_frame("After", "after")

    mirror_mode: bpy.props.EnumProperty(
        name="Mirror",
        description="Whether editing one half of the range also edits the other",
        items=MIRROR_MODES,
        default='OFF',
        update=redraw_views,
    )
    # the checkbox for mirror_mode: stores nothing of its own
    mirror_half: bpy.props.BoolProperty(
        name="Mirror Half",
        description=(
            "Location keys: mirrored over time inside Start / End, frame f <-> f + half the range "
            "(Cycle does not need to be on)"
        ),
        get=lambda s: s.mirror_mode == 'HALF_OFFSET',
        set=lambda s, on: setattr(s, "mirror_mode", 'HALF_OFFSET' if on else 'OFF'),
    )
    mirror_axes: bpy.props.BoolVectorProperty(
        name="Mirror Axes",
        description="Reflect across these planes of the armature / parent space (none: time only)",
        size=3,
        default=(True, False, False),
        update=redraw_views,
    )
    mirror_pivot: bpy.props.EnumProperty(
        name="Pivot",
        description="Where Symmetrize puts the mirror planes (the axes above give their directions)",
        items=MIRROR_PIVOTS,
        default='ORIGIN',
        update=redraw_views,
    )

    cycle_on: bpy.props.BoolProperty(
        name="Cycle",
        description=(
            "Start and End are one pose (the loop's seam): the keys from Start to End are a loop "
            "(Mirror Half uses the same Start / End without it)"
        ),
        default=False,
        update=redraw_views,
    )
    cycle_start: bpy.props.IntProperty(
        name="Start",
        description="Cycle: first frame (the same pose as End)",
        default=1,
        update=redraw_views,
    )
    cycle_end: bpy.props.IntProperty(
        name="End",
        description="Cycle: last frame (the same pose as Start)",
        default=25,
        update=redraw_views,
    )
    cycle_use_scene_range: bpy.props.BoolProperty(
        name="Scene Range",
        description="Cycle = the scene's Start / End",
        default=False,
        update=redraw_views,
    )

    use_mask: bpy.props.BoolProperty(
        name="Use Mask",
        description="Brushes only edit selected keys (keyframe selection); unselected keys are protected",
        default=False,
    )
    mask_invert: bpy.props.BoolProperty(
        name="Invert Mask",
        description="Protect the selected keys instead (sculpt-style: selected = masked)",
        default=False,
    )


# ---- session settings (WindowManager)

class MotionBrushSessionSettings(bpy.types.PropertyGroup):
    brush: bpy.props.EnumProperty(name="Brush", items=BRUSHES, default='GRAB')


def stroke_kind():
    """The brush a stroke runs: Select Empties by its shape and Mask in Box / Extreme mode are internal gestures
    ('SELECT_BOX', 'MASK_BOX'...) that are not in BRUSHES."""
    brush, user = session_settings().brush, user_settings()
    if brush in ONLY_WITH_SPACE_SWITCH and not user.space_switch:
        return 'GRAB'  # switched off in the preferences while chosen
    if brush == 'SELECT_EMPTIES' and user.select_empties_shape != 'CIRCLE':
        return f"SELECT_{user.select_empties_shape}"
    if brush == 'MASK' and user.mask_mode != 'BRUSH':
        return f"MASK_{user.mask_mode}"
    return brush


def brush_uses(setting):
    """Does the current brush (and its mode) use this setting? Unused settings are hidden, not greyed out."""
    brush = stroke_kind()
    match setting:
        case 'SIZE':
            return brush not in WITHOUT_SIZE
        case 'STRENGTH':
            return brush not in WITHOUT_STRENGTH
        case 'FALLOFF':
            if brush == 'EXTEND':
                return user_settings().extend_affect == 'FALLOFF'
            return brush in WITH_FALLOFF
        case 'AUTO_SMOOTH':
            return brush in AUTO_SMOOTH
    raise KeyError(setting)


# (class, owner of the pointer) -- the preferences class has no pointer
PROPERTY_CLASSES = ((MotionBrushPreferences, None), (MotionBrushSpaceSwitchLink, None),
                    (MotionBrushFileSettings, bpy.types.Scene),
                    (MotionBrushSessionSettings, bpy.types.WindowManager))
