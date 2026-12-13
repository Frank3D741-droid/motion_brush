"""The Space Switch brushes (Aim, World Location, World Transform): press in the view, drag, release -- the release
point (view plane at the active target's depth) is the aim point / where the empty goes. World Transform: Same Place
leaves the empty on the target whatever the mouse does, Offset does that for a click only. X / Y / Z while dragging
locks the direction to that local axis (again: free)."""
from typing import ClassVar

import bpy
import gpu
from bpy_extras.view3d_utils import location_3d_to_region_2d, region_2d_to_location_3d
from gpu_extras.batch import batch_for_shader
from mathutils import Vector

from ..constants import BRUSHES, PLACEMENT, PLACEMENTS, SWITCH_BRUSHES
from ..hotkeys import pressed_item
from ..keymap import tool_keymap_name
from ..properties import session_settings, user_settings
from ..targets import world_matrix
from .kinds import KINDS
from .setup import (
    active_target,
    aim_offset,
    aim_targets,
    cannot_key,
    owner_of,
    world_point,
)

COLORS = {'X': (1, 0.3, 0.3, 1), 'Y': (0.5, 1, 0.3, 1), 'Z': (0.4, 0.6, 1, 1)}
LINE_COLOR = (1, 0.8, 0.3, 1)  # the drag's line while no axis is locked
WORLD_AXES = (Vector((1, 0, 0)), Vector((0, 1, 0)), Vector((0, 0, 1)))
CROSS = ((-6, -6), (6, 6), (-6, 6), (6, -6))  # px around the release point
CLICK = 5  # pixels the mouse may move for a click


def brush_name(brush):
    return next(b[1] for b in BRUSHES if b[0] == brush)


def placement(brush):
    """World Location / World Transform: their Placement ('SAME_PLACE' / 'OFFSET'); the others: None."""
    if brush not in PLACEMENT:
        return None
    return getattr(user_settings(), PLACEMENT[brush])


def same_place():
    return placement(session_settings().brush) == 'SAME_PLACE'


def status_text(brush):
    """What the header says while dragging."""
    name = brush_name(brush)
    if brush not in PLACEMENT:
        return f"{name}: drag from the target  |  X Y Z lock axis  |  wheel: Empty Size  |  Esc / right-click cancel"
    shown = next(p[1] for p in PLACEMENTS if p[0] == placement(brush))
    how = "release to put it on the target" if same_place() else "drag from the target  |  X Y Z lock axis"
    keys = "Brush Option key: Same Place / Offset  |  wheel: Empty Size  |  Esc / right-click cancel"
    return f"{name} ({shown}): {how}  |  {keys}"


def empty_places(op):
    """[(where the empty of each target will be, its axes: a 3x3 matrix, or None for the world's)]."""
    brush = session_settings().brush
    lead = world_matrix(op.lead)
    v, d = aim_offset(op.lead, op.point_now, op.lock_key)
    if brush == 'AIM':
        places = [(world_point(world_matrix(t), v, d), None) for t in op.targets]
        return places
    delta = Vector() if same_place() else world_point(lead, v, d) - lead.translation

    def place(target):
        matrix = world_matrix(target)
        axes = matrix.to_3x3() if brush == 'WORLD_TRANSFORM' else None
        return matrix.translation + delta, axes

    return [place(t) for t in op.targets]


def on_screen(region, points):
    points = [location_3d_to_region_2d(region, region.data, p) for p in points]
    return points


def draw_lines(color, points):
    """'LINES' through 2D points."""
    shader = gpu.shader.from_builtin('UNIFORM_COLOR')
    shader.uniform_float("color", color)
    batch_for_shader(shader, 'LINES', {"pos": [(p.x, p.y, 0) for p in points]}).draw(shader)


def arrow(op, position, axes, i, size):
    """The two ends on screen of axis i of the empty about to be made, or [] when not on screen."""
    direction = axes.col[i].normalized() if axes else WORLD_AXES[i]
    ends = on_screen(op.region, (position, position + direction * size))
    return ends if all(ends) else []


def draw_empties(op):
    """The arrows of the empties about to be made, at Empty Size."""
    size = user_settings().empty_size
    for i, color in enumerate(COLORS.values()):
        points = []
        for position, axes in empty_places(op):
            points += arrow(op, position, axes, i, size)
        draw_lines(color, points)


def draw_gesture(op):
    if bpy.context.region != op.region:
        return
    draw_empties(op)
    if same_place():
        return
    m = world_matrix(op.lead)
    v, d = aim_offset(op.lead, op.point_now, op.lock_key)
    a, b = on_screen(op.region, (m.translation, world_point(m, v, d)))
    if not (a and b):
        return
    mark = [b + Vector(offset) for offset in CROSS]
    draw_lines(COLORS.get(op.lock_key, LINE_COLOR), [a, b, *mark])


