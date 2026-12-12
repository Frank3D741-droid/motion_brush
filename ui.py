"""Panels, header, toolbar tool, key map."""
import os

import bpy
import bpy.utils.previews

from .space_switch.bake_back import MOTION_BRUSH_OT_space_switch_bake_back
from .space_switch.remove import MOTION_BRUSH_OT_space_switch_remove, MOTION_BRUSH_OT_space_switch_remove_selected
from .brush_grid import draw_grid, load_pictures
from .hotkeys import draw_key_row
from .constants import BRUSHES, ONLY_WITH_SPACE_SWITCH, PLACEMENT, SPACE_BRUSHES, NEW_KEY_BRUSHES, ICON_DIR, MODE_ICONS, SNAP_KINDS, timing_prop
from .debug_log import MOTION_BRUSH_OT_debug_log, _log
from .key_path import Mirror
from .keymap import KEYMAP, hotkey_rows, kmi_label, tool_keymap_name
from .operators import (
    MOTION_BRUSH_OT_cycle_range,
    MOTION_BRUSH_OT_hover,
    MOTION_BRUSH_OT_mask,
    MOTION_BRUSH_OT_set,
    MOTION_BRUSH_OT_symmetrize)
from .properties import brush_uses, file_settings, session_settings, stroke_kind, user_settings


_icons = {}  # "brush": the previews collection of the brush pictures, while registered


def load_icons():
    _icons["brush"] = load_pictures(b[0] for b in BRUSHES)


def unload_icons():
    bpy.utils.previews.remove(_icons.pop("brush"))


def draw_cycle_range(context, col):
    """Start / End of the Cycle: the numbers and a small button to take them from two selected keys, or the scene's
    Start / End (read only) while it follows the scene; then the follow-the-scene toggle."""
    fs, row = file_settings(), col.row(align=True)
    if fs.cycle_use_scene_range:
        sub = row.row(align=True)
        sub.enabled = False
        sub.prop(context.scene, "frame_start", text="Start")
        sub.prop(context.scene, "frame_end", text="End")
    else:
        row.prop(fs, "cycle_start")
        row.prop(fs, "cycle_end")
        row.operator(MOTION_BRUSH_OT_cycle_range.bl_idname, text="", icon='EYEDROPPER')
    row.prop(fs, "cycle_use_scene_range", text="", icon='TIME')


