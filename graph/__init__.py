"""Motion Brush in the Graph Editor: brushes on F-Curve values."""
import bpy

from .keymap import KEY_CLASSES, KEYMAP
from .mode import MOTION_BRUSH_OT_graph_mode, clear_stale_mode, leave_before_load
from .settings import MotionBrushGraphSettings
from .table import BRUSHES
from .ui import (
    MOTION_BRUSH_OT_graph_set_brush,
    MOTION_BRUSH_PT_graph_brush,
    MOTION_BRUSH_PT_graph_hotkeys,
    MOTION_BRUSH_PT_graph_settings,
    load_icons,
    unload_icons,
)

CLASSES = (
    MotionBrushGraphSettings,
    MOTION_BRUSH_OT_graph_mode,
    MOTION_BRUSH_OT_graph_set_brush,
    *KEY_CLASSES,
    MOTION_BRUSH_PT_graph_brush,
    MOTION_BRUSH_PT_graph_settings,
    MOTION_BRUSH_PT_graph_hotkeys,
)
_keys = []  # (keymap, item) while registered


def add_keys():
    config = bpy.context.window_manager.keyconfigs.addon
    if not config:  # None in background mode
        return
    keymap = config.keymaps.new("Graph Editor", space_type='GRAPH_EDITOR')
    for idname, key, shift, properties in KEYMAP:
        item = keymap.keymap_items.new(idname, key, 'PRESS', shift=shift)
        for name, value in properties.items():
            setattr(item.properties, name, value)
        _keys.append((keymap, item))


def register():
    load_icons()
    for c in CLASSES:
        bpy.utils.register_class(c)
    bpy.types.WindowManager.motion_brush_graph_brush = bpy.props.EnumProperty(items=BRUSHES, default='SMOOTH')
    add_keys()
    bpy.app.handlers.load_pre.append(leave_before_load)


def unregister():
    bpy.app.handlers.load_pre.remove(leave_before_load)
    clear_stale_mode()
    while _keys:
        keymap, item = _keys.pop()
        keymap.keymap_items.remove(item)
    del bpy.types.WindowManager.motion_brush_graph_brush
    for c in reversed(CLASSES):
        bpy.utils.unregister_class(c)
    unload_icons()
