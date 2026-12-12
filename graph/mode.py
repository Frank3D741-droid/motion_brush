"""Brush Mode: switched on, the left button runs the current brush; the other keys are ordinary key map items
(keymap.py) that only act while it is on. Off, the Graph Editor is Blender's."""
import traceback
import types

import bpy
from mathutils import Vector

from ..hotkeys import goes_to_blender, pressed_item
from ..stroke_settings import stabilized
from .brushes import BRUSH_CLASSES
from .hints import draw_status
from .keys import key_snapshot, restore_keys
from .overlay import draw_brush
from .settings import settings, switched_on
from .table import DYNAMIC_TYPES, EASE_DIRECTIONS, EASE_TYPES, INVERSE, LINE_SIDES
from .view import curve_owners, display_mapping


# key: the one that leaves, for the status bar
STATE = types.SimpleNamespace(running=False, op=None, key='Z', stop=False, draw_handle=None)


def clear_stale_mode():
    """Remove what a mode that ended without leaving left behind: its brush ring drawing and the running flag."""
    if STATE.draw_handle:
        try:
            bpy.types.SpaceGraphEditor.draw_handler_remove(STATE.draw_handle, 'WINDOW')
        except ValueError:  # already gone
            pass
    STATE.draw_handle, STATE.running, STATE.op = None, False, None
    STATE.stop = False
    for workspace in bpy.data.workspaces:  # the key hints in the status bar
        workspace.status_text_set(None)


def redraw_graph_editors(context):
    for area in (a for a in context.screen.areas if a.type == 'GRAPH_EDITOR'):
        area.tag_redraw()
    if STATE.running:  # the key hints follow the settings
        context.workspace.status_text_set(draw_status)


def leave_brush_mode(preferences):
    """Switched off while brushing: the mode ends at its next event."""
    if not preferences.graph_brushes and STATE.running:
        STATE.stop = True


MODE = "motion_brush.graph_mode"  # as key map items name it; self.bl_idname is the RNA name instead


