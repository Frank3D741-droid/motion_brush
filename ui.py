"""Panels, header, toolbar tool."""
import os
from typing import ClassVar

import bpy
import bpy.utils.previews

from .brush_grid import draw_grid, load_pictures
from .constants import (
    BRUSHES,
    ICON_DIR,
    MODE_ICONS,
    NEW_KEY_BRUSHES,
    ONLY_WITH_SPACE_SWITCH,
    PLACEMENT,
    SNAP_KINDS,
    SPACE_BRUSHES,
    timing_prop,
)
from .hotkeys import draw_key_row
from .key_path import Mirror
from .keymap import KEYMAP, hotkey_rows, kmi_label, tool_keymap_name
from .operators import (
    MOTION_BRUSH_OT_cycle_range,
    MOTION_BRUSH_OT_hover,
    MOTION_BRUSH_OT_mask,
    MOTION_BRUSH_OT_set,
    MOTION_BRUSH_OT_symmetrize,
)
from .properties import (
    brush_uses,
    file_settings,
    session_settings,
    stroke_kind,
    user_settings,
)
from .space_switch.bake_back import MOTION_BRUSH_OT_space_switch_bake_back
from .space_switch.ik import chain_empties
from .space_switch.remove import (
    MOTION_BRUSH_OT_space_switch_remove,
    MOTION_BRUSH_OT_space_switch_remove_selected,
)

_icons = {}  # "brush": the previews collection of the brush pictures, while registered

# brush -> the setting shown as a row of buttons, one per choice
BUTTON_ROW_OPTIONS = {
    'LINE_PROJECT': "line_side",
    'SLIDE_NUDGE': "nudge_direction",
    'PINCH': "pinch_target",
    'CURVE_PROJECT': "curve_side",
    'SELECT_EMPTIES': "select_empties_shape",
    **PLACEMENT,
}


def load_icons():
    _icons["brush"] = load_pictures(b[0] for b in BRUSHES)


def unload_icons():
    bpy.utils.previews.remove(_icons.pop("brush"))


# ---- pieces used in several places

def button_row(layout, name):
    layout.row(align=True).prop(user_settings(), name, expand=True)


def with_pressure_toggle(layout, name):
    row = layout.row(align=True)
    row.prop(user_settings(), name)
    row.prop(user_settings(), f"use_pressure_{name}", text="", icon='STYLUS_PRESSURE')


def draw_twist(layout, **pivot_options):
    layout.prop(user_settings(), "twist_pivot", **pivot_options)
    if user_settings().twist_pivot == 'AUTO':  # the Side only matters with a key pivot
        button_row(layout, "twist_side")


# ---- Settings: the sidebar panel and the header popover

def draw_path_range(layout):
    settings = file_settings()
    col = layout.column(align=True)
    row = col.row(align=True)
    row.label(text="Path Range")
    row.prop(settings, "path_range", expand=True)
    if settings.path_range == 'AROUND':
        row = col.row(align=True)
        row.prop(settings, "range_before")
        row.prop(settings, "range_after")


def draw_cycle_range(context, col):
    """Start / End of the Cycle: the numbers and a small button to take them from two selected keys, or the scene's
    Start / End (read only) while it follows the scene; then the follow-the-scene toggle."""
    settings, row = file_settings(), col.row(align=True)
    if settings.cycle_use_scene_range:
        sub = row.row(align=True)
        sub.enabled = False
        sub.prop(context.scene, "frame_start", text="Start")
        sub.prop(context.scene, "frame_end", text="End")
    else:
        row.prop(settings, "cycle_start")
        row.prop(settings, "cycle_end")
        row.operator(MOTION_BRUSH_OT_cycle_range.bl_idname, text="", icon='EYEDROPPER')
    row.prop(settings, "cycle_use_scene_range", text="", icon='TIME')


def draw_cycle(context, layout):
    settings = file_settings()
    col = layout.column(align=True)
    col.prop(settings, "cycle_on")
    if settings.cycle_on or settings.mirror_mode == 'HALF_OFFSET':  # Mirror Half uses the Cycle's Start / End
        draw_cycle_range(context, col)


def draw_mirror(layout):
    settings = file_settings()
    col = layout.column(align=True)
    col.prop(settings, "mirror_half")
    if settings.mirror_mode != 'HALF_OFFSET':
        return
    row = col.row(align=True)
    for i, axis in enumerate("XYZ"):
        row.prop(settings, "mirror_axes", index=i, text=axis, toggle=True)
    col.prop(settings, "mirror_pivot")
    if not Mirror.from_settings().whole_frames():
        col.label(text="Mirror Half needs an even length (End - Start): no pairs", icon='ERROR')
    row = col.row(align=True)
    for direction, text in (('FORWARD', "Symmetrize →"), ('BACKWARD', "← Symmetrize")):
        row.operator(MOTION_BRUSH_OT_symmetrize.bl_idname, text=text).direction = direction


