"""Motion Brush: sculpt location keys directly on motion paths (Object / Pose mode, Blender 4.2+).

__init__        register / unregister
 ├─ ui          panels, toolbar tool, key map
 ├─ stroke      one stroke: press / drag / release
 │   └─ brushes/    one file per brush; shared/ = base classes and the code brushes share
 ├─ operators   buttons: mask, mirror range, cycle range, symmetrize
 ├─ draw        viewport overlay
 ├─ key_path    the location keys being edited, mirror, Cycle (a loop: Start and End are one pose)
 ├─ world_cache  positions gathered frame by frame, and its timer (pose_keeper: hand-made poses)
 ├─ mode_follow  the tool stays on when the mode changes between Object and Pose
 ├─ keymap      every key the tool binds (one table), and how the Hotkeys panel names them
 ├─ targets     reading objects / pose bones; measure: the data of single keys
 ├─ space_switch/  Space Switch brushes: setup, drag gesture, Bake Back, Remove (preference "Space Switch")
 └─ debug_log   Debug Log

Settings: properties.py (preferences / Scene / WindowManager). Static pictures: icons/.
"""
import bpy

from .space_switch.bake_back import MOTION_BRUSH_OT_space_switch_bake_back
from .space_switch.fk_gesture import MOTION_BRUSH_OT_fk
from .space_switch.ik_gesture import MOTION_BRUSH_OT_ik
from .space_switch.gesture import MOTION_BRUSH_OT_space_switch_drag
from .space_switch.remove import MOTION_BRUSH_OT_space_switch_remove, MOTION_BRUSH_OT_space_switch_remove_selected
from .select_empties import MOTION_BRUSH_OT_select_empties
from . import graph, mode_follow, world_cache
from .debug_log import MOTION_BRUSH_OT_debug_log, stop
from .draw import draw_overlay
from .operators import (
    MOTION_BRUSH_OT_cycle_option,
    MOTION_BRUSH_OT_cycle_range,
    MOTION_BRUSH_OT_empty_size_step,
    MOTION_BRUSH_OT_hover,
    MOTION_BRUSH_OT_mask,
    MOTION_BRUSH_OT_set,
    MOTION_BRUSH_OT_symmetrize)
from .properties import PROPERTY_CLASSES
from .stroke import MOTION_BRUSH_OT_stroke
from .ui import (
    TOOLS,
    MOTION_BRUSH_PT_brush,
    MOTION_BRUSH_PT_hotkeys,
    MOTION_BRUSH_PT_options,
    MOTION_BRUSH_PT_settings,
    load_icons,
    unload_icons)


CLASSES = (MOTION_BRUSH_OT_space_switch_drag, MOTION_BRUSH_OT_fk, MOTION_BRUSH_OT_ik, MOTION_BRUSH_OT_select_empties, MOTION_BRUSH_OT_space_switch_bake_back,
           MOTION_BRUSH_OT_space_switch_remove, MOTION_BRUSH_OT_space_switch_remove_selected,
           MOTION_BRUSH_OT_stroke, MOTION_BRUSH_OT_set, MOTION_BRUSH_OT_hover,
           MOTION_BRUSH_OT_mask, MOTION_BRUSH_OT_cycle_option, MOTION_BRUSH_OT_empty_size_step,
           MOTION_BRUSH_OT_cycle_range, MOTION_BRUSH_OT_symmetrize,
           MOTION_BRUSH_OT_debug_log,
           MOTION_BRUSH_PT_options, MOTION_BRUSH_PT_brush, MOTION_BRUSH_PT_settings,
           MOTION_BRUSH_PT_hotkeys)


_handle = []  # the viewport draw handler, while registered


def register():
    load_icons()
    graph.register()
    for cls, owner in PROPERTY_CLASSES:
        bpy.utils.register_class(cls)
        if owner:
            owner.motion_brush = bpy.props.PointerProperty(type=cls)
    for c in CLASSES:
        bpy.utils.register_class(c)
    for tool in TOOLS:  # after Measure: "builtin.annotate" is a group and would swallow the tool
        bpy.utils.register_tool(tool, after={"builtin.measure"}, separator=True)
    if bpy.context.window_manager.keyconfigs.addon:  # None in background mode
        bpy.context.window_manager.keyconfigs.update()  # user keymap items rebuilt before the Hotkeys panel reads them
    _handle.append(bpy.types.SpaceView3D.draw_handler_add(draw_overlay, (), 'WINDOW', 'POST_PIXEL'))
    world_cache.register()
    mode_follow.register()


def unregister():
    stop()  # drops the Debug Log timer and handlers; entries not saved are lost
    while _handle:
        bpy.types.SpaceView3D.draw_handler_remove(_handle.pop(), 'WINDOW')
    mode_follow.unregister()
    world_cache.unregister()
    for tool in TOOLS:
        bpy.utils.unregister_tool(tool)
    for c in reversed(CLASSES):
        bpy.utils.unregister_class(c)
    for cls, owner in reversed(PROPERTY_CLASSES):
        if owner:
            del owner.motion_brush
        bpy.utils.unregister_class(cls)
    graph.unregister()  # after the preferences class, which holds its settings
    unload_icons()
