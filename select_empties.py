"""The Select Empties brush: select the empties (any empty, Space Switch or yours) under a circle you paint, inside a box
or inside a lasso; Shift removes them from the selection. Object mode only. The other objects are left as they are."""
import bpy
from bpy_extras.view3d_utils import location_3d_to_region_2d
from mathutils import Vector

from .constants import SELECT_BRUSHES
from .draw import _ui
from .hotkeys import pressed_item
from .keymap import tool_keymap_name
from .properties import session_settings, user_settings


def distance_to_segment(point, start, end):
    """Distance from a point to the segment start-end (a point when they are the same)."""
    along = end - start
    t = 0.0 if not along.length_squared else max(0.0, min(1.0, (point - start).dot(along) / along.length_squared))
    return (point - (start + along * t)).length


def inside_polygon(point, polygon):
    """Is the point inside the polygon (even-odd rule)? polygon: Vectors in order, closed by itself."""
    crossings = 0
    for a, b in zip(polygon, polygon[1:] + polygon[:1]):
        if (a.y > point.y) != (b.y > point.y) and point.x < a.x + (point.y - a.y) / (b.y - a.y) * (b.x - a.x):
            crossings += 1
    return crossings % 2 == 1


def inside_box(point, corner, opposite):
    return min(corner.x, opposite.x) <= point.x <= max(corner.x, opposite.x) \
        and min(corner.y, opposite.y) <= point.y <= max(corner.y, opposite.y)


class MOTION_BRUSH_OT_select_empties(bpy.types.Operator):
    bl_description = ("Select the empties under the circle you paint, inside the box or the lasso you draw "
                      "(Brush Option key switches); Shift removes them from the selection")
    bl_idname = "motion_brush.select_empties"
    bl_label = "Select Empties"
    bl_options = {'REGISTER', 'UNDO'}

    subtract: bpy.props.BoolProperty(options={'SKIP_SAVE', 'HIDDEN'})

    @classmethod
    def poll(cls, context):
        """Only with the Select Empties brush chosen; otherwise the click goes on to the brush stroke."""
        return user_settings().space_switch and session_settings().brush in SELECT_BRUSHES \
            and context.mode in {'OBJECT', 'POSE'}

    def invoke(self, context, event):
        if not (context.region and context.region.type == 'WINDOW'):
            return {'CANCELLED'}
        if context.mode != 'OBJECT':
            self.report({'WARNING'}, "Select Empties works in Object mode")
            return {'CANCELLED'}
        self.region = context.region
        empties = [o for o in context.visible_objects if o.type == 'EMPTY' and not o.hide_select]
        found = {o: location_3d_to_region_2d(self.region, self.region.data, o.matrix_world.translation) for o in empties}
        self.on_screen = {o: p for o, p in found.items() if p is not None}
        self.before = {o: o.select_get() for o in self.on_screen}
        self.press = self.mouse = self.pointer(event)
        self.lasso = [self.press]
        self.show_shape(context)
        context.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def pointer(self, event):
        return Vector((event.mouse_x - self.region.x, event.mouse_y - self.region.y))

    def shape(self):
        return user_settings().select_empties_shape

    def show_shape(self, context):
        _ui["kind"] = 'SELECT_EMPTIES' if self.shape() == 'CIRCLE' else f"SELECT_{self.shape()}"
        _ui["gesture"] = []
        _ui["mouse"] = (self.mouse.x + self.region.x, self.mouse.y + self.region.y)
        context.workspace.status_text_set(
            f"Select Empties ({self.shape().title()}): drag, {'removes' if self.subtract else 'adds'}  |  "
            "Brush Option key: Circle / Box / Lasso  |  Esc / right-click cancel")
        self.region.tag_redraw()

    def mark(self, found):
        for o in found:
            o.select_set(not self.subtract)

    def under_circle(self, start, end):
        radius = user_settings().size
        return [o for o, p in self.on_screen.items() if distance_to_segment(p, start, end) <= radius]

    def inside_shape(self):
        if self.shape() == 'BOX':
            return [o for o, p in self.on_screen.items() if inside_box(p, self.press, self.mouse)]
        return [o for o, p in self.on_screen.items() if len(self.lasso) > 2 and inside_polygon(p, self.lasso)]

    def end(self, context):
        for key in ("kind", "gesture"):
            _ui.pop(key, None)
        context.workspace.status_text_set(None)
        self.region.tag_redraw()

    def modal(self, context, event):
        if event.type in {'ESC', 'RIGHTMOUSE'}:
            for o, was in self.before.items():
                o.select_set(was)
            self.end(context)
            return {'CANCELLED'}
        if pressed_item(event, tool_keymap_name(context.mode), "motion_brush.cycle_option"):
            bpy.ops.motion_brush.cycle_option()
            self.press, self.lasso = self.mouse, [self.mouse]
            self.show_shape(context)
        elif event.type == 'MOUSEMOVE':
            previous, self.mouse = self.mouse, self.pointer(event)
            _ui["mouse"] = (event.mouse_x, event.mouse_y)
            if self.shape() == 'CIRCLE':
                self.mark(self.under_circle(previous, self.mouse))
            elif self.shape() == 'LASSO':
                self.lasso.append(self.mouse)
            _ui["gesture"] = [self.press, self.mouse] if self.shape() == 'BOX' else \
                list(self.lasso) if self.shape() == 'LASSO' else []
            self.region.tag_redraw()
        elif event.type == 'LEFTMOUSE' and event.value == 'RELEASE':
            if self.shape() == 'CIRCLE':
                self.mark(self.under_circle(self.mouse, self.mouse))
            else:
                self.mark(self.inside_shape())
            self.end(context)
            return {'FINISHED'}
        return {'RUNNING_MODAL'}