def draw_options(context, layout, with_falloff=True):
    """Stroke / Auto-Smooth / Extend settings (sidebar inline, header popover); only what the brush uses. The sidebar
    shows Falloff under Size / Strength in the Brush panel, the header popover has no room there: with_falloff."""
    if with_falloff and brush_uses('FALLOFF'):
        layout.prop(user_settings(), "falloff")
    col = layout.column(align=True)
    row = col.row(align=True)
    row.label(text="Path Range")
    row.prop(file_settings(), "path_range", expand=True)
    if file_settings().path_range == 'AROUND':
        row = col.row(align=True)
        row.prop(file_settings(), "range_before")
        row.prop(file_settings(), "range_after")
    col = layout.column(align=True)
    col.prop(file_settings(), "cycle_on")
    if file_settings().cycle_on or file_settings().mirror_mode == 'HALF_OFFSET':  # Mirror Half uses the Cycle's Start / End
        draw_cycle_range(context, col)
    col = layout.column(align=True)
    col.prop(file_settings(), "mirror_half")
    if file_settings().mirror_mode == 'HALF_OFFSET':
        row = col.row(align=True)
        for i, axis in enumerate("XYZ"):
            row.prop(file_settings(), "mirror_axes", index=i, text=axis, toggle=True)
        col.prop(file_settings(), "mirror_pivot")
        if not Mirror.from_settings().whole_frames():
            col.label(text="Mirror Half needs an even length (End - Start): no pairs", icon='ERROR')
        row = col.row(align=True)
        for d, text in (('FORWARD', "Symmetrize →"), ('BACKWARD', "← Symmetrize")):
            row.operator(MOTION_BRUSH_OT_symmetrize.bl_idname, text=text).direction = d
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
        col.row(align=True).prop(user_settings(), "mask_mode", expand=True)
    if stroke_kind() == 'MASK_EXTREME':
        sub = layout.column(align=True)
        sub.prop(user_settings(), "extreme_snap")
        kinds = SNAP_KINDS[user_settings().extreme_snap]
        if 'SPEED' in kinds:
            sub.prop(user_settings(), "extreme_prominence")
        if 'DIRECTION' in kinds:
            sub.prop(user_settings(), "extreme_angle")
            sub.prop(user_settings(), "extreme_window")
    col = layout.column(align=True)
    col.prop(user_settings(), "use_stabilize")
    if user_settings().use_stabilize:
        col.prop(user_settings(), "stabilize_radius")
        col.prop(user_settings(), "stabilize_factor")
    if brush_uses('AUTO_SMOOTH'):
        row = layout.row(align=True)
        row.prop(user_settings(), "auto_smooth")
        row.prop(user_settings(), "use_pressure_auto_smooth", text="", icon='STYLUS_PRESSURE')
    if session_settings().brush == 'TWIST':
        layout.prop(user_settings(), "twist_pivot")
        if user_settings().twist_pivot == 'AUTO':  # the Side only matters with a key pivot
            layout.row(align=True).prop(user_settings(), "twist_side", expand=True)
    if session_settings().brush == 'LINE_PROJECT':
        layout.row(align=True).prop(user_settings(), "line_side", expand=True)
    if session_settings().brush in PLACEMENT:
        layout.row(align=True).prop(user_settings(), PLACEMENT[session_settings().brush], expand=True)
    if session_settings().brush in SPACE_BRUSHES:
        layout.prop(user_settings(), "empty_size")
    if session_settings().brush == 'SELECT_EMPTIES':
        layout.row(align=True).prop(user_settings(), "select_empties_shape", expand=True)
    if session_settings().brush == 'SLIDE_NUDGE':
        layout.row(align=True).prop(user_settings(), "nudge_direction", expand=True)
    if session_settings().brush == 'PINCH':
        layout.row(align=True).prop(user_settings(), "pinch_target", expand=True)
    if session_settings().brush == 'CURVE_PROJECT':
        layout.row(align=True).prop(user_settings(), "curve_side", expand=True)
        layout.prop(user_settings(), "curve_retrace")
    if session_settings().brush in NEW_KEY_BRUSHES:
        col = layout.column()
        if session_settings().brush == 'EXTEND':
            col.prop(user_settings(), "extend_affect")
        b = session_settings().brush
        col.prop(user_settings(), timing_prop(b, "timing"))
        if getattr(user_settings(), timing_prop(b, "timing")) == 'HAND':
            col.prop(user_settings(), timing_prop(b, "time_scale"))
        elif getattr(user_settings(), timing_prop(b, "timing")) == 'SHAPE':
            col.prop(user_settings(), timing_prop(b, "frames"))
    on = "lines" in _log
    if on or user_settings().debug_log:
        layout.separator()
        layout.operator(MOTION_BRUSH_OT_debug_log.bl_idname,
                        text="Stop & Save Debug Log" if on else "Start Debug Log", icon='TEXT', depress=on)


class MOTION_BRUSH_PT_options(bpy.types.Panel):
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'HEADER'
    bl_label = "Brush Options"

    def draw(self, context):
        draw_options(context, self.layout)


def draw_space_switch_links(context, layout):
    """Bake Back and what is still aimed, while any aim is not baked back."""
    links = [x for x in file_settings().space_switch_links if x.empty and x.target]
    if not links:
        return
    row = layout.row(align=True)
    row.operator(MOTION_BRUSH_OT_space_switch_bake_back.bl_idname, icon='REC')
    row.operator(MOTION_BRUSH_OT_space_switch_remove_selected.bl_idname, icon='X')
    if context.region.type != 'TOOL_HEADER':
        col = layout.column(align=True)
        for i, link in enumerate(file_settings().space_switch_links):
            if link in links:
                row = col.row(align=True)
                if link.kind == 'IK':
                    from .space_switch.ik import chain_empties
                    row.label(text="IK: " + " → ".join(e.name for e in chain_empties(link)))
                else:
                    row.label(text=f"{link.target.name} ← {link.empty.name}"
                              + (f"  (under {link.empty.parent.name})" if link.empty.parent else ""))
                row.operator(MOTION_BRUSH_OT_space_switch_remove.bl_idname, text="", icon='X').index = i


def visible_brushes():
    """The brushes the grid shows: the Space Switch ones (and Select Empties) only while that preference is on."""
    return [b for b in BRUSHES if user_settings().space_switch or b[0] not in ONLY_WITH_SPACE_SWITCH]


def draw_brush(context, layout):
    """Brush pictures (sidebar tabs: 4 per row, each above its button; not in the tool header, where they are too
    small to read) + Size / Strength / Falloff."""
    if context.region.type != 'TOOL_HEADER':
        draw_grid(layout, visible_brushes(), _icons["brush"],
                  MOTION_BRUSH_OT_set.bl_idname, session_settings().brush)
    draw_space_switch_links(context, layout)
    for prop in (p for p in ("size", "strength") if brush_uses(p.upper())):
        row = layout.row(align=True)
        row.prop(user_settings(), prop)
        row.prop(user_settings(), f"use_pressure_{prop}", text="", icon='STYLUS_PRESSURE')
    if context.region.type != 'TOOL_HEADER' and brush_uses('FALLOFF'):
        layout.prop(user_settings(), "falloff")


