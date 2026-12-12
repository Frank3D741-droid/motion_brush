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


def active_tool_of(workspace, mode):
    """The idname of the tool a 3D View mode has active (None: none remembered)."""
    tool = workspace.tools.from_space_view3d_mode(mode, create=False)
    return tool.idname if tool else None


def remember():
    """Timer: the mode now (register() and load_post run without a window in their context). Runs once."""
    _state["mode"] = bpy.context.mode if bpy.context.window else None
    return None


def follow():
    """Timer: put the tool on in the new mode when the previous mode had it active. Returns None (runs once)."""
    context = bpy.context
    previous, mode = _state["mode"], context.mode
    _state["mode"] = mode
    if context.window is None or previous == mode or {previous, mode} - set(MODES):
        return None
    workspace = context.workspace
    if (active_tool_of(workspace, previous) or "").startswith(PREFIX) \
            and not (active_tool_of(workspace, mode) or "").startswith(PREFIX):
        area = next((a for a in context.window.screen.areas if a.type == 'VIEW_3D'), None)
        region = next((r for r in area.regions if r.type == 'WINDOW'), None) if area else None
        if region:
            with context.temp_override(window=context.window, area=area, region=region):
                bpy.ops.wm.tool_set_by_id(name=PREFIX + mode.lower())
    return None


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
