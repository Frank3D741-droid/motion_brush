"""The Graph Editor's keys, in one place. Only the key that switches Brush Mode on always works; the others only
while it is on, so otherwise they are Blender's. Change them here or in the sidebar's Hotkeys panel."""
import bpy

from ..runs import runs_where
from .brushes import EASINGS, NO_STRENGTH, SIDED, SIZELESS
from .mode import STATE, redraw_graph_editors
from .settings import ADDON, settings
from .table import BRUSH_INDEX, BRUSHES, BRUSH_KEYS


class WhileOn:
    bl_options = {'INTERNAL'}

    @classmethod
    def poll(cls, context):
        return STATE.running


class MOTION_BRUSH_OT_graph_key_brush(WhileOn, bpy.types.Operator):
    """Make this the current brush"""
    bl_idname = "motion_brush.graph_key_brush"
    bl_label = "Brush"
    brush: bpy.props.EnumProperty(items=BRUSHES)

    def invoke(self, context, event):
        settings().brush = self.brush
        redraw_graph_editors(context)
        return {'FINISHED'}


class MOTION_BRUSH_OT_graph_key_radial(WhileOn, bpy.types.Operator):
    """Set the current brush's Size or Strength with the mouse"""
    bl_idname = "motion_brush.graph_key_radial"
    bl_label = "Size / Strength"
    prop: bpy.props.StringProperty(default="size")

    def invoke(self, context, event):
        if settings().brush in (SIZELESS if self.prop == "size" else NO_STRENGTH):
            return {'PASS_THROUGH'}
        bpy.ops.wm.radial_control('INVOKE_DEFAULT',
                                  data_path_primary=f'preferences.addons["{ADDON}"].preferences.graph.{self.prop}')
        return {'FINISHED'}


class MOTION_BRUSH_OT_graph_key_option(WhileOn, bpy.types.Operator):
    """The current brush's option: Draw's direction, the Side of the line brushes, the Type of Ease / Dynamic"""
    bl_idname = "motion_brush.graph_key_option"
    bl_label = "Brush Option"
    second: bpy.props.BoolProperty()  # Ease / Dynamic: the Direction instead of the Type

    def invoke(self, context, event):
        s = settings()
        if s.brush in SIDED:
            STATE.op.next_side()
        elif s.brush in EASINGS:
            STATE.op.next_easing(s.brush, self.second)
        elif s.brush == 'DRAW':
            s.draw_direction = 'UP' if s.draw_direction == 'DOWN' else 'DOWN'
            redraw_graph_editors(context)
        else:
            return {'PASS_THROUGH'}
        return {'FINISHED'}


class MOTION_BRUSH_OT_graph_key_stabilize(WhileOn, bpy.types.Operator):
    """Stabilize Stroke on / off"""
    bl_idname = "motion_brush.graph_key_stabilize"
    bl_label = "Stabilize Stroke"

    def invoke(self, context, event):
        settings().use_stabilize = not settings().use_stabilize
        redraw_graph_editors(context)
        return {'FINISHED'}


KEY_CLASSES = (MOTION_BRUSH_OT_graph_key_brush, MOTION_BRUSH_OT_graph_key_radial, MOTION_BRUSH_OT_graph_key_option,
               MOTION_BRUSH_OT_graph_key_stabilize)

# (operator, key, Shift, properties)
KEYMAP = (("motion_brush.graph_mode", 'Z', False, {}),
          *(("motion_brush.graph_key_brush", key, False, {"brush": brush}) for key, brush in BRUSH_KEYS),
          ("motion_brush.graph_key_radial", 'F', False, {"prop": "size"}),
          ("motion_brush.graph_key_radial", 'F', True, {"prop": "strength"}),
          ("motion_brush.graph_key_option", 'V', False, {"second": False}),
          ("motion_brush.graph_key_option", 'V', True, {"second": True}),
          ("motion_brush.graph_key_stabilize", 'S', True, {}))


def key_label(kmi):
    """Display name of one of these key map items (the Hotkeys panel)."""
    name = kmi.idname.rpartition("graph_")[2]
    if name == "key_brush":
        return BRUSHES[BRUSH_INDEX[kmi.properties.brush]][1]
    if name == "key_radial":
        return "Size" if kmi.properties.prop == "size" else "Strength"
    if name == "key_option":
        return "Brush Option (Direction)" if kmi.properties.second else "Brush Option"
    return {"mode": "Brush Mode on / off", "key_stabilize": "Stabilize Stroke"}.get(name, kmi.name)


def key_group(kmi):
    return {"motion_brush.graph_mode": 0, "motion_brush.graph_key_brush": 2}.get(kmi.idname, 1)


def user_keys():
    """(key map, its Motion Brush items: one list per group, each A to Z by the name shown) from the user's key
    configuration. Groups: 0 Brush Mode, 1 the settings of the current brush, 2 choosing a brush."""
    keymap = bpy.context.window_manager.keyconfigs.user.keymaps.get("Graph Editor")
    order = [k[0] for k in KEYMAP]
    items = [k for k in keymap.keymap_items if k.idname in order] if keymap else []
    ordered = sorted(items, key=lambda k: (key_group(k), key_label(k).casefold(), k.shift))
    return keymap, [rows for _, rows in runs_where(ordered, key_group)]


