"""The Graph Editor sidebar: Brush, Settings and Hotkeys."""
from typing import ClassVar

import bpy
import bpy.utils.previews

from ..brush_grid import draw_grid, load_pictures
from ..hotkeys import draw_key_row
from .brushes import NO_STRENGTH, SIDED, SIZELESS
from .keymap import key_label, user_keys
from .mode import STATE, MOTION_BRUSH_OT_graph_mode, redraw_graph_editors
from .settings import settings, switched_on
from .table import BRUSH_INDEX, BRUSHES, INVERSE

SHARED_PICTURE = {'Y_SNAP': 'CURVE_PROJECT'}  # the same gesture in the 3D view
_pictures = {}  # "brush": the previews collection, while registered

DYNAMIC_PROPERTIES = {
    'BACK': ("back_overshoot",),
    'BOUNCE': (),
    'ELASTIC': ("elastic_amplitude", "elastic_period"),
}


def load_icons():
    _pictures["brush"] = load_pictures((b[0] for b in BRUSHES), SHARED_PICTURE)


def unload_icons():
    bpy.utils.previews.remove(_pictures.pop("brush"))


def brush_name(brush):
    return BRUSHES[BRUSH_INDEX[brush]][1]


class MOTION_BRUSH_OT_graph_set_brush(bpy.types.Operator):
    """Make this the current brush"""
    bl_idname = "motion_brush.graph_set_brush"
    bl_label = "Set Brush"
    bl_options: ClassVar = {'INTERNAL'}

    brush: bpy.props.EnumProperty(items=BRUSHES)

    @classmethod
    def description(cls, _context, properties):
        return BRUSHES[BRUSH_INDEX[properties.brush]][2]  # what this brush does, not what the button does

    def execute(self, context):
        settings().brush = self.brush
        redraw_graph_editors(context)
        return {'FINISHED'}


# ---- the Settings panel

def ease_properties(s):
    if s.ease_type == 'S_CURVE':
        return ("ease_type", "ease_sharpness")
    if s.ease_type == 'POWER':
        return ("ease_type", "ease_direction", "ease_power")
    return ("ease_type", "ease_direction")


def brush_properties(s):
    """(brush, the settings that are only its own), in the order shown."""
    dynamic = ("dynamic_type", "dynamic_direction", *DYNAMIC_PROPERTIES[s.dynamic_type])
    return (
        ('DRAW', ("draw_direction",)),
        ('SMOOTH', ("filter_width", "sigma")),
        ('RANDOMIZE', ("noise_width",)),
        ('EASE', ease_properties(s)),
        ('DYNAMIC', dynamic),
    )


def draw_brush_settings(layout, s):
    """Only what the current brush and its Shift opposite use, under the brush it belongs to."""
    used = {s.brush, INVERSE[s.brush]}
    for brush, names in brush_properties(s):
        if brush not in used:
            continue
        col = layout.column(align=True)
        col.label(text=brush_name(brush))
        for name in names:
            col.prop(s, name, expand=name == "draw_direction")


def draw_side(layout, s):
    col = layout.column(align=True)
    col.label(text=brush_name(s.brush) + " Side (V)")
    col.row(align=True).prop(s, "line_side", expand=True)


def draw_stabilize(layout, s):
    col = layout.column(align=True)
    col.prop(s, "use_stabilize")
    if s.use_stabilize:
        col.prop(s, "stabilize_radius")
        col.prop(s, "stabilize_factor", slider=True)


# ---- panels

class GraphSidebarPanel:
    bl_space_type, bl_region_type, bl_category = 'GRAPH_EDITOR', 'UI', "Motion Brush"

    @classmethod
    def poll(cls, _context):
        return switched_on()


class MOTION_BRUSH_PT_graph_brush(GraphSidebarPanel, bpy.types.Panel):
    bl_label = "Brush"

    def draw(self, _context):
        s, col = settings(), self.layout.column()
        col.operator(MOTION_BRUSH_OT_graph_mode.bl_idname, depress=STATE.running)
        draw_grid(col, BRUSHES, _pictures["brush"], MOTION_BRUSH_OT_graph_set_brush.bl_idname, s.brush)
        if s.brush not in SIZELESS:
            col.prop(s, "size")
        if s.brush not in NO_STRENGTH:
            col.prop(s, "strength", slider=True)
        col.prop(s, "falloff")


class MOTION_BRUSH_PT_graph_settings(GraphSidebarPanel, bpy.types.Panel):
    bl_label = "Settings"

    def draw(self, _context):
        s = settings()
        draw_brush_settings(self.layout, s)
        if s.brush in SIDED:
            draw_side(self.layout, s)
        draw_stabilize(self.layout, s)


class MOTION_BRUSH_PT_graph_hotkeys(GraphSidebarPanel, bpy.types.Panel):
    bl_label = "Hotkeys"
    bl_options: ClassVar = {'DEFAULT_CLOSED'}

    def draw(self, _context):
        keymap, groups = user_keys()
        for group in groups:
            for kmi in group:
                draw_key_row(self.layout, keymap, kmi, key_label(kmi))
            self.layout.separator()
