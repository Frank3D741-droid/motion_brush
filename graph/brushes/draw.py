"""Draw."""
from ..keys import shift_value
from ..view import IDENTITY, keys_in_brush
from ..settings import settings
from .base import DabBrush


DRAW_STEP = 0.05  # of the brush Size (px) a key moves per dab at strength 1 and falloff 1


def dab_draw(view2d, fc, center, r, strength, preset='SMOOTH', down=False, mapping=IDENTITY):
    """Draw, as sculpt's Draw: every key in the brush moves up (down: the Direction setting) by strength × falloff ×
    DRAW_STEP × Size (px, read as value) per dab. Values only."""
    pixel = abs(view2d.region_to_view(0.0, 1.0)[1] - view2d.region_to_view(0.0, 0.0)[1]) / mapping[1]
    step = (-1.0 if down else 1.0) * DRAW_STEP * r * pixel * strength
    for i, w in keys_in_brush(view2d, fc, center, r, preset, mapping):
        shift_value(fc.keyframe_points[i], step * w)


class Draw(DabBrush):
    ident = 'DRAW'

    def apply(self, args, s, mapping):
        dab_draw(*args, s.draw_direction == 'DOWN', mapping)

    def option(self, second):
        s = settings()
        s.draw_direction = 'UP' if s.draw_direction == 'DOWN' else 'DOWN'
