"""The status bar's key hints for the current brush."""
import bpy

from .brushes import EASINGS, SIDED, SIZELESS
from .brushes.ease import easing_params
from .settings import settings
from .table import (BRUSH_INDEX, BRUSHES, DRAW_DIRECTIONS, DYNAMIC_TYPES, EASE_DIRECTIONS, EASE_TYPES, INVERSE,
                    LINE_SIDES)


def status_hints(s):
    """[(icons, text)] of the keys the current brush uses, with what they are set to now (the status bar, as Blender's
    modal operators show theirs)."""
    brush, name = s.brush, (lambda b: BRUSHES[BRUSH_INDEX[b]][1])
    label = lambda items, ident: next(i[1] for i in items if i[0] == ident)
    hints = [(('MOUSE_LMB_DRAG',), name(brush)), (('EVENT_SHIFT',), "Opposite: " + name(INVERSE[brush]))]
    if brush == 'DRAW':
        hints.append((('EVENT_V',), "Direction: " + label(DRAW_DIRECTIONS, s.draw_direction)))
    if brush in SIDED:
        hints.append((('EVENT_V',), "Side: " + label(LINE_SIDES, s.line_side)))
    elif brush in EASINGS:
        types, kind, direction = ((EASE_TYPES, s.ease_type, s.ease_direction) if brush == 'EASE'
                                  else (DYNAMIC_TYPES, s.dynamic_type, s.dynamic_direction))
        hints.append((('EVENT_V',), "Type: " + label(types, kind)))
        if not (brush == 'EASE' and kind == 'S_CURVE'):
            hints.append((('EVENT_SHIFT', 'EVENT_V'), "Direction: " + label(EASE_DIRECTIONS, direction)))
        for k, (prop, text, _, _) in enumerate(easing_params(s, brush)):
            hints.append((('EVENT_SHIFT', 'MOUSE_MMB_SCROLL') if k else ('MOUSE_MMB_SCROLL',),
                          f"{text}: {getattr(s, prop):.2f} (while drawing)"))
    elif brush not in SIZELESS:
        hints += [(('EVENT_F',), "Size"), (('EVENT_SHIFT', 'EVENT_F'), "Strength")]
    return hints + [(('EVENT_Z',), "Leave")]


def draw_status(header, context):
    from .mode import STATE  # mode imports this module
    known = bpy.types.UILayout.bl_rna.functions['label'].parameters['icon'].enum_items
    hints = status_hints(settings())
    if f'EVENT_{STATE.key}' in known:  # the key the user chose
        hints[-1] = ((f'EVENT_{STATE.key}',), hints[-1][1])
    option = next((k.type for k in context.window_manager.keyconfigs.user.keymaps["Graph Editor"].keymap_items
                   if k.idname == "motion_brush.graph_key_option"), 'V')
    if f'EVENT_{option}' in known:  # and the option key they chose
        hints = [(tuple(f'EVENT_{option}' if i == 'EVENT_V' else i for i in icons), text) for icons, text in hints]
    for icons, text in hints:
        icons = [i if i in known else 'MOUSE_MMB' for i in icons]  # 4.2 has no wheel icon
        for icon in icons[:-1]:
            header.layout.label(text="", icon=icon)
        header.layout.label(text=text, icon=icons[-1])
