"""The brush pictures and the grid of them with a button under each, in both sidebars."""
import os

import bpy
import bpy.utils.previews

from .constants import ICON_DIR


def load_pictures(idents, shared=()):
    """A previews collection {ident: picture}. A brush's picture is the file `<number>_<ID>.png` in icons/, found by
    the ID (the number only orders the files); shared: {ident: ID of the picture it uses}. A brush without one shows
    its name only."""
    by_ident = {f.split("_", 1)[1][:-4]: f for f in os.listdir(ICON_DIR) if f.endswith(".png") and f[:2].isdigit()}
    pictures, shared = bpy.utils.previews.new(), dict(shared)
    for ident in idents:
        name = by_ident.get(shared.get(ident, ident))
        if name:
            pictures.load(ident, os.path.join(ICON_DIR, name), 'IMAGE').image_size[:]  # read now (4.2: lazy)
    return pictures


def draw_grid(layout, brushes, pictures, operator, current):
    """4 per row; operator buttons, so right-click > Assign Shortcut works on them."""
    grid = layout.grid_flow(row_major=True, columns=4, even_columns=True, align=True)
    for ident, label, *_ in brushes:
        cell = grid.box().column(align=True)
        if ident in pictures:
            cell.template_icon(icon_value=pictures[ident].icon_id, scale=1.6)
        else:
            cell.label(text="", icon='BLANK1')
        cell.operator(operator, text=label, depress=current == ident).brush = ident