def draw_settings(context, layout, tool):
    draw_brush(context, layout)
    if context.region.type == 'TOOL_HEADER':
        if session_settings().brush in NEW_KEY_BRUSHES:
            layout.prop(user_settings(), timing_prop(session_settings().brush, "timing"), text="")
        elif session_settings().brush == 'MASK':
            layout.row(align=True).prop(user_settings(), "mask_mode", expand=True)
        elif session_settings().brush == 'TWIST':
            layout.prop(user_settings(), "twist_pivot", text="")
            if user_settings().twist_pivot == 'AUTO':
                layout.row(align=True).prop(user_settings(), "twist_side", expand=True)
        elif session_settings().brush == 'LINE_PROJECT':
            layout.row(align=True).prop(user_settings(), "line_side", expand=True)
        elif session_settings().brush == 'SLIDE_NUDGE':
            layout.row(align=True).prop(user_settings(), "nudge_direction", expand=True)
        elif session_settings().brush == 'PINCH':
            layout.row(align=True).prop(user_settings(), "pinch_target", expand=True)
        elif session_settings().brush == 'CURVE_PROJECT':
            layout.row(align=True).prop(user_settings(), "curve_side", expand=True)
        elif session_settings().brush in PLACEMENT:
            layout.row(align=True).prop(user_settings(), PLACEMENT[session_settings().brush], expand=True)
            layout.prop(user_settings(), "empty_size")
        elif session_settings().brush in SPACE_BRUSHES:
            layout.prop(user_settings(), "empty_size")
        elif session_settings().brush == 'SELECT_EMPTIES':
            layout.row(align=True).prop(user_settings(), "select_empties_shape", expand=True)
        layout.popover(MOTION_BRUSH_PT_options.__name__, text="Brush Options")


# --- sidebar tab, CloudRig-style: Brush / Settings / Hotkeys ---

SIDEBAR = "Motion Brush"


def draw_hotkeys(context, layout):
    """The tool's user key map items (safe to edit): active toggle, name, mode, key combo, restore if modified.
    keyconfigs.update() runs once in register(), not here: re-merging on every redraw would rebuild the items the
    panel's buttons point at."""
    kc = context.window_manager.keyconfigs.user
    compact = context.region.width < 600
    if not compact:
        split = layout.row().split(factor=0.75)
        row = split.row()
        row.label(text="Operator", icon='BLANK1')
        row.label(text="Group", icon='BLANK1')
        split.row().label(text="Key Combo")
        layout.separator()
    for mode in ('OBJECT', 'POSE'):
        km = kc.keymaps.get(tool_keymap_name(mode))
        if not km:
            layout.label(text=f"{mode.title()}: keymap missing (re-run the script)", icon='ERROR')
            continue
        for group in hotkey_rows((k for k in km.keymap_items if k.idname != MOTION_BRUSH_OT_hover.bl_idname),
                                 user_settings().space_switch):
            for kmi in group:
                draw_key_row(layout, km, kmi, kmi_label(kmi), "" if compact else mode.title(), MODE_ICONS[mode])
            layout.separator()  # (the hover item is internal mouse tracking)
        layout.separator(factor=2.0)


class SidebarPanel:
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = SIDEBAR


class MOTION_BRUSH_PT_brush(SidebarPanel, bpy.types.Panel):
    bl_label = "Brush"

    def draw(self, context):
        layout = self.layout
        layout.prop(user_settings(), "show_path", toggle=True)
        draw_brush(context, layout)


class MOTION_BRUSH_PT_settings(SidebarPanel, bpy.types.Panel):
    bl_label = "Settings"

    def draw(self, context):
        draw_options(context, self.layout, with_falloff=False)


class MOTION_BRUSH_PT_hotkeys(SidebarPanel, bpy.types.Panel):
    bl_label = "Hotkeys"
    bl_options = {'DEFAULT_CLOSED'}

    def draw(self, context):
        draw_hotkeys(context, self.layout)


def make_tool(mode):
    return type(f"MOTION_BRUSH_TL_{mode.lower()}", (bpy.types.WorkSpaceTool,), dict(
        bl_space_type='VIEW_3D', bl_context_mode=mode,
        bl_idname=f"motion_brush.{mode.lower()}", bl_label="Motion Brush",
        bl_description="Edit location keys by brushing their motion paths in the viewport. Keys are listed in the "
                       "Hotkeys panel of the Motion Brush sidebar tab",
        bl_icon=os.path.join(ICON_DIR, "01_GRAB"), bl_keymap=KEYMAP, draw_settings=draw_settings))


TOOLS = [make_tool('OBJECT'), make_tool('POSE')]
