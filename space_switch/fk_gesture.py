"""The FK brush: drag across the selected objects, the top one first (Chain: each goes under the one before), or click
the parent (Link: the other selected ones go under it). An object gets its World Transform empty (Same Place) when it has
none; a World Transform empty can be picked instead of its object, a bone only through its empty."""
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


def nearest(region, objects, at):
    """The object whose origin is nearest to region point `at`, within NEAR pixels, or None."""
    seen = ((location_3d_to_region_2d(region, region.data, o.matrix_world.translation), o) for o in objects)
    near = [((p - at).length, o.name, o) for p, o in seen if p is not None and (p - at).length < NEAR]
    return min(near)[2] if near else None


def draw_chain(op):
    if bpy.context.region != op.region:
        return
    points = [location_3d_to_region_2d(op.region, op.region.data, o.matrix_world.translation) for o in op.chain]
    points = [p.to_3d() for p in (*points, op.mouse) if p is not None]
    if len(op.chain) < 1 or len(points) < 2:
        return
    shader = gpu.shader.from_builtin('POLYLINE_UNIFORM_COLOR')
    shader.uniform_float("viewportSize", gpu.state.viewport_get()[2:])
    shader.uniform_float("lineWidth", 2.5)
    shader.uniform_float("color", (0.3, 0.55, 1.0, 0.9))
    batch_for_shader(shader, 'LINE_STRIP', {"pos": points}).draw(shader)


class MOTION_BRUSH_OT_fk(bpy.types.Operator):
    bl_description = ("Chain: drag across the selected objects, the top one first: each goes under the one "
                      "before. Link: click the parent: the other selected ones go under it. Each gets a World "
                      "Transform empty if it has none; the objects' own keys do not change")
    bl_idname = "motion_brush.fk"
    bl_label = "FK"
    bl_options = {'REGISTER', 'UNDO'}

    pairs: bpy.props.StringProperty(options={'SKIP_SAVE', 'HIDDEN'})  # "child<TAB>parent" per line

    @classmethod
    def poll(cls, context):
        """Only with the FK brush chosen; otherwise the click goes on to the brush stroke."""
        return context.mode == 'OBJECT' and session_settings().brush == 'FK' and user_settings().space_switch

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

    def finish(self, context):
        if len(self.chain) > 1:
            pairs = [(c, p) for p, c in zip(self.chain, self.chain[1:])]
        elif self.far < CLICK:
            parent = nearest(self.region, self.visible, self.press)
            pairs = [(o, parent) for o in self.picked if parent and o != parent]
            if not parent:
                self.report({'WARNING'}, "Click the parent: an object (not a camera or light)")
            elif not pairs:
                self.report({'WARNING'}, "Select the children first, then click the parent")
        else:
            pairs = []
            self.report({'WARNING'}, "Drag across at least two selected objects, the top one first")
        if not pairs:
            return {'CANCELLED'}
        self.pairs = "\n".join(f"{c.name}\t{p.name}" for c, p in pairs)
        return self.execute(context)

    def execute(self, context):
        names = [l.split("\t") for l in self.pairs.split("\n")]
        objects = list(dict.fromkeys(bpy.data.objects[n] for pair in names for n in pair))
        if why := cannot_key(objects) or refusal(context, {bpy.data.objects[c]: bpy.data.objects[p] for c, p in names}):
            self.report({'WARNING'}, why)  # before anything is made
            return {'CANCELLED'}
        if warning := crowded([o for o, e in carriers(objects).items() if e is None]):
            self.report({'WARNING'}, warning)
        empty = with_empties(context, objects)
        relations = {empty[bpy.data.objects[c]]: empty[bpy.data.objects[p]] for c, p in names}
        why = put_under(context, relations)
        if why:
            self.report({'WARNING'}, why)
            return {'CANCELLED'}
        self.report({'INFO'}, "FK: " + ", ".join(f"{c.name} under {p.name}" for c, p in relations.items()))
        return {'FINISHED'}
