"""The Select Empties brush: select the empties (any empty, Space Switch or yours) under a circle you paint, inside a
box or inside a lasso; Shift removes them from the selection. Object mode only. The other objects are left as they
are."""
from typing import ClassVar

import bpy
from bpy_extras.view3d_utils import location_3d_to_region_2d
from mathutils import Vector

from .brushes.trim import inside
from .constants import SELECT_BRUSHES
from .draw import hide, show
from .hotkeys import pressed_item
from .keymap import tool_keymap_name
from .properties import session_settings, user_settings
from .segment import segment_param


def distance_to_segment(point, start, end):
    """Distance from a point to the segment start-end (a point when they are the same)."""
    nearest = start + (end - start) * segment_param(point, start, end)
    return (point - nearest).length


def inside_polygon(point, polygon):
    """Is the point inside the polygon (even-odd rule)? polygon: Vectors in order, closed by itself. The same test as
    Trim's lasso."""
    return inside(polygon, point)


def inside_box(point, corner, opposite):
    in_x = min(corner.x, opposite.x) <= point.x <= max(corner.x, opposite.x)
    in_y = min(corner.y, opposite.y) <= point.y <= max(corner.y, opposite.y)
    return in_x and in_y


def empties_on_screen(context, region):
    """{empty: region point} of the selectable empties in view."""
    empties = [o for o in context.visible_objects if o.type == 'EMPTY' and not o.hide_select]
    found = {o: location_3d_to_region_2d(region, region.data, o.matrix_world.translation) for o in empties}
    return {o: p for o, p in found.items() if p is not None}


class MOTION_BRUSH_OT_select_empties(bpy.types.Operator):
    bl_description = ("Select the empties under the circle you paint, inside the box or the lasso you draw "
                      "(Brush Option key switches); Shift removes them from the selection")
    bl_idname = "motion_brush.select_empties"
    bl_label = "Select Empties"
    bl_options: ClassVar = {'REGISTER', 'UNDO'}

    subtract: bpy.props.BoolProperty(options={'SKIP_SAVE', 'HIDDEN'})

    @classmethod
    def poll(cls, context):
        """Only with the Select Empties brush chosen; otherwise the click goes on to the brush stroke."""
        if not (user_settings().space_switch and session_settings().brush in SELECT_BRUSHES):
            return False
        return context.mode in {'OBJECT', 'POSE'}

    def invoke(self, context, event):
        if not (context.region and context.region.type == 'WINDOW'):
            return {'CANCELLED'}
        if context.mode != 'OBJECT':
            self.report({'WARNING'}, "Select Empties works in Object mode")
            return {'CANCELLED'}
        self.region = context.region
        self.on_screen = empties_on_screen(context, self.region)
        self.before = {o: o.select_get() for o in self.on_screen}
        self.press = self.mouse = self.pointer(event)
        self.lasso = [self.press]
        self.show_shape(context)
        context.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def pointer(self, event):
        point = Vector((event.mouse_x - self.region.x, event.mouse_y - self.region.y))
        return point

    def shape(self):
        return user_settings().select_empties_shape

    def show_shape(self, context):
        shape = self.shape()
        kind = 'SELECT_EMPTIES' if shape == 'CIRCLE' else f"SELECT_{shape}"
        show(kind=kind, gesture=[], mouse=(self.mouse.x + self.region.x, self.mouse.y + self.region.y))
        action = 'removes' if self.subtract else 'adds'
        keys = "Brush Option key: Circle / Box / Lasso  |  Esc / right-click cancel"
        context.workspace.status_text_set(f"Select Empties ({shape.title()}): drag, {action}  |  {keys}")
        self.region.tag_redraw()

    def mark(self, found):
        for o in found:
            o.select_set(not self.subtract)

    def under_circle(self, start, end):
        radius = user_settings().size
        found = [o for o, p in self.on_screen.items() if distance_to_segment(p, start, end) <= radius]
        return found

    def inside_shape(self):
        if self.shape() == 'BOX':
            found = [o for o, p in self.on_screen.items() if inside_box(p, self.press, self.mouse)]
            return found
        if len(self.lasso) <= 2:
            return []
        found = [o for o, p in self.on_screen.items() if inside_polygon(p, self.lasso)]
        return found

    def gesture(self):
        """The points the overlay draws."""
        if self.shape() == 'BOX':
            return [self.press, self.mouse]
        if self.shape() == 'LASSO':
            return list(self.lasso)
        return []

    def end(self, context):
        hide("kind", "gesture")
        context.workspace.status_text_set(None)
        self.region.tag_redraw()

    def cancel(self, context):
        for o, was in self.before.items():
            o.select_set(was)
        self.end(context)

    def move(self, event):
        previous, self.mouse = self.mouse, self.pointer(event)
        show(mouse=(event.mouse_x, event.mouse_y))
        if self.shape() == 'CIRCLE':
            self.mark(self.under_circle(previous, self.mouse))
        elif self.shape() == 'LASSO':
            self.lasso.append(self.mouse)
        show(gesture=self.gesture())
        self.region.tag_redraw()

    def release(self, context):
        if self.shape() == 'CIRCLE':
            self.mark(self.under_circle(self.mouse, self.mouse))
        else:
            self.mark(self.inside_shape())
        self.end(context)

    def modal(self, context, event):
        if event.type in {'ESC', 'RIGHTMOUSE'}:
            self.cancel(context)
            return {'CANCELLED'}
        if pressed_item(event, tool_keymap_name(context.mode), "motion_brush.cycle_option"):
            bpy.ops.motion_brush.cycle_option()
            self.press, self.lasso = self.mouse, [self.mouse]
            self.show_shape(context)
        elif event.type == 'MOUSEMOVE':
            self.move(event)
        elif event.type == 'LEFTMOUSE' and event.value == 'RELEASE':
            self.release(context)
            return {'FINISHED'}
        return {'RUNNING_MODAL'}
