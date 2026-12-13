"""The FK brush: drag across the selected objects, the top one first (Chain: each goes under the one before), or click
the parent (Link: the other selected ones go under it). An object gets its World Transform empty (Same Place) when it
has none; a World Transform empty can be picked instead of its object, a bone only through its empty."""
from itertools import pairwise
from typing import ClassVar

import bpy
import gpu
from bpy_extras.view3d_utils import location_3d_to_region_2d
from gpu_extras.batch import batch_for_shader
from mathutils import Vector

from ..properties import session_settings, user_settings
from .fk import carriers, put_under, refusal, with_empties
from .setup import cannot_key, crowded

NEAR = 20  # pixels from an origin
CLICK = 5  # pixels the mouse may move for a click


def origin_on_screen(region, obj):
    point = location_3d_to_region_2d(region, region.data, obj.matrix_world.translation)
    return point


def nearest(region, objects, at):
    """The object whose origin is nearest to region point `at`, within NEAR pixels, or None."""
    seen = ((origin_on_screen(region, o), o) for o in objects)
    distances = (((p - at).length, o.name, o) for p, o in seen if p is not None)
    near = [found for found in distances if found[0] < NEAR]
    if not near:
        return None
    return min(near)[2]


def draw_chain(op):
    if bpy.context.region != op.region:
        return
    on_screen = [origin_on_screen(op.region, o) for o in op.chain]
    points = [p.to_3d() for p in (*on_screen, op.mouse) if p is not None]
    if len(op.chain) < 1 or len(points) < 2:
        return
    shader = gpu.shader.from_builtin('POLYLINE_UNIFORM_COLOR')
    shader.uniform_float("viewportSize", gpu.state.viewport_get()[2:])
    shader.uniform_float("lineWidth", 2.5)
    shader.uniform_float("color", (0.3, 0.55, 1.0, 0.9))
    batch_for_shader(shader, 'LINE_STRIP', {"pos": points}).draw(shader)


def parent_line(child, parent):
    return f"{child.name}\t{parent.name}"


class MOTION_BRUSH_OT_fk(bpy.types.Operator):
    bl_description = ("Chain: drag across the selected objects, the top one first: each goes under the one "
                      "before. Link: click the parent: the other selected ones go under it. Each gets a World "
                      "Transform empty if it has none; the objects' own keys do not change")
    bl_idname = "motion_brush.fk"
    bl_label = "FK"
    bl_options: ClassVar = {'REGISTER', 'UNDO'}

    pairs: bpy.props.StringProperty(options={'SKIP_SAVE', 'HIDDEN'})  # "child<TAB>parent" per line

    @classmethod
    def poll(cls, context):
        """Only with the FK brush chosen; otherwise the click goes on to the brush stroke."""
        chosen = context.mode == 'OBJECT' and session_settings().brush == 'FK' and user_settings().space_switch
        return chosen

    def invoke(self, context, event):
        if not (context.region and context.region.type == 'WINDOW'):
            return {'CANCELLED'}
        self.region = context.region
        self.visible = carriers(context.visible_objects)
        self.picked = {o: e for o, e in self.visible.items() if o.select_get()}
        self.mouse = self.press = Vector((event.mouse_x - self.region.x, event.mouse_y - self.region.y))
        self.chain, self.far = [], 0.0
        self.collect()
        self.handle = bpy.types.SpaceView3D.draw_handler_add(draw_chain, (self,), 'WINDOW', 'POST_PIXEL')
        context.workspace.status_text_set("FK: drag across the selected objects, the top one first (Chain), or click "
                                          "the parent (Link)  |  Esc / right-click cancel")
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
            self.far = max(self.far, (self.mouse - self.press).length)
            self.collect()
            self.region.tag_redraw()
        elif event.type == 'LEFTMOUSE' and event.value == 'RELEASE':
            self.end(context)
            return self.finish(context)
        return {'RUNNING_MODAL'}

    def clicked_pairs(self):
        """Link: [(child, clicked parent)], with a warning when there are none."""
        parent = nearest(self.region, self.visible, self.press)
        if not parent:
            self.report({'WARNING'}, "Click the parent: an object (not a camera or light)")
            return []
        pairs = [(o, parent) for o in self.picked if o != parent]
        if not pairs:
            self.report({'WARNING'}, "Select the children first, then click the parent")
        return pairs

    def dragged_pairs(self):
        """[(child, parent)] the gesture asks for: Chain for a drag over two or more, Link for a click."""
        if len(self.chain) > 1:
            chain_pairs = [(child, parent) for parent, child in pairwise(self.chain)]
            return chain_pairs
        if self.far < CLICK:
            return self.clicked_pairs()
        self.report({'WARNING'}, "Drag across at least two selected objects, the top one first")
        return []

    def finish(self, context):
        pairs = self.dragged_pairs()
        if not pairs:
            return {'CANCELLED'}
        self.pairs = "\n".join(parent_line(child, parent) for child, parent in pairs)
        return self.execute(context)

    def execute(self, context):
        names = [line.split("\t") for line in self.pairs.split("\n")]
        objects = list(dict.fromkeys(bpy.data.objects[n] for pair in names for n in pair))
        asked = {bpy.data.objects[child]: bpy.data.objects[parent] for child, parent in names}
        why = cannot_key(objects) or refusal(context, asked)
        if why:
            self.report({'WARNING'}, why)  # before anything is made
            return {'CANCELLED'}
        warning = crowded([o for o, e in carriers(objects).items() if e is None])
        if warning:
            self.report({'WARNING'}, warning)
        empty = with_empties(context, objects)
        relations = {empty[child]: empty[parent] for child, parent in asked.items()}
        why = put_under(context, relations)
        if why:
            self.report({'WARNING'}, why)
            return {'CANCELLED'}
        linked = ", ".join(f"{c.name} under {p.name}" for c, p in relations.items())
        self.report({'INFO'}, f"FK: {linked}")
        return {'FINISHED'}
