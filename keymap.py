"""The Motion Brush tool's key map, in one place: every key it binds, and how the Hotkeys panel names and orders
them.

While the tool is the active tool (Object or Pose Mode; the tool registers its own key map per mode, see ui.make_tool):

    drag                         stroke with the current brush (Space Switch brushes: the drag of their empty)
    Shift + drag                 the brush's opposite (invert)
    Alt + 1 .. 0, M              sculpting brush, most used first: 1 Grab, 2 Complex, 3 Slide Nudge, 4 Relax, 5 Extend,
                                 6 Trim, 7 Simplify, 8 Line Project, 9 Twist, 0 Curve Project, M Mask
    E                            Aim brush
    Shift + Alt + 1 .. 4         Select Empties, World Transform, FK, IK
    (no key)                     Smooth, Randomize, Overshoot, Slide Grab, Slide Pinch, Pinch, World Location: set one
                                 in the Hotkeys panel
    F / Shift + F                Size / Strength (Blender's radial control)
    V                            the current brush's option: Slide Nudge Direction, Twist Side, Pinch Target, Curve / Line Side
    Shift + S                    Stabilize Stroke on / off (as Sculpt, Weight / Vertex / Image Paint)
    Shift + Alt + B              Bake Back (Space Switch preference)

V is not used by Blender in Object or Pose Mode. Shift + S is Blender's Snap pie there: this tool takes it, for
Stabilize Stroke as the paint modes do, only while it is the active tool. Changing a key: edit the line here, or in
the sidebar tab's Hotkeys panel.
"""
from .constants import BRUSHES, ONLY_WITH_SPACE_SWITCH
from .runs import runs_where


def tool_keymap_name(mode):
    return f"3D View Tool: {mode.title()}, Motion Brush"  # the keymap register_tool() makes per mode


def radial(prop, **mods):
    return ("wm.radial_control", {"type": 'F', "value": 'PRESS', **mods},
            {"properties": [("data_path_primary", f'preferences.addons["{__package__}"].preferences.{prop}')]})


ALT, SHIFT_ALT = {"alt": True}, {"shift": True, "alt": True}
# (key, modifiers, brush), most used first: Alt + number for the sculpting brushes (a number alone turns the viewport
# with Emulate Numpad), Shift + Alt + number for the Space Switch ones. 'NONE' = no key until the user sets one in the
# Hotkeys panel.
BRUSH_KEYS = (
    ('ONE', ALT, 'GRAB'), ('TWO', ALT, 'COMPLEX'), ('THREE', ALT, 'SLIDE_NUDGE'), ('FOUR', ALT, 'RELAX'),
    ('FIVE', ALT, 'EXTEND'), ('SIX', ALT, 'TRIM'), ('SEVEN', ALT, 'SIMPLIFY'), ('EIGHT', ALT, 'LINE_PROJECT'),
    ('NINE', ALT, 'TWIST'), ('ZERO', ALT, 'CURVE_PROJECT'), ('M', {}, 'MASK'),
    ('E', {}, 'AIM'),
    ('ONE', SHIFT_ALT, 'SELECT_EMPTIES'), ('TWO', SHIFT_ALT, 'WORLD_TRANSFORM'), ('THREE', SHIFT_ALT, 'FK'),
    ('FOUR', SHIFT_ALT, 'IK'),
    *(('NONE', {}, brush) for brush in ('SMOOTH', 'RANDOMIZE', 'OVERSHOOT', 'SLIDE_GRAB', 'SLIDE_PINCH', 'PINCH',
                                        'WORLD_LOCATION')),
)