def draw_mask(layout):
    col = layout.column(align=True)
    row = col.row(align=True)
    row.prop(file_settings(), "use_mask")
    row.prop(file_settings(), "mask_invert", text="", icon='ARROW_LEFTRIGHT')
    if file_settings().use_mask:
        col.prop(user_settings(), "keep_mask_ends")
    row = col.row(align=True)
    for action, text in (('ALL', "Select All"), ('NONE', "Clear"), ('INVERT', "Invert")):
        row.operator(MOTION_BRUSH_OT_mask.bl_idname, text=text).action = action
    if session_settings().brush == 'MASK':
        button_row(col, "mask_mode")


def draw_extreme(layout):
    col = layout.column(align=True)
    col.prop(user_settings(), "extreme_snap")
    kinds = SNAP_KINDS[user_settings().extreme_snap]
    if 'SPEED' in kinds:
        col.prop(user_settings(), "extreme_prominence")
    if 'DIRECTION' in kinds:
        col.prop(user_settings(), "extreme_angle")
        col.prop(user_settings(), "extreme_window")


def draw_stabilize(layout):
    col = layout.column(align=True)
    col.prop(user_settings(), "use_stabilize")
    if user_settings().use_stabilize:
        col.prop(user_settings(), "stabilize_radius")
        col.prop(user_settings(), "stabilize_factor")


def draw_brush_options(layout, brush):
    """The choices that belong to one brush."""
    if brush == 'TWIST':
        draw_twist(layout)
    if brush in BUTTON_ROW_OPTIONS:
        button_row(layout, BUTTON_ROW_OPTIONS[brush])
    if brush in SPACE_BRUSHES:
        layout.prop(user_settings(), "empty_size")
    if brush == 'CURVE_PROJECT':
        layout.prop(user_settings(), "curve_retrace")


def draw_new_keys(layout, brush):
    """Affect and Timing of the brushes that draw new keys."""
    col = layout.column()
    if brush == 'EXTEND':
        col.prop(user_settings(), "extend_affect")
    col.prop(user_settings(), timing_prop(brush, "timing"))
    timing = getattr(user_settings(), timing_prop(brush, "timing"))
    if timing == 'HAND':
        col.prop(user_settings(), timing_prop(brush, "time_scale"))
    elif timing == 'SHAPE':
        col.prop(user_settings(), timing_prop(brush, "frames"))


def draw_options(context, layout, with_falloff=True):
    """Only what the brush uses. The sidebar shows Falloff under Size / Strength in the Brush panel, the header
    popover has no room there: with_falloff."""
    brush = session_settings().brush
    if with_falloff and brush_uses('FALLOFF'):
        layout.prop(user_settings(), "falloff")
    draw_path_range(layout)
    draw_cycle(context, layout)
    draw_mirror(layout)
    draw_mask(layout)
    if stroke_kind() == 'MASK_EXTREME':
        draw_extreme(layout)
    draw_stabilize(layout)
    if brush_uses('AUTO_SMOOTH'):
        with_pressure_toggle(layout, "auto_smooth")
    draw_brush_options(layout, brush)
    if brush in NEW_KEY_BRUSHES:
        draw_new_keys(layout, brush)


# ---- Brush: the grid, Size / Strength / Falloff, the Space Switches

def link_text(link):
    if link.kind == 'IK':
        names = " → ".join(empty.name for empty in chain_empties(link))
        return f"IK: {names}"
    under = f"  (under {link.empty.parent.name})" if link.empty.parent else ""
    return f"{link.target.name} ← {link.empty.name}{under}"


def draw_space_switch_links(context, layout):
    """Bake Back and what is still aimed, while any aim is not baked back."""
    links = file_settings().space_switch_links
    shown = [(i, link) for i, link in enumerate(links) if link.empty and link.target]
    if not shown:
        return
    row = layout.row(align=True)
    row.operator(MOTION_BRUSH_OT_space_switch_bake_back.bl_idname, icon='REC')
    row.operator(MOTION_BRUSH_OT_space_switch_remove_selected.bl_idname, icon='X')
    if context.region.type == 'TOOL_HEADER':
        return
    col = layout.column(align=True)
    for i, link in shown:
        row = col.row(align=True)
        row.label(text=link_text(link))
        row.operator(MOTION_BRUSH_OT_space_switch_remove.bl_idname, text="", icon='X').index = i


def visible_brushes():
    """The brushes the grid shows: the Space Switch ones (and Select Empties) only while that preference is on."""
    if user_settings().space_switch:
        return list(BRUSHES)
    always_shown = [b for b in BRUSHES if b[0] not in ONLY_WITH_SPACE_SWITCH]
    return always_shown