class MOTION_BRUSH_OT_graph_mode(bpy.types.Operator):
    bl_description = ("Switch brushing on or off. While on, dragging runs the current brush on the shown, "
                      "unlocked F-Curves and Shift+drag runs its opposite. Keys are listed in the Hotkeys panel")
    bl_idname = MODE
    bl_label = "Brush Mode"

    @classmethod
    def poll(cls, context):
        return switched_on() and context.area and context.area.type == 'GRAPH_EDITOR'

    def invoke(self, context, event):
        if STATE.running:  # the button while on: the mode ends at its next event
            STATE.stop = True
            return {'FINISHED'}
        clear_stale_mode()
        keymap = context.window_manager.keyconfigs.user.keymaps.get("Graph Editor")
        STATE.key = next((k.type for k in (keymap.keymap_items if keymap else ()) if k.idname == MODE), 'Z')
        self.area = context.area
        self.region = next(r for r in context.area.regions if r.type == 'WINDOW')
        self.mouse, self.stroking, self.invert, self.curves = None, False, False, []
        self.cursor = self.stroke = None  # the real mouse (self.mouse: the brush, lags with Stabilize); the brush object
        STATE.draw_handle = bpy.types.SpaceGraphEditor.draw_handler_add(draw_brush, (self,), 'WINDOW',
                                                                             'POST_PIXEL')
        STATE.running, STATE.op = True, self
        context.workspace.status_text_set(draw_status)
        context.window_manager.modal_handler_add(self)
        self.area.tag_redraw()
        return {'RUNNING_MODAL'}

    def finish(self, context):
        """Leave the mode: also in the middle of a stroke (after an error), which then gets its undo step."""
        if self.stroking:
            self.stroking = False
            if self.unfreeze:
                self.area.spaces.active.use_auto_normalization = True
            bpy.ops.ed.undo_push(message="Motion Brush Stroke")
        clear_stale_mode()
        self.area.tag_redraw()  # the curves without the ring
        return {'FINISHED'}

    def running_brush(self):
        """The brush a press starts (or the stroke runs): the current one, its opposite with Shift."""
        brush = settings().brush
        return INVERSE[brush] if self.invert else brush

    def local(self, event):
        """The mouse in the Graph Editor's curve region, or None when outside it."""
        r = self.region
        p = Vector((event.mouse_x - r.x, event.mouse_y - r.y))
        return p if 0 <= p.x < r.width and 0 <= p.y < r.height else None

    def next_easing(self, brush, direction):
        """Ease / Dynamic: the next Type (with Shift: the next Direction; the S Curve has none), kept for the next
        stroke; while drawing the preview follows."""
        s = settings()
        if direction and brush == 'EASE' and s.ease_type == 'S_CURVE':
            return
        prop = ("ease_" if brush == 'EASE' else "dynamic_") + ("direction" if direction else "type")
        items = EASE_DIRECTIONS if direction else EASE_TYPES if brush == 'EASE' else DYNAMIC_TYPES
        ids = [i[0] for i in items]
        setattr(s, prop, ids[(ids.index(getattr(s, prop)) + 1) % len(ids)])
        if self.stroking and self.stroke.line:
            self.stroke.move()
        redraw_graph_editors(bpy.context)

    def next_side(self):
        """Y Snap / Line Project: the next Side (kept for the next stroke), as Motion Brush's Line
        Project (sculpt's Gesture Straight Line flip)."""
        s, ids = settings(), [side[0] for side in LINE_SIDES]
        s.line_side = ids[(ids.index(s.line_side) + 1) % len(ids)]
        redraw_graph_editors(bpy.context)

    def end_stroke(self):
        self.stroking = False
        if self.unfreeze:  # Normalize follows the values again
            self.area.spaces.active.use_auto_normalization = True

    def modal(self, context, event):
        """Any error ends the mode cleanly (no stuck ring or frozen Normalize) and is reported."""
        if STATE.op is not self:  # not the mode that is on any more: end, never keep taking the left button
            return {'FINISHED'}
        try:
            return self.take(context, event)
        except Exception as error:
            traceback.print_exc()
            self.report({'ERROR'}, f"Motion Brush stopped: {error!r}")
            self.finish(context)
            return {'CANCELLED'}

    def take(self, context, event):
        if STATE.stop and not self.stroking:
            return self.finish(context)
        # its own key: switch off (passed on, it would only reach this operator's invoke)
        if not self.stroking and pressed_item(event, "Graph Editor", MODE):
            return {'RUNNING_MODAL'} if event.is_repeat else self.finish(context)
        s, inside = settings(), self.local(event)
        if inside is not None:
            self.cursor = inside
            self.mouse = stabilized(self.mouse, inside, s) if self.stroking else inside
        self.region.tag_redraw()
        if self.stroking:
            stroke = self.stroke
            if event.type == 'MOUSEMOVE':
                stroke.move()
            elif event.type in {'WHEELUPMOUSE', 'WHEELDOWNMOUSE'} and stroke.wheel(event.type == 'WHEELUPMOUSE', event.shift):
                redraw_graph_editors(context)
                return {'RUNNING_MODAL'}
            elif pressed_item(event, "Graph Editor", "motion_brush.graph_key_stabilize"):
                s.use_stabilize = not s.use_stabilize
            elif item := pressed_item(event, "Graph Editor", "motion_brush.graph_key_option"):
                stroke.option(item.properties.second)  # the same key as when not drawing
            elif event.type == 'LEFTMOUSE' and event.value == 'RELEASE':
                stroke.release()
                self.end_stroke()
                bpy.ops.ed.undo_push(message="Motion Brush Stroke")
            elif event.type in {'ESC', 'RIGHTMOUSE'} and event.value == 'PRESS':  # cancel: no change, no undo step
                for fc, snapshot in self.snapshots:
                    restore_keys(fc, snapshot)
                self.end_stroke()
                redraw_graph_editors(context)
            # the rest of a stroke is the brush's
            return {'PASS_THROUGH'} if goes_to_blender(event) else {'RUNNING_MODAL'}
        if event.type in {'MOUSEMOVE', 'LEFT_SHIFT', 'RIGHT_SHIFT'}:
            self.invert = event.shift  # the ring's color shows which brush a press starts
        # only the left button is taken: everything else goes on to the key maps (Space plays, right click selects)
        if (event.type != 'LEFTMOUSE' or event.value != 'PRESS' or event.ctrl or event.alt or event.oskey
                or inside is None):
            return {'PASS_THROUGH'}
        if event.type == 'LEFTMOUSE':
            space = self.area.spaces.active
            if space.use_normalization and not space.use_auto_normalization:  # frozen scales: not readable
                self.report({'WARNING'}, "Motion Brush: turn Auto Normalize on to brush with Normalize")
                return {'RUNNING_MODAL'}
            self.invert, self.stroking = event.shift, True
            # shown and not locked; read at every press (an undo in between replaces the curves)
            curves = list(context.editable_fcurves or ())
            owners = curve_owners(curves)
            self.curves = [(fc, display_mapping(fc, context, space.use_normalization, owners.get(fc.as_pointer())))
                           for fc in curves]
            # Normalize: hold the drawn scale still during the stroke, as Blender's own key transform does
            self.unfreeze = space.use_normalization
            space.use_auto_normalization = not self.unfreeze and space.use_auto_normalization
            self.stroke = BRUSH_CLASSES[self.running_brush()](self, self.invert)
            # a brush that writes only at the release has nothing to put back
            self.snapshots = ([(fc, key_snapshot(fc)) for fc, _ in self.curves]
                              if self.stroke.writes_during_drag else [])
            self.stroke.press()
        return {'RUNNING_MODAL'}


@bpy.app.handlers.persistent
def leave_before_load(*_):
    """Loading a file drops the modal operator without telling it."""
    clear_stale_mode()
