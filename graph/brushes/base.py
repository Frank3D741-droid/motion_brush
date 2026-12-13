"""What the mode operator asks of a brush; one object per stroke."""
import random

from ...falloff import FALLOFF_BY_NUMBER
from ..settings import settings
from ..table import BRUSH_INDEX


class GraphBrush:
    """op: the mode operator (mouse, curves, region). A subclass is one brush."""
    rings = 2  # circles of the cursor: Size and Strength (1: Size only, 0: none)
    every_move = False  # act at every mouse move (lines), else only after the mouse moved a step
    writes_during_drag = True  # keys change before the release, so a cancel has to put them back
    sided = easing = band = False
    line = None  # the drawn line (screen points), for the overlay
    preview = marks = ()  # what the release will give, for the overlay

    def __init__(self, op, invert):
        self.op, self.invert = op, invert
        self.v2d = op.region.view2d
        self.seed = random.uniform(0.0, 1000.0)  # Randomize: one noise per stroke

    def press(self):
        self.update()

    def move(self):
        self.update()

    def release(self):
        pass

    def wheel(self, up, shift):
        return False

    def option(self, shift):
        """The Brush Option key while drawing (second: its Shift item)."""


class DabBrush(GraphBrush):
    """Changes the keys under the brush at every step of the drag."""
    last = None  # the brush position of the step before

    def update(self):
        s = settings()
        index = BRUSH_INDEX[self.ident]
        strength, preset = s.strengths[index], FALLOFF_BY_NUMBER[s.falloffs[index]]
        for fc, mapping in self.op.curves:
            self.apply((self.v2d, fc, self.op.mouse, s.size, strength, preset), s, mapping)
            fc.update()
        self.last = self.op.mouse.copy()

    def move(self):
        if (self.op.mouse - self.last).length >= max(3.0, settings().size * 0.2):
            self.update()


class LineBrush(GraphBrush):
    """Draws a line; the keys change at the release."""
    rings = 0
    every_move = True
    writes_during_drag = False