class MOTION_BRUSH_OT_space_switch_drag(bpy.types.Operator):
    bl_description = ("Drag to place the aim point (Aim) or the empty (World Location, World Transform) of the "
                      "selected targets; X / Y / Z locks to a local axis. Nothing moves until the empty is "
                      "edited")
    bl_idname = "motion_brush.space_switch_drag"
    bl_label = "Aim"
    bl_options: ClassVar = {'REGISTER', 'UNDO'}

    point: bpy.props.FloatVectorProperty(name="Aim Point", subtype='TRANSLATION', options={'SKIP_SAVE'})
    lock: bpy.props.EnumProperty(
        name="Lock Axis",
        items=[('NONE', "Free", ""), ('X', "X", ""), ('Y', "Y", ""), ('Z', "Z", "")],
        options={'SKIP_SAVE'},
    )

    @classmethod
    def poll(cls, context):
        """Only with a Space Switch brush chosen; otherwise the click goes on to the brush stroke."""
        if context.mode not in {'OBJECT', 'POSE'} or session_settings().brush not in SWITCH_BRUSHES:
            return False
        if not user_settings().space_switch or active_target(context) is None:
            return False
        return bool(aim_targets(context))

    def mouse_point(self, event):
        mouse = Vector((event.mouse_x - self.region.x, event.mouse_y - self.region.y))
        depth = world_matrix(self.lead).translation
        point = region_2d_to_location_3d(self.region, self.region.data, mouse, depth)
        return point

    def invoke(self, context, event):
        if not (context.region and context.region.type == 'WINDOW'):
            return {'CANCELLED'}
        self.region, self.lead, self.lock_key = context.region, active_target(context), None
        self.targets = aim_targets(context)
        self.point_now = self.mouse_point(event)
        self.pressed_at = Vector((event.mouse_x, event.mouse_y))
        self.handle = bpy.types.SpaceView3D.draw_handler_add(draw_gesture, (self,), 'WINDOW', 'POST_PIXEL')
        context.window_manager.modal_handler_add(self)
        context.workspace.status_text_set(status_text(session_settings().brush))
        return {'RUNNING_MODAL'}

    def end(self, context):
        bpy.types.SpaceView3D.draw_handler_remove(self.handle, 'WINDOW')
        context.workspace.status_text_set(None)
        self.region.tag_redraw()

    def read_keys(self, context, event):
        """The keys that act during the drag: Placement, Empty Size, axis lock."""
        keymap = tool_keymap_name(context.mode)
        if session_settings().brush in PLACEMENT and pressed_item(event, keymap, "motion_brush.cycle_option"):
            bpy.ops.motion_brush.cycle_option()
            context.workspace.status_text_set(status_text(session_settings().brush))
        step = pressed_item(event, keymap, "motion_brush.empty_size_step")
        if step:
            user_settings().empty_size = max(0.01, user_settings().empty_size * step.properties.factor)
        if event.type in {'X', 'Y', 'Z'} and event.value == 'PRESS':
            self.lock_key = None if self.lock_key == event.type else event.type

    def release_at(self, event):
        """Keep where the drag let go: on the target itself for a click or Same Place."""
        self.point, self.lock = self.point_now, self.lock_key or 'NONE'
        clicked = (Vector((event.mouse_x, event.mouse_y)) - self.pressed_at).length < CLICK
        if session_settings().brush in PLACEMENT and (clicked or same_place()):
            self.point = world_matrix(self.lead).translation

    def modal(self, context, event):
        if event.type in {'ESC', 'RIGHTMOUSE'}:
            self.end(context)
            return {'CANCELLED'}
        self.read_keys(context, event)
        self.point_now = self.mouse_point(event)
        self.region.tag_redraw()
        if event.type == 'LEFTMOUSE' and event.value == 'RELEASE':
            self.release_at(event)
            self.end(context)
            return self.execute(context)
        return {'RUNNING_MODAL'}

    def why_not(self, context, brush):
        """Read before anything is made."""
        why = cannot_key(owner_of(t) for t in self.targets)
        if why:
            return why
        if brush != 'AIM':
            return None
        origin = world_matrix(active_target(context)).translation
        if (Vector(self.point) - origin).length < 1e-4:
            return "The aim point is on the target's origin: drag away from it"
        return None

    def select_empties(self, context, empties):
        """The empties are ready to be brushed."""
        if context.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')
        for o in context.view_layer.objects:
            o.select_set(o in empties)
        context.view_layer.objects.active = empties[0]
        bpy.ops.wm.tool_set_by_id(name="motion_brush.object")

    def execute(self, context):
        lock = None if self.lock == 'NONE' else self.lock
        brush = session_settings().brush
        why = self.why_not(context, brush)
        if why:
            self.report({'WARNING'}, why)
            return {'CANCELLED'}
        empties, turned, moved, note = KINDS[brush].make(context, Vector(self.point), lock)
        self.select_empties(context, empties)
        name = brush_name(brush)
        if note:
            self.report({'WARNING'}, f"{name}: {note}")
        level = 'WARNING' if turned > 0.01 or moved > 1e-4 else 'INFO'
        changed = f"changed at most {turned:.4f}° / {moved:.6f}"
        self.report({level}, f"{name}: {len(empties)} target(s), {changed}")
        return {'FINISHED'}