# (operator, key, properties): bl_keymap of the tool; the first matching item wins
KEYMAP = (
    # first: with the Aim brush the click is a drag of the aim point (its poll passes the click on otherwise)
    ("motion_brush.space_switch_drag", {"type": 'LEFTMOUSE', "value": 'PRESS'}, None),
    ("motion_brush.fk", {"type": 'LEFTMOUSE', "value": 'PRESS'}, None),
    ("motion_brush.ik", {"type": 'LEFTMOUSE', "value": 'PRESS'}, None),
    ("motion_brush.select_empties", {"type": 'LEFTMOUSE', "value": 'PRESS'}, None),
    ("motion_brush.select_empties", {"type": 'LEFTMOUSE', "value": 'PRESS', "shift": True},
     {"properties": [("subtract", True)]}),
    ("motion_brush.space_switch_bake_back", {"type": 'B', "value": 'PRESS', "shift": True, "alt": True}, None),
    ("motion_brush.stroke", {"type": 'LEFTMOUSE', "value": 'PRESS'}, None),
    ("motion_brush.stroke", {"type": 'LEFTMOUSE', "value": 'PRESS', "shift": True},
     {"properties": [("invert", True)]}),
    ("motion_brush.hover", {"type": 'MOUSEMOVE', "value": 'ANY'}, None),
    ("motion_brush.cycle_option", {"type": 'V', "value": 'PRESS'}, None),
    # read by the Space Switch drag (it never runs as an operator: the wheel zooms the view otherwise)
    ("motion_brush.empty_size_step", {"type": 'WHEELUPMOUSE', "value": 'PRESS'}, {"properties": [("factor", 1.1)]}),
    ("motion_brush.empty_size_step", {"type": 'WHEELDOWNMOUSE', "value": 'PRESS'}, {"properties": [("factor", 1 / 1.1)]}),
    ("wm.context_toggle", {"type": 'S', "value": 'PRESS', "shift": True},
     {"properties": [("data_path", f'preferences.addons["{__package__}"].preferences.use_stabilize')]}),
    radial("size"),
    radial("strength", shift=True),
    *(("motion_brush.set", {"type": key, "value": 'PRESS', **modifiers}, {"properties": [("brush", brush)]})
      for key, modifiers, brush in BRUSH_KEYS),
)

OPTION_LABEL = "Brush Option"  # what it changes per brush is in the operator's tooltip: a row of the Hotkeys panel is short


def kmi_label(kmi):
    """Display name of one of the tool's key map items (the Hotkeys panel)."""
    if kmi.idname == "motion_brush.set":
        return next((b[1] for b in BRUSHES if b[0] == kmi.properties.brush), kmi.name)
    if kmi.idname == "motion_brush.space_switch_bake_back":
        return "Bake Back"
    if kmi.idname == "motion_brush.space_switch_drag":
        return "Space Switch Drag"
    if kmi.idname == "motion_brush.fk":
        return "FK Drag"
    if kmi.idname == "motion_brush.ik":
        return "IK Drag"
    if kmi.idname == "motion_brush.empty_size_step":
        return "Empty Size, while dragging a Space Switch (" + ("larger" if kmi.properties.factor > 1 else "smaller") + ")"
    if kmi.idname == "motion_brush.select_empties":
        return "Select Empties (Remove)" if kmi.properties.subtract else "Select Empties"
    if kmi.idname == "motion_brush.cycle_option":
        return OPTION_LABEL
    if kmi.idname == "wm.context_toggle" and kmi.properties.data_path.endswith(".use_stabilize"):
        return "Stabilize Stroke"
    if kmi.idname == "wm.radial_control":
        return "Size" if kmi.properties.data_path_primary.endswith(".size") else "Strength"
    if kmi.idname == "motion_brush.stroke":
        return "Stroke (Invert)" if kmi.properties.invert else "Stroke"
    return kmi.name


SPACE_SWITCH_KEYS = {"motion_brush.space_switch_drag", "motion_brush.fk", "motion_brush.ik", "motion_brush.select_empties",
                     "motion_brush.space_switch_bake_back", "motion_brush.empty_size_step"}


def kmi_group(kmi):
    """The Hotkeys panel's groups, a gap between them: 0 the stroke, 1 the settings of the current brush, 2 Space
    Switch, 3 choosing a brush."""
    if kmi.idname == "motion_brush.stroke":
        return 0
    if kmi.idname == "motion_brush.set":
        return 3
    return 2 if kmi.idname in SPACE_SWITCH_KEYS else 1


def belongs_to_space_switch(kmi):
    """The item is one of Space Switch's own keys, or chooses one of its brushes."""
    return kmi.idname in SPACE_SWITCH_KEYS or (kmi.idname == "motion_brush.set" and kmi.properties.brush in ONLY_WITH_SPACE_SWITCH)


def hotkey_rows(items, space_switch):
    """The Hotkeys panel's groups: Space Switch's keys only while its preference is on (hidden, not greyed out)."""
    return grouped_by_name(k for k in items if space_switch or not belongs_to_space_switch(k))


def grouped_by_name(items):
    """The Hotkeys panel's rows: one list per group, each by the name shown, A to Z."""
    ordered = sorted(items, key=lambda kmi: (kmi_group(kmi), kmi_label(kmi).casefold()))
    return [rows for _, rows in runs_where(ordered, kmi_group)]
