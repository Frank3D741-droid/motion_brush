"""The IK brush: drag across the selected objects from the root through the middle joints to the end, then on to where
the pole should go, and release (ik.pole_points: the nearest place to it that changes nothing). An object gets its
World Transform empty (Same Place) when it has none; a bone only through its empty."""
import math
from typing import ClassVar

import bpy
import gpu
from bpy_extras.view3d_utils import location_3d_to_region_2d, region_2d_to_location_3d
from gpu_extras.batch import batch_for_shader
from mathutils import Vector

from ..properties import session_settings, user_settings
from .fk import carriers, with_empties
from .fk_gesture import draw_chain, nearest
from .ik import chain_refusal, make_chain, pole_points
from .setup import cannot_key, crowded

RING_STEPS = 24
RING_RADIUS = 9  # px


def released_point(op):
    """The mouse in the world, at the depth of the chain's middle joint: where the drag lets go."""
    middle = op.chain[len(op.chain) // 2].matrix_world.translation
    point = region_2d_to_location_3d(op.region, op.region.data, op.mouse, middle)
    return point


def pole_preview(op):
    """(middle joint, pole) on the current frame if the drag let go now (as ik.pole_points places it), or None."""
    if len(op.chain) < 3:
        return None
    points = [(op.picked.get(o) or o).matrix_world.translation.copy() for o in op.chain]
    f = bpy.context.scene.frame_current
    preview = points[len(points) // 2], pole_points({f: points}, [f], released_point(op), f)[f]
    return preview


def pole_on_screen(op):
    """pole_preview in region points, or None when there is none or it is not on screen."""
    if bpy.context.region != op.region:
        return None
    found = pole_preview(op)
    if not found:
        return None
    ends = [location_3d_to_region_2d(op.region, op.region.data, p) for p in found]
    return ends if all(ends) else None


def draw_ik(op):
    """The chain so far and, from three joints on, where the pole would go: a ring, with a line from the middle
    joint."""
    draw_chain(op)
    ends = pole_on_screen(op)
    if not ends:
        return
    middle, pole = ends
    angles = (i * math.tau / RING_STEPS for i in range(RING_STEPS + 1))
    directions = (Vector((math.cos(t), math.sin(t))) for t in angles)
    ring = [pole + direction * RING_RADIUS for direction in directions]
    shader = gpu.shader.from_builtin('UNIFORM_COLOR')
    shader.uniform_float("color", (1.0, 0.55, 0.2, 1.0))
    batch_for_shader(shader, 'LINE_STRIP', {"pos": [p.to_3d() for p in ring]}).draw(shader)
    batch_for_shader(shader, 'LINES', {"pos": [middle.to_3d(), pole.to_3d()]}).draw(shader)


class MOTION_BRUSH_OT_ik(bpy.types.Operator):
    bl_description = ("Drag across the selected objects from the root through the joints to the end, then to "
                      "where the pole goes, and release. Then brush the root, the end and the pole: the joints "
                      "between follow through a temporary IK. The objects' own keys do not change until Bake "
                      "Back")
    bl_idname = "motion_brush.ik"
    bl_label = "IK"
    bl_options: ClassVar = {'REGISTER', 'UNDO'}

    names: bpy.props.StringProperty(options={'SKIP_SAVE', 'HIDDEN'})  # root first, "\n" separated
    point: bpy.props.FloatVectorProperty(subtype='TRANSLATION', options={'SKIP_SAVE', 'HIDDEN'})  # where it let go

    @classmethod
    def poll(cls, context):
        """Only with the IK brush chosen; otherwise the click goes on to the brush stroke."""
        chosen = context.mode == 'OBJECT' and session_settings().brush == 'IK' and user_settings().space_switch
        return chosen

    def invoke(self, context, event):
        if not (context.region and context.region.type == 'WINDOW'):
            return {'CANCELLED'}
        self.region = context.region
        self.picked = {o: e for o, e in carriers(context.visible_objects).items() if o.select_get()}
        self.mouse = Vector((event.mouse_x - self.region.x, event.mouse_y - self.region.y))
        self.chain = []
        self.collect()
        self.handle = bpy.types.SpaceView3D.draw_handler_add(draw_ik, (self,), 'WINDOW', 'POST_PIXEL')
        context.workspace.status_text_set("IK: drag across the selected objects, root first, through the middle joints "
                                          "to the end, then on to where the pole should go  |  "
                                          "Esc / right-click cancel")
        context.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def collect(self):
        found = nearest(self.region, self.picked, self.mouse)
        if found and found not in self.chain:
            self.chain.append(found)

    def end(self, context):
        bpy.types.SpaceView3D.draw_handler_remove(self.handle, 'WINDOW')
        context.workspace.status_text_set(None)
        self.region.tag_redraw()

    def modal(self, context, event):
        if event.type in {'ESC', 'RIGHTMOUSE'}:
            self.end(context)
            return {'CANCELLED'}
        if event.type == 'MOUSEMOVE':
            self.mouse = Vector((event.mouse_x - self.region.x, event.mouse_y - self.region.y))
            self.collect()
            self.region.tag_redraw()
        elif event.type == 'LEFTMOUSE' and event.value == 'RELEASE':
            self.end(context)
            return self.finish(context)
        return {'RUNNING_MODAL'}

    def finish(self, context):
        if len(self.chain) < 3:
            self.report({'WARNING'}, "Drag across at least three selected objects: the root, a middle joint, the end")
            return {'CANCELLED'}
        self.point = released_point(self)
        self.names = "\n".join(o.name for o in self.chain)
        return self.execute(context)

    def execute(self, context):
        objects = [bpy.data.objects[n] for n in self.names.split("\n") if n]
        why = cannot_key(objects) or chain_refusal(context, objects)
        if why:
            self.report({'WARNING'}, why)  # before anything is made
            return {'CANCELLED'}
        warning = crowded([o for o, e in carriers(objects).items() if e is None])
        if warning:
            self.report({'WARNING'}, warning)
        empty = with_empties(context, objects)
        link, result = make_chain(context, [empty[o] for o in objects], Vector(self.point))
        if link is None:
            self.report({'WARNING'}, result)
            return {'CANCELLED'}
        root, end, pole = empty[objects[0]], empty[objects[-1]], link.target
        for o in context.view_layer.objects:  # the ones to brush
            o.select_set(o in (root, end, pole))
        context.view_layer.objects.active = end
        level = 'WARNING' if result > 1e-4 else 'INFO'
        joints = f"{len(objects)} joints, {len(objects) - 2} following"
        self.report({level}, f"IK: {joints}, what is shown changed at most {result:.6f}")
        return {'FINISHED'}
