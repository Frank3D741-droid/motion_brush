"""The brushes by ident, and the groups the mode and the panel ask about."""
from .complex import Complex
from .draw import Draw
from .ease import Dynamic, Ease
from .extend import Extend
from .line_project import LineProject
from .push_pull import PushPull
from .randomize import Randomize
from .simplify import Simplify
from .smooth import Smooth
from .time_nudge import TimeNudge
from .y_snap import YSnap


BRUSH_CLASSES = {c.ident: c for c in (Draw, Smooth, Randomize, YSnap, LineProject, Simplify, Complex, Extend, TimeNudge,
                                      PushPull, Ease, Dynamic)}
EASINGS = {i for i, c in BRUSH_CLASSES.items() if c.easing}
SIDED = {i for i, c in BRUSH_CLASSES.items() if c.sided}
SIZELESS = {i for i, c in BRUSH_CLASSES.items() if c.rings == 0}
NO_STRENGTH = {i for i, c in BRUSH_CLASSES.items() if c.rings < 2}
