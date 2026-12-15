"""Brush Mode: switched on, the left button runs the current brush; the other keys are ordinary key map items
(keymap.py) that only act while it is on. Off, the Graph Editor is Blender's."""
import traceback
import types

import bpy
from mathutils import Vector

from ..pressed import goes_to_blender, pressed_item
from ..stroke_settings import stabilized
from .brushes import BRUSH_CLASSES
from .hints import draw_status
from .keys import key_snapshot, restore_keys
from .overlay import draw_brush
from .settings import cycle_setting, settings, switched_on
from .table import DYNAMIC_TYPES, EASE_DIRECTIONS, EASE_TYPES, INVERSE, LINE_SIDES
from .view import curve_owners, display_mapping

# key: the one that leaves, option_key: the Sub-brush's, both for the status bar
STATE = types.SimpleNamespace(running=False, op=None, key='Z', option_key='V', stop=False, draw_handle=None)
MODE = "motion_brush.graph_mode"  # as key map items name it; self.bl_idname is the RNA name instead
OPTION = "motion_brush.graph_key_option"


def remove_ring():
    if not STATE.draw_handle:
        return
    try:
        bpy.types.SpaceGraphEditor.draw_handler_remove(STATE.draw_handle, 'WINDOW')
    except ValueError:  # already gone
        pass


def clear_stale_mode():
    """Remove what a mode that ended without leaving left behind: its brush ring drawing and the running flag."""
    was_on = STATE.running
    remove_ring()
    STATE.draw_handle, STATE.running, STATE.op = None, False, None
    STATE.stop = False
    if was_on:  # only a running mode set the key hints in the status bar (a window without one cannot clear them)
        for workspace in bpy.data.workspaces:
            workspace.status_text_set(None)


def redraw_graph_editors(context):
    for area in context.screen.areas:
        if area.type == 'GRAPH_EDITOR':
            area.tag_redraw()
    if STATE.running:  # the key hints follow the settings
        context.workspace.status_text_set(draw_status)


def leave_brush_mode(preferences):
    """Switched off while brushing: the mode ends at its next event."""
    if not preferences.graph_brushes and STATE.running:
        STATE.stop = True


def user_key(context, idname, default):
    """The key the user set for an item of the Graph Editor key map. Read when the mode starts, not while drawing."""
    keymap = context.window_manager.keyconfigs.user.keymaps.get("Graph Editor")
    items = keymap.keymap_items if keymap else ()
    key = next((item.type for item in items if item.idname == idname), default)
    return key


def shown_curves(context, normalized):
    """[(curve, display mapping)] of the shown, unlocked F-Curves."""
    curves = list(context.editable_fcurves or ())
    owners = curve_owners(curves)

    def mapping(fc):
        drawn = display_mapping(fc, context, normalized, owners.get(fc.as_pointer()))
        return drawn

    return [(fc, mapping(fc)) for fc in curves]


def starts_stroke(event, inside):
    """Only a plain or Shift left press in the curve region is taken: everything else goes on to the key maps (Space
    plays, right click selects)."""
    modified = event.ctrl or event.alt or event.oskey
    plain_press = event.type == 'LEFTMOUSE' and event.value == 'PRESS' and not modified and inside is not None
    return plain_press