def draw_brush(context, layout):
    """Brush pictures (sidebar tabs: 4 per row, each above its button; not in the tool header, where they are too
    small to read) + Size / Strength / Falloff."""
    in_header = context.region.type == 'TOOL_HEADER'
    if not in_header:
        draw_grid(layout, visible_brushes(), _icons["brush"],
                  MOTION_BRUSH_OT_set.bl_idname, session_settings().brush)
    draw_space_switch_links(context, layout)
    for name, setting in (("size", 'SIZE'), ("strength", 'STRENGTH')):
        if brush_uses(setting):
            with_pressure_toggle(layout, name)
    if not in_header and brush_uses('FALLOFF'):
        layout.prop(user_settings(), "falloff")


# ---- tool header

def draw_header_option(layout, brush):
    """The one choice of the brush that fits in the tool header."""
    if brush in NEW_KEY_BRUSHES:
        layout.prop(user_settings(), timing_prop(brush, "timing"), text="")
    elif brush == 'MASK':
        button_row(layout, "mask_mode")
    elif brush == 'TWIST':
        draw_twist(layout, text="")
    else:
        if brush in BUTTON_ROW_OPTIONS:
            button_row(layout, BUTTON_ROW_OPTIONS[brush])
        if brush in SPACE_BRUSHES:
            layout.prop(user_settings(), "empty_size")


def draw_settings(context, layout, tool):
    draw_brush(context, layout)
    if context.region.type == 'TOOL_HEADER':
        draw_header_option(layout, session_settings().brush)
        layout.popover(MOTION_BRUSH_PT_options.__name__, text="Brush Options")


# ---- Hotkeys

def draw_hotkey_titles(layout):
    split = layout.row().split(factor=0.75)
    row = split.row()
    row.label(text="Operator", icon='BLANK1')
    row.label(text="Group", icon='BLANK1')
    split.row().label(text="Key Combo")
    layout.separator()


def draw_mode_keys(layout, keymap, mode, compact):
    items = (kmi for kmi in keymap.keymap_items if kmi.idname != MOTION_BRUSH_OT_hover.bl_idname)  # hover: internal
    group_name = "" if compact else mode.title()
    for group in hotkey_rows(items, user_settings().space_switch):
        for kmi in group:
            draw_key_row(layout, keymap, kmi, kmi_label(kmi), group_name, MODE_ICONS[mode])
        layout.separator()


def draw_hotkeys(context, layout):
    """The tool's user key map items (safe to edit): active toggle, name, mode, key combo, restore if modified.
    keyconfigs.update() runs once in register(), not here: re-merging on every redraw would rebuild the items the
    panel's buttons point at."""
    keymaps = context.window_manager.keyconfigs.user.keymaps
    compact = context.region.width < 600
    if not compact:
        draw_hotkey_titles(layout)
    for mode in ('OBJECT', 'POSE'):
        keymap = keymaps.get(tool_keymap_name(mode))
        if not keymap:
            layout.label(text=f"{mode.title()}: keymap missing (re-run the script)", icon='ERROR')
            continue
        draw_mode_keys(layout, keymap, mode, compact)
        layout.separator(factor=2.0)


# ---- panels: header popover, and the sidebar tab (CloudRig-style: Brush / Settings / Hotkeys)

class MOTION_BRUSH_PT_options(bpy.types.Panel):
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'HEADER'
    bl_label = "Brush Options"

    def draw(self, context):
        draw_options(context, self.layout)


class SidebarPanel:
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "Motion Brush"


class MOTION_BRUSH_PT_brush(SidebarPanel, bpy.types.Panel):
    bl_label = "Brush"

    def draw(self, context):
        self.layout.prop(user_settings(), "show_path", toggle=True)
        draw_brush(context, self.layout)


class MOTION_BRUSH_PT_settings(SidebarPanel, bpy.types.Panel):
    bl_label = "Settings"

    def draw(self, context):
        draw_options(context, self.layout, with_falloff=False)


class MOTION_BRUSH_PT_hotkeys(SidebarPanel, bpy.types.Panel):
    bl_label = "Hotkeys"
    bl_options: ClassVar = {'DEFAULT_CLOSED'}

    def draw(self, context):
        draw_hotkeys(context, self.layout)


# ---- toolbar tool

def make_tool(mode):
    attributes = {
        "bl_space_type": 'VIEW_3D',
        "bl_context_mode": mode,
        "bl_idname": f"motion_brush.{mode.lower()}",
        "bl_label": "Motion Brush",
        "bl_description": "Edit location keys by brushing their motion paths in the viewport. Keys are listed in the "
                          "Hotkeys panel of the Motion Brush sidebar tab",
        "bl_icon": os.path.join(ICON_DIR, "01_GRAB"),
        "bl_keymap": KEYMAP,
        "draw_settings": draw_settings,
    }
    class_name = f"MOTION_BRUSH_TL_{mode.lower()}"
    return type(class_name, (bpy.types.WorkSpaceTool,), attributes)


TOOLS = [make_tool('OBJECT'), make_tool('POSE')]
