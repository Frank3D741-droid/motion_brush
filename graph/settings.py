"""The Graph Editor brushes' settings: in the add-on preferences; the current brush in the window manager."""
import bpy

from ..falloff import falloff_property
from ..stroke_settings import StrokeSettings
from .table import (
    BRUSH_INDEX,
    BRUSH_NUMBERS,
    BRUSHES,
    DRAW_DIRECTIONS,
    DYNAMIC_TYPES,
    EASE_DIRECTIONS,
    EASE_TYPES,
    LINE_SIDES,
)

ADDON = __package__.rpartition(".")[0]


def settings():
    return bpy.context.preferences.addons[ADDON].preferences.graph


def switched_on():
    """The Graph Editor brushes are off until the preferences turn them on."""
    return bpy.context.preferences.addons[ADDON].preferences.graph_brushes


def cycle_setting(name, items):
    """Set the choice setting `name` to the item after the current one."""
    choices = [item[0] for item in items]
    following = choices.index(getattr(settings(), name)) + 1
    setattr(settings(), name, choices[following % len(choices)])


def current_brush_slot(vector):
    """get / set of the current brush's entry in the per-brush vector named `vector` (so the panel and F / Shift+F
    act on the current brush), as Motion Brush."""
    def get_value(owner):
        return getattr(owner, vector)[BRUSH_INDEX[owner.brush]]

    def set_value(owner, value):
        getattr(owner, vector)[BRUSH_INDEX[owner.brush]] = value

    return {"get": get_value, "set": set_value}


def get_brush(_owner):
    return BRUSH_NUMBERS[bpy.context.window_manager.motion_brush_graph_brush]


def set_brush(_owner, number):
    brush = next(ident for ident, n in BRUSH_NUMBERS.items() if n == number)
    bpy.context.window_manager.motion_brush_graph_brush = brush


class MotionBrushGraphSettings(StrokeSettings, bpy.types.PropertyGroup):
    """The same in every .blend. Size / Strength / Falloff per brush, as Motion Brush."""
    # stores nothing: the window manager has it, so it is not saved with the preferences
    brush: bpy.props.EnumProperty(
        name="Brush",
        description="The brush a drag runs",
        items=BRUSHES,
        get=get_brush,
        set=set_brush,
    )

    # ---- per brush
    sizes: bpy.props.IntVectorProperty(size=len(BRUSHES), default=[60] * len(BRUSHES), options={'HIDDEN'})
    strengths: bpy.props.FloatVectorProperty(size=len(BRUSHES), default=[0.5] * len(BRUSHES), options={'HIDDEN'})
    size: bpy.props.IntProperty(
        name="Size",
        description="Brush radius (per brush)",
        min=5,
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
    falloffs: bpy.props.IntVectorProperty(size=len(BRUSHES), default=[0] * len(BRUSHES), options={'HIDDEN'})
    falloff: falloff_property(current_brush_slot("falloffs"))

    # ---- Smooth, Randomize, Draw
    filter_width: bpy.props.IntProperty(
        name="Filter Width",
        description="Smooth: how far to each side (frames) the curve is averaged, as Smooth (Gaussian)",
        default=6,
        min=1,
        max=64,
    )
    sigma: bpy.props.FloatProperty(
        name="Sigma",
        description="Smooth: the shape of the Gaussian, lower is sharper, as Smooth (Gaussian)",
        default=0.33,
        min=0.001,
    )
    noise_width: bpy.props.FloatProperty(
        name="Noise Width",
        description=(
            "Randomize: how wide one bump is (frames), as the Noise modifier's Scale; "
            "small = neighboring keys move apart, large = they move together"
        ),
        default=1.0,
        min=0.01,
        soft_max=50.0,
    )
    draw_direction: bpy.props.EnumProperty(
        name="Direction",
        description="Draw: whether the keys are raised or lowered (Brush Option key)",
        items=DRAW_DIRECTIONS,
        default='UP',
    )

    # ---- Ease, Dynamic
    ease_sharpness: bpy.props.FloatProperty(  # as Blender's Ease (graph_slider_ops.cc); Curve Bend is the gesture
        name="Sharpness",
        description="Ease: higher values make the change more abrupt",
        default=2.0,
        min=0.001,
        soft_min=0.01,
        soft_max=16.0,
    )
    ease_type: bpy.props.EnumProperty(
        name="Type",
        description="Ease: the curve between the two frames",
        items=EASE_TYPES,
        default='S_CURVE',
    )
    ease_direction: bpy.props.EnumProperty(
        name="Direction",
        description="Ease: which end of the change is slow",
        items=EASE_DIRECTIONS,
        default='IN_OUT',
    )
    ease_power: bpy.props.FloatProperty(
        name="Power",
        description="Ease: 2 = Quad, 3 = Cubic, 4 = Quart, 5 = Quint",
        default=2.0,
        min=1.0,
        soft_max=8.0,
    )
    dynamic_type: bpy.props.EnumProperty(
        name="Type",
        description="Dynamic: the curve between the two frames",
        items=DYNAMIC_TYPES,
        default='BACK',
    )
    dynamic_direction: bpy.props.EnumProperty(
        name="Direction",
        description="Dynamic: which end the overshoot or bounce is at",
        items=EASE_DIRECTIONS,
        default='OUT',
    )
    back_overshoot: bpy.props.FloatProperty(
        name="Overshoot",
        description="Back: how far it goes past the end value (1.70158 is Blender's)",
        default=1.70158,
        min=0.0,
        soft_max=5.0,
    )
    elastic_amplitude: bpy.props.FloatProperty(
        name="Amplitude",
        description="Elastic: 1 = the least swing; more swings wider around the end value",
        default=1.0,
        min=1.0,
        soft_max=4.0,
    )
    elastic_period: bpy.props.FloatProperty(
        name="Period",
        description="Elastic: length of one swing as a share of the span",
        default=0.3,
        min=0.02,
        max=1.0,
    )

    # ---- Y Snap, Line Project
    line_side: bpy.props.EnumProperty(
        name="Side",
        description="Y Snap / Line Project: which keys under the line move (Brush Option key)",
        items=LINE_SIDES,
        default='BOTH',
    )
