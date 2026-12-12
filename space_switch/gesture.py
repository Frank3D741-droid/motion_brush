"""The Space Switch brushes (Aim, World Location, World Transform): press in the view, drag, release -- the release
point (view plane at the active target's depth) is the aim point / where the empty goes. World Transform: Same Place
leaves the empty on the target whatever the mouse does, Offset does that for a click only. X / Y / Z while dragging
locks the direction to that local axis (again: free)."""
import bpy
import gpu
from bpy_extras.view3d_utils import location_3d_to_region_2d, region_2d_to_location_3d
from gpu_extras.batch import batch_for_shader
from mathutils import Vector

from ..properties import session_settings, user_settings
from ..constants import BRUSHES, PLACEMENT, PLACEMENTS, SWITCH_BRUSHES
from ..hotkeys import pressed_item
from ..keymap import tool_keymap_name
from .kinds import KINDS
from .setup import active_target, aim_offset, aim_targets, cannot_key, owner_of, world_point
from ..targets import world_matrix


COLORS = {'X': (1, 0.3, 0.3, 1), 'Y': (0.5, 1, 0.3, 1), 'Z': (0.4, 0.6, 1, 1)}
WORLD_AXES = (Vector((1, 0, 0)), Vector((0, 1, 0)), Vector((0, 0, 1)))


def placement(brush):
    """World Location / World Transform: their Placement ('SAME_PLACE' / 'OFFSET'); the others: None."""
    return getattr(user_settings(), PLACEMENT[brush]) if brush in PLACEMENT else None


def same_place():
    return placement(session_settings().brush) == 'SAME_PLACE'


def status_text(brush):
    """What the header says while dragging."""
    name = next(b[1] for b in BRUSHES if b[0] == brush)
    if brush not in PLACEMENT:
        return f"{name}: drag from the target  |  X Y Z lock axis  |  wheel: Empty Size  |  Esc / right-click cancel"
    shown = next(p[1] for p in PLACEMENTS if p[0] == placement(brush))
    return f"{name} ({shown}): " + ("release to put it on the target" if same_place()
                                         else "drag from the target  |  X Y Z lock axis") \
        + "  |  Brush Option key: Same Place / Offset  |  wheel: Empty Size  |  Esc / right-click cancel"


def empty_places(op):
    """[(where the empty of each target will be, its axes: a 3x3 matrix, or None for the world's)]."""
    brush = session_settings().brush
    lead = world_matrix(op.lead)
    v, d = aim_offset(op.lead, op.point_now, op.lock_key)
    if brush == 'AIM':
        return [(world_point(world_matrix(t), v, d), None) for t in op.targets]
    delta = Vector() if same_place() else world_point(lead, v, d) - lead.translation
    return [(world_matrix(t).translation + delta, world_matrix(t).to_3x3() if brush == 'WORLD_TRANSFORM' else None)
            for t in op.targets]


def draw_empties(op):
    """The arrows of the empties about to be made, at Empty Size."""
    region, size = op.region, user_settings().empty_size
    for i, color in enumerate(COLORS.values()):
        points = []
        for position, axes in empty_places(op):
            direction = axes.col[i].normalized() if axes else WORLD_AXES[i]
            ends = [location_3d_to_region_2d(region, region.data, p) for p in (position, position + direction * size)]
            points += [(p.x, p.y, 0) for p in ends] if all(ends) else []
        shader = gpu.shader.from_builtin('UNIFORM_COLOR')
        shader.uniform_float("color", color)
        batch_for_shader(shader, 'LINES', {"pos": points}).draw(shader)


def draw_gesture(op):
    if bpy.context.region != op.region:
        return
    draw_empties(op)
    if same_place():
        return
    m = world_matrix(op.lead)
    v, d = aim_offset(op.lead, op.point_now, op.lock_key)
    ends = (m.translation, world_point(m, v, d))
    a, b = (location_3d_to_region_2d(op.region, op.region.data, p) for p in ends)
    if not (a and b):
        return
    shader = gpu.shader.from_builtin('UNIFORM_COLOR')
    shader.uniform_float("color", COLORS.get(op.lock_key, (1, 0.8, 0.3, 1)))
    mark = [b + Vector((dx, dy)) for dx, dy in ((-6, -6), (6, 6), (-6, 6), (6, -6))]
    batch_for_shader(shader, 'LINES', {"pos": [(p.x, p.y, 0) for p in (a, b, *mark)]}).draw(shader)


