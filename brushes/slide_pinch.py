"""Slide Pinch: bunch keys toward the brush along the path; invert (Shift) = magnify."""
from .shared.screen import in_brush
from .shared.slide import SlideDabBrush
from .shared.start_path import closest_arclen, slide_to


def dab_slide_pinch(region, key_path, start_path, center, r, strength, invert):
    target = closest_arclen(region, start_path, center)
    sign = -1 if invert else 1
    for f, w in in_brush(region, key_path, center, r):
        u = start_path.arc_length[f]
        slide_to(key_path, start_path, f, u + start_path.wrap(target - u) * 0.25 * w * strength * sign)


class SlidePinch(SlideDabBrush):
    def slide_dab(self, key_path, start_path, center, r, strength):
        magnify = self.stroke.invert and not self.stroke.swapped  # swapped in (Relax's opposite): plain pinch
        dab_slide_pinch(self.stroke.region, key_path, start_path, center, r, strength, magnify)
