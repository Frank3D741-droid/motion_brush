"""Keep the Motion Brush tool on when the mode changes between Object and Pose.

Blender remembers the active tool per mode, and this tool is registered once per mode: without this, choosing it in
Object Mode and switching to Pose Mode would leave Pose Mode on whatever tool it had (no Size / Strength / Brush
Options in the header, no brush). A mode change picks the tool of the new mode when the old mode had it active.

How: a msgbus subscription on Object.mode notifies a callback; the tool is set from a timer (a callback has no 3D View
context). msgbus subscriptions are lost when a file loads: a load_post handler subscribes again."""
import bpy
from bpy.app.handlers import persistent

PREFIX = "motion_brush."
MODES = ('OBJECT', 'POSE')
_owner = object()  # the msgbus subscription's owner
_state = {"mode": None}  # the mode seen at the last notification


def has_our_tool(workspace, mode):
    """A 3D View mode has Motion Brush as its active tool."""
    tool = workspace.tools.from_space_view3d_mode(mode, create=False)
    return bool(tool) and tool.idname.startswith(PREFIX)


def remember():
    """Timer (runs once): the mode now (register() and load_post run without a window in their context)."""
    _state["mode"] = bpy.context.mode if bpy.context.window else None


def choose_tool(context, mode):
    """Put the tool on in this mode, in the window's first 3D View."""
    area = next((a for a in context.window.screen.areas if a.type == 'VIEW_3D'), None)
    if not area:
        return
    region = next((r for r in area.regions if r.type == 'WINDOW'), None)
    if not region:
        return
    with context.temp_override(window=context.window, area=area, region=region):
        bpy.ops.wm.tool_set_by_id(name=PREFIX + mode.lower())


def follow():
    """Timer (runs once): put the tool on in the new mode when the previous mode had it active."""
    context = bpy.context
    previous, mode = _state["mode"], context.mode
    _state["mode"] = mode
    if context.window is None or previous == mode or {previous, mode} - set(MODES):
        return
    workspace = context.workspace
    if has_our_tool(workspace, previous) and not has_our_tool(workspace, mode):
        choose_tool(context, mode)


def on_mode_change():
    bpy.app.timers.register(follow, first_interval=0.0)


def subscribe():
    bpy.msgbus.clear_by_owner(_owner)
    bpy.msgbus.subscribe_rna(key=(bpy.types.Object, "mode"), owner=_owner, args=(), notify=on_mode_change)
    bpy.app.timers.register(remember, first_interval=0.0)


@persistent
def _on_load(*_):
    subscribe()


def register():
    subscribe()
    if _on_load not in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.append(_on_load)


def unregister():
    bpy.msgbus.clear_by_owner(_owner)
    if _on_load in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.remove(_on_load)
    for timer in (follow, remember):
        if bpy.app.timers.is_registered(timer):
            bpy.app.timers.unregister(timer)