class MOTION_BRUSH_OT_space_switch_drag(bpy.types.Operator):
    bl_description = ("Drag to place the aim point (Aim) or the empty (World Location, World Transform) of the "
                      "selected targets; X / Y / Z locks to a local axis. Nothing moves until the empty is "
                      "edited")
    bl_idname = "motion_brush.space_switch_drag"
    bl_label = "Aim"
    bl_options = {'REGISTER', 'UNDO'}

    point: bpy.props.FloatVectorProperty(name="Aim Point", subtype='TRANSLATION', options={'SKIP_SAVE'})
    lock: bpy.props.EnumProperty(name="Lock Axis", items=[('NONE', "Free", ""), ('X', "X", ""), ('Y', "Y", ""),
                                                          ('Z', "Z", "")], options={'SKIP_SAVE'})

    @classmethod
    def poll(cls, context):
        """Only with a Space Switch brush chosen; otherwise the click goes on to the brush stroke."""
        return context.mode in {'OBJECT', 'POSE'} and session_settings().brush in SWITCH_BRUSHES \
            and user_settings().space_switch \
            and active_target(context) is not None and bool(aim_targets(context))

    def mouse_point(self, event):
        mouse = Vector((event.mouse_x - self.region.x, event.mouse_y - self.region.y))
        return region_2d_to_location_3d(self.region, self.region.data, mouse, world_matrix(self.lead).translation)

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

    def modal(self, context, event):
        if event.type in {'ESC', 'RIGHTMOUSE'}:
            self.end(context)
            return {'CANCELLED'}
        if session_settings().brush in PLACEMENT \
                and pressed_item(event, tool_keymap_name(context.mode), "motion_brush.cycle_option"):
            bpy.ops.motion_brush.cycle_option()
            context.workspace.status_text_set(status_text(session_settings().brush))
        if step := pressed_item(event, tool_keymap_name(context.mode), "motion_brush.empty_size_step"):
            user_settings().empty_size = max(0.01, user_settings().empty_size * step.properties.factor)
        if event.type in {'X', 'Y', 'Z'} and event.value == 'PRESS':
            self.lock_key = None if self.lock_key == event.type else event.type
        self.point_now = self.mouse_point(event)
        self.region.tag_redraw()
        if event.type == 'LEFTMOUSE' and event.value == 'RELEASE':
            self.point, self.lock = self.point_now, self.lock_key or 'NONE'
            clicked = (Vector((event.mouse_x, event.mouse_y)) - self.pressed_at).length < 5
            if session_settings().brush in PLACEMENT and (clicked or same_place()):
                self.point = world_matrix(self.lead).translation
            self.end(context)
            return self.execute(context)
        return {'RUNNING_MODAL'}

    def execute(self, context):
        lock = None if self.lock == 'NONE' else self.lock
        brush = session_settings().brush
        name = next(b[1] for b in BRUSHES if b[0] == brush)
        if why := cannot_key(owner_of(t) for t in self.targets):
            self.report({'WARNING'}, why)  # before anything is made
            return {'CANCELLED'}
        if brush == 'AIM' and (Vector(self.point) - world_matrix(active_target(context)).translation).length < 1e-4:
            self.report({'WARNING'}, "The aim point is on the target's origin: drag away from it")
            return {'CANCELLED'}
        empties, turned, moved, note = KINDS[brush].make(context, Vector(self.point), lock)
        if context.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')
        for o in context.view_layer.objects:
            o.select_set(o in empties)
        context.view_layer.objects.active = empties[0]
        bpy.ops.wm.tool_set_by_id(name="motion_brush.object")  # the empties are ready to be brushed
        if note:
            self.report({'WARNING'}, f"{name}: {note}")
        self.report({'WARNING' if turned > 0.01 or moved > 1e-4 else 'INFO'},
                    f"{name}: {len(empties)} target(s), changed at most {turned:.4f}° / {moved:.6f}")
        return {'FINISHED'}
