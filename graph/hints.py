"""The status bar's key hints for the current brush."""
import bpy

from .brushes import EASINGS, SIDED, SIZELESS
from .brushes.ease import easing_params
from .settings import settings
from .table import (
    BRUSH_INDEX,
    BRUSHES,
    DRAW_DIRECTIONS,
    DYNAMIC_TYPES,
    EASE_DIRECTIONS,
    EASE_TYPES,
    INVERSE,
    LINE_SIDES,
)


def brush_name(brush):
    return BRUSHES[BRUSH_INDEX[brush]][1]


def label(items, ident):
    text = next(item[1] for item in items if item[0] == ident)
    return text


def easing_hints(s, brush):
    """Ease / Dynamic: Type, Direction and the wheel's parameters."""
    if brush == 'EASE':
        types, kind, direction = EASE_TYPES, s.ease_type, s.ease_direction
    else:
        types, kind, direction = DYNAMIC_TYPES, s.dynamic_type, s.dynamic_direction
    hints = [(('EVENT_V',), "Type: " + label(types, kind))]
    if not (brush == 'EASE' and kind == 'S_CURVE'):
        hints.append((('EVENT_SHIFT', 'EVENT_V'), "Direction: " + label(EASE_DIRECTIONS, direction)))
    for i, (name, text, _, _) in enumerate(easing_params(s, brush)):
        icons = ('EVENT_SHIFT', 'MOUSE_MMB_SCROLL') if i else ('MOUSE_MMB_SCROLL',)
        hints.append((icons, f"{text}: {getattr(s, name):.2f} (while drawing)"))
    return hints


def option_hints(s, brush):
    """The keys that depend on the brush."""
    hints = []
    if brush == 'DRAW':
        hints.append((('EVENT_V',), "Direction: " + label(DRAW_DIRECTIONS, s.draw_direction)))
    if brush in SIDED:
        hints.append((('EVENT_V',), "Side: " + label(LINE_SIDES, s.line_side)))
    elif brush in EASINGS:
        hints += easing_hints(s, brush)
    elif brush not in SIZELESS:
        hints += [(('EVENT_F',), "Size"), (('EVENT_SHIFT', 'EVENT_F'), "Strength")]
    return hints


def status_hints(s):
    """[(icons, text)] of the keys the current brush uses, with what they are set to now (the status bar, as Blender's
    modal operators show theirs). The last one is the key that leaves."""
    brush = s.brush
    drag = (('MOUSE_LMB_DRAG',), brush_name(brush))
    opposite = (('EVENT_SHIFT',), "Opposite: " + brush_name(INVERSE[brush]))
    hints = [drag, opposite, *option_hints(s, brush), (('EVENT_Z',), "Leave")]
    return hints


def option_key(context):
    """The key the user set for the Brush Option."""
    items = context.window_manager.keyconfigs.user.keymaps["Graph Editor"].keymap_items
    key = next((item.type for item in items if item.idname == "motion_brush.graph_key_option"), 'V')
    return key


def renamed(icons, old, new):
    return tuple(new if icon == old else icon for icon in icons)


def with_user_keys(context, hints):
    """The hints with the keys the user chose instead of the defaults."""
    from .mode import STATE  # mode imports this module
    known = bpy.types.UILayout.bl_rna.functions['label'].parameters['icon'].enum_items
    leave = f'EVENT_{STATE.key}'
    if leave in known:
        hints[-1] = ((leave,), hints[-1][1])
    option = f'EVENT_{option_key(context)}'
    if option not in known:
        return hints
    replaced = [(renamed(icons, 'EVENT_V', option), text) for icons, text in hints]
    return replaced


def known_icon(icon, known):
    return icon if icon in known else 'MOUSE_MMB'  # 4.2 has no wheel icon


def draw_status(header, context):
    known = bpy.types.UILayout.bl_rna.functions['label'].parameters['icon'].enum_items
    for icons, text in with_user_keys(context, status_hints(settings())):
        icons = [known_icon(icon, known) for icon in icons]
        for icon in icons[:-1]:
            header.layout.label(text="", icon=icon)
        header.layout.label(text=text, icon=icons[-1])