class MOTION_BRUSH_OT_graph_mode(bpy.types.Operator):
    bl_description = ("Switch brushing on or off. While on, dragging runs the current brush on the shown, "
                      "unlocked F-Curves and an Invert drag runs its opposite. Keys are set in Preferences > Keymap")
    bl_idname = MODE
    bl_label = "Brush Mode"

    @classmethod
    def poll(cls, context):
        in_graph_editor = switched_on() and context.area and context.area.type == 'GRAPH_EDITOR'
        return in_graph_editor

    def invoke(self, context, event):
        if STATE.running:  # the button while on: the mode ends at its next event
            STATE.stop = True
            return {'FINISHED'}
        clear_stale_mode()
        STATE.key = user_key(context, MODE, 'Z')
        STATE.option_key = user_key(context, OPTION, 'V')
        self.area = context.area
        self.region = next(r for r in context.area.regions if r.type == 'WINDOW')
        self.mouse, self.stroking, self.invert, self.curves = None, False, False, []
        self.cursor = self.stroke = None  # the real mouse (self.mouse is the brush: it lags with Stabilize)
        STATE.draw_handle = bpy.types.SpaceGraphEditor.draw_handler_add(draw_brush, (self,), 'WINDOW', 'POST_PIXEL')
        STATE.running, STATE.op = True, self
        context.workspace.status_text_set(draw_status)
        context.window_manager.modal_handler_add(self)
        self.area.tag_redraw()
        return {'RUNNING_MODAL'}

    def finish(self, context):
        """Leave the mode: also in the middle of a stroke (after an error), which then gets its undo step."""
        if self.stroking:
            self.end_stroke()
            bpy.ops.ed.undo_push(message="Motion Brush Stroke")
        clear_stale_mode()
        self.area.tag_redraw()  # the curves without the ring
        return {'FINISHED'}

    def running_brush(self):
        """The brush a press starts (or the stroke runs): the current one, its opposite with invert."""
        brush = settings().brush
        return INVERSE[brush] if self.invert else brush

    def local(self, event):
        """The mouse in the Graph Editor's curve region, or None when outside it."""
        r = self.region
        p = Vector((event.mouse_x - r.x, event.mouse_y - r.y))
        point = p if 0 <= p.x < r.width and 0 <= p.y < r.height else None
        return point

    # ---- the Sub-brush key

    def next_easing(self, brush, direction):
        """Ease / Dynamic: the next Type (with Shift: the next Direction; the S Curve has none), kept for the next
        stroke; while drawing the preview follows."""
        if direction and brush == 'EASE' and settings().ease_type == 'S_CURVE':
            return
        kind = "ease" if brush == 'EASE' else "dynamic"
        if direction:
            cycle_setting(f"{kind}_direction", EASE_DIRECTIONS)
        else:
            cycle_setting(f"{kind}_type", EASE_TYPES if brush == 'EASE' else DYNAMIC_TYPES)
        if self.stroking and self.stroke.line:
            self.stroke.move()
        redraw_graph_editors(bpy.context)

    def next_side(self):
        """Y Snap / Line Project: the next Side (kept for the next stroke), as Motion Brush's Line Project (sculpt's
        Gesture Straight Line flip)."""
        cycle_setting("line_side", LINE_SIDES)
        redraw_graph_editors(bpy.context)

    # ---- events

    def modal(self, context, event):
        """Any error ends the mode cleanly (no stuck ring or frozen Normalize) and is reported."""
        if STATE.op is not self:  # not the mode that is on any more: end, never keep taking the left button
            return {'FINISHED'}
        try:
            return self.take(context, event)
        except Exception as error:  # noqa: BLE001 -- whatever fails, the mode must not stay stuck; printed below
            traceback.print_exc()
            self.report({'ERROR'}, f"Motion Brush stopped: {error!r}")
            self.finish(context)
            return {'CANCELLED'}

    def take(self, context, event):
        if STATE.stop and not self.stroking:
            return self.finish(context)
        # its own key: switch off (passed on, it would only reach this operator's invoke)
        if not self.stroking and pressed_item(event, "Graph Editor", MODE):
            answer = {'RUNNING_MODAL'} if event.is_repeat else self.finish(context)
            return answer
        inside = self.local(event)
        if inside is not None:
            self.cursor = inside
            self.mouse = stabilized(self.mouse, inside, settings()) if self.stroking else inside
        self.region.tag_redraw()
        if self.stroking:
            return self.take_while_stroking(context, event)
        return self.take_while_waiting(context, event, inside)

    def take_while_stroking(self, context, event):
        """The rest of a stroke is the brush's."""
        stroke, s = self.stroke, settings()
        wheel = event.type in {'WHEELUPMOUSE', 'WHEELDOWNMOUSE'}
        if event.type == 'MOUSEMOVE':
            stroke.move()
        elif wheel and stroke.wheel(event.type == 'WHEELUPMOUSE', event.shift):
            redraw_graph_editors(context)
            return {'RUNNING_MODAL'}
        elif pressed_item(event, "Graph Editor", "motion_brush.graph_key_stabilize"):
            s.use_stabilize = not s.use_stabilize
        elif item := pressed_item(event, "Graph Editor", OPTION):
            stroke.option(item.properties.second)  # the same key as when not drawing
        elif event.type == 'LEFTMOUSE' and event.value == 'RELEASE':
            self.commit_stroke()
        elif event.type in {'ESC', 'RIGHTMOUSE'} and event.value == 'PRESS':
            self.cancel_stroke(context)
        answer = {'PASS_THROUGH'} if goes_to_blender(event) else {'RUNNING_MODAL'}
        return answer

    def take_while_waiting(self, context, event, inside):
        if event.type in {'MOUSEMOVE', 'LEFT_SHIFT', 'RIGHT_SHIFT'}:
            self.invert = event.shift  # the ring's color shows which brush a press starts
        if not starts_stroke(event, inside):
            return {'PASS_THROUGH'}
        self.start_stroke(context, event)
        return {'RUNNING_MODAL'}

    # ---- one stroke

    def start_stroke(self, context, event):
        space = self.area.spaces.active
        if space.use_normalization and not space.use_auto_normalization:  # frozen scales: not readable
            self.report({'WARNING'}, "Motion Brush: turn Auto Normalize on to brush with Normalize")
            return
        self.invert, self.stroking = event.shift, True
        # shown and not locked; read at every press (an undo in between replaces the curves)
        self.curves = shown_curves(context, space.use_normalization)
        # Normalize: hold the drawn scale still during the stroke, as Blender's own key transform does
        self.unfreeze = space.use_normalization
        space.use_auto_normalization = not self.unfreeze and space.use_auto_normalization
        self.stroke = BRUSH_CLASSES[self.running_brush()](self, self.invert)
        # a brush that writes only at the release has nothing to put back
        self.snapshots = []
        if self.stroke.writes_during_drag:
            self.snapshots = [(fc, key_snapshot(fc)) for fc, _ in self.curves]
        self.stroke.press()

    def end_stroke(self):
        self.stroking = False
        if self.unfreeze:  # Normalize follows the values again
            self.area.spaces.active.use_auto_normalization = True

    def commit_stroke(self):
        self.stroke.release()
        self.end_stroke()
        bpy.ops.ed.undo_push(message="Motion Brush Stroke")

    def cancel_stroke(self, context):
        """No change, no undo step."""
        for fc, snapshot in self.snapshots:
            restore_keys(fc, snapshot)
        self.end_stroke()
        redraw_graph_editors(context)


@bpy.app.handlers.persistent
def leave_before_load(*_):
    """Loading a file drops the modal operator without telling it."""
    clear_stale_mode()
