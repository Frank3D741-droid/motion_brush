"""The Motion Brush tool's key map: every key it binds, and how the Hotkeys panel names and orders them.

While the tool is active (Object or Pose Mode; it registers one key map per mode, see ui.make_tool):

    drag                  stroke with the current brush (Space Switch brushes: the drag of their empty)
    Shift + drag          the brush's opposite (invert)
    Alt + 1 .. 0, M       sculpting brush, most used first: 1 Grab, 2 Complex, 3 Slide Nudge, 4 Relax, 5 Extend,
                          6 Trim, 7 Simplify, 8 Line Project, 9 Twist, 0 Curve Project, M Mask
    E                     Aim brush
    Shift + Alt + 1 .. 4  Select Empties, World Transform, FK, IK
    (no key)              Smooth, Randomize, Overshoot, Slide Grab, Slide Pinch, Pinch, World Location
    F / Shift + F         Size / Strength (Blender's radial control)
    V                     the current brush's option: Nudge Direction, Twist Side, Pinch Target, Curve / Line Side
    Shift + S             Stabilize Stroke on / off (as Sculpt, Weight / Vertex / Image Paint)
    Shift + Alt + B       Bake Back (Space Switch preference)

V is not used by Blender in Object or Pose Mode. Shift + S is Blender's Snap pie there: this tool takes it, for
Stabilize Stroke as the paint modes do, only while it is the active tool. Changing a key: edit the line here, or in
the sidebar tab's Hotkeys panel.
"""
from .constants import BRUSHES, ONLY_WITH_SPACE_SWITCH
from .runs import groups


def tool_keymap_name(mode):
    return f"3D View Tool: {mode.title()}, Motion Brush"  # the key map register_tool() makes per mode


def item(idname, event, properties=None, value='PRESS', **modifiers):
    """One entry of a tool's bl_keymap."""
    extra = {"properties": list(properties.items())} if properties else None
    press = {"type": event, "value": value, **modifiers}
    return idname, press, extra


def preference_path(name):
    return f'preferences.addons["{__package__}"].preferences.{name}'


def radial(prop, **modifiers):
    target = {"data_path_primary": preference_path(prop)}
    return item("wm.radial_control", 'F', target, **modifiers)


ALT, SHIFT_ALT = {"alt": True}, {"shift": True, "alt": True}
UNBOUND = ('SMOOTH', 'RANDOMIZE', 'OVERSHOOT', 'SLIDE_GRAB', 'SLIDE_PINCH', 'PINCH', 'WORLD_LOCATION')

# (key, modifiers, brush), most used first. A number alone turns the viewport with Emulate Numpad, hence Alt.
BRUSH_KEYS = (
    ('ONE', ALT, 'GRAB'), ('TWO', ALT, 'COMPLEX'), ('THREE', ALT, 'SLIDE_NUDGE'), ('FOUR', ALT, 'RELAX'),
    ('FIVE', ALT, 'EXTEND'), ('SIX', ALT, 'TRIM'), ('SEVEN', ALT, 'SIMPLIFY'), ('EIGHT', ALT, 'LINE_PROJECT'),
    ('NINE', ALT, 'TWIST'), ('ZERO', ALT, 'CURVE_PROJECT'), ('M', {}, 'MASK'),
    ('E', {}, 'AIM'),
    ('ONE', SHIFT_ALT, 'SELECT_EMPTIES'), ('TWO', SHIFT_ALT, 'WORLD_TRANSFORM'), ('THREE', SHIFT_ALT, 'FK'),
    ('FOUR', SHIFT_ALT, 'IK'),
    *(('NONE', {}, brush) for brush in UNBOUND),
)

# the tool's bl_keymap; the first matching item wins
KEYMAP = (
    # first: with the Aim brush the click is a drag of the aim point (its poll passes the click on otherwise)
    item("motion_brush.space_switch_drag", 'LEFTMOUSE'),
    item("motion_brush.fk", 'LEFTMOUSE'),
    item("motion_brush.ik", 'LEFTMOUSE'),
    item("motion_brush.select_empties", 'LEFTMOUSE'),
    item("motion_brush.select_empties", 'LEFTMOUSE', {"subtract": True}, shift=True),
    item("motion_brush.space_switch_bake_back", 'B', shift=True, alt=True),
    item("motion_brush.stroke", 'LEFTMOUSE'),
    item("motion_brush.stroke", 'LEFTMOUSE', {"invert": True}, shift=True),
    item("motion_brush.hover", 'MOUSEMOVE', value='ANY'),
    item("motion_brush.cycle_option", 'V'),
    # read by the Space Switch drag (it never runs as an operator: the wheel zooms the view otherwise)
    item("motion_brush.empty_size_step", 'WHEELUPMOUSE', {"factor": 1.1}),
    item("motion_brush.empty_size_step", 'WHEELDOWNMOUSE', {"factor": 1 / 1.1}),
    item("wm.context_toggle", 'S', {"data_path": preference_path("use_stabilize")}, shift=True),
    radial("size"),
    radial("strength", shift=True),
    *(item("motion_brush.set", key, {"brush": brush}, **modifiers) for key, modifiers, brush in BRUSH_KEYS),
)

OPTION_LABEL = "Brush Option"  # short: a row of the Hotkeys panel. Per brush: see the operator's tooltip
BRUSH_NAMES = {brush[0]: brush[1] for brush in BRUSHES}


def kmi_label(kmi):
    """Display name of one of the tool's key map items (the Hotkeys panel)."""
    props = kmi.properties
    match kmi.idname:
        case "motion_brush.set":
            return BRUSH_NAMES.get(props.brush, kmi.name)
        case "motion_brush.space_switch_bake_back":
            return "Bake Back"
        case "motion_brush.space_switch_drag":
            return "Space Switch Drag"
        case "motion_brush.fk":
            return "FK Drag"
        case "motion_brush.ik":
            return "IK Drag"
        case "motion_brush.empty_size_step":
            change = "larger" if props.factor > 1 else "smaller"
            return f"Empty Size, while dragging a Space Switch ({change})"
        case "motion_brush.select_empties":
            name = "Select Empties (Remove)" if props.subtract else "Select Empties"
            return name
        case "motion_brush.cycle_option":
            return OPTION_LABEL
        case "motion_brush.stroke":
            return "Stroke (Invert)" if props.invert else "Stroke"
        case "wm.context_toggle" if props.data_path.endswith(".use_stabilize"):
            return "Stabilize Stroke"
        case "wm.radial_control":
            is_size = props.data_path_primary.endswith(".size")
            return "Size" if is_size else "Strength"
        case _:
            return kmi.name


SPACE_SWITCH_KEYS = {
    "motion_brush.space_switch_drag", "motion_brush.fk", "motion_brush.ik", "motion_brush.select_empties",
    "motion_brush.space_switch_bake_back", "motion_brush.empty_size_step",
}

# the Hotkeys panel's groups, a gap between them: 0 the stroke, 1 the settings of the current brush (all others),
# 2 Space Switch, 3 choosing a brush
GROUPS = {"motion_brush.stroke": 0, "motion_brush.set": 3, **dict.fromkeys(SPACE_SWITCH_KEYS, 2)}


def kmi_group(kmi):
    return GROUPS.get(kmi.idname, 1)


def belongs_to_space_switch(kmi):
    """The item is one of Space Switch's own keys, or chooses one of its brushes."""
    chooses_its_brush = kmi.idname == "motion_brush.set" and kmi.properties.brush in ONLY_WITH_SPACE_SWITCH
    if kmi.idname in SPACE_SWITCH_KEYS:
        return True
    return chooses_its_brush


def hotkey_rows(items, space_switch):
    """The Hotkeys panel's groups: Space Switch's keys only while its preference is on (hidden, not greyed out)."""
    shown = (kmi for kmi in items if space_switch or not belongs_to_space_switch(kmi))
    return grouped_by_name(shown)


def grouped_by_name(items):
    """The Hotkeys panel's rows: one list per group, each by the name shown, A to Z."""
    ordered = sorted(items, key=lambda kmi: (kmi_group(kmi), kmi_label(kmi).casefold()))
    return groups(ordered, kmi_group)
