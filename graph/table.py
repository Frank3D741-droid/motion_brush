"""Names: the brushes, their options, the invert pairs and the number keys."""

LINE_SIDES = [
    ('BOTH', "Both", "Every key under the line moves onto it"),
    ('BELOW', "Below", "Only the keys below the line move: up onto it"),
    ('ABOVE', "Above", "Only the keys above the line move: down onto it"),
]

EASE_TYPES = [
    ('S_CURVE', "S Curve", "Blender's Ease: an S curve; Sharpness, and the gesture's up / down = Curve Bend"),
    ('POWER', "Power", "The time to a power: 2 = Quad, 3 = Cubic, 4 = Quart, 5 = Quint"),
    ('SINE', "Sine", "A quarter sine wave"),
    ('EXPO', "Expo", "Exponential: almost flat, then a sudden change"),
    ('CIRC', "Circ", "A quarter circle: steep at one end"),
]

DYNAMIC_TYPES = [
    ('BACK', "Back", "Goes past the end value and returns"),
    ('BOUNCE', "Bounce", "Bounces on the end value, smaller each time"),
    ('ELASTIC', "Elastic", "Swings around the end value, smaller each time"),
]

DRAW_DIRECTIONS = [('UP', "Up", "Push the keys up"), ('DOWN', "Down", "Push the keys down")]

EASE_DIRECTIONS = [('IN', "In", "Slow start"), ('OUT', "Out", "Slow end"), ('IN_OUT', "In-Out", "Slow start and end")]

# (ID, name, description, number)
BRUSHES = [
    ('DRAW', "Draw",
     ("Raise or lower the values of the keys under the brush a little with every step. Direction picks up or down "
      "(Sub-brush key)"),
     13),
    ('SMOOTH', "Smooth",
     "Blend the keys under the brush toward the average of the curve around them (as Smooth (Gaussian))",
     2),
    ('RANDOMIZE', "Randomize",
     ("Add noise to the values of the keys under the brush; going over them again in one stroke makes the same "
      "bumps larger"),
     3),
    ('Y_SNAP', "Y Snap", "Draw a line along time: on release the keys under it move up or down onto it", 4),
    ('LINE_PROJECT', "Line Project", "Drag a straight line: on release the keys under it move up or down onto it", 5),
    ('SIMPLIFY', "Simplify", "Remove keys under the brush while keeping the shape of the curve, one key per step", 6),
    ('COMPLEX', "Complex", "Add keys under the brush while keeping the shape of the curve", 7),
    ('EXTEND', "Extend",
     "Start on a curve's first or last key and draw: on release new keys, one per frame, follow the line",
     9),
    ('TIME_NUDGE', "Time Nudge",
     "Push the shape under the brush earlier or later in time, following the drag. The keys stay on their frames",
     11),
    ('PUSH_PULL', "Push Pull",
     ("Make the bumps under the brush larger, away from the straight line between the keys around them; Invert "
      "flattens them toward it"),
     14),
    ('EASE', "Ease",
     ("Drag from one frame to another: on release the keys between follow an easing curve from one end's value to "
      "the other's. With S Curve, dragging up or down shifts the steep part"),
     15),
    ('DYNAMIC', "Dynamic",
     ("Drag from one frame to another: on release the keys between follow a Back, Bounce or Elastic curve from "
      "one end's value to the other's"),
     16),
]

BRUSH_INDEX = {b[0]: i for i, b in enumerate(BRUSHES)}
BRUSH_NUMBERS = {b[0]: b[3] for b in BRUSHES}

PAIRED = {
    'SMOOTH': 'RANDOMIZE',
    'RANDOMIZE': 'SMOOTH',
    'SIMPLIFY': 'COMPLEX',
    'COMPLEX': 'SIMPLIFY',
    'PUSH_PULL': 'PUSH_PULL',  # Push Pull's invert = pull
}
INVERSE = {b[0]: PAIRED.get(b[0], 'SMOOTH') for b in BRUSHES}  # as Motion Brush: the rest -> Smooth

# (key, brush), most used first; 'NONE' = no key until the user sets one in Preferences > Keymap
UNBOUND = ('RANDOMIZE', 'SIMPLIFY', 'EXTEND', 'TIME_NUDGE', 'PUSH_PULL', 'EASE', 'DYNAMIC')
BRUSH_KEYS = (
    ('ONE', 'Y_SNAP'),
    ('TWO', 'COMPLEX'),
    ('THREE', 'SMOOTH'),
    ('FOUR', 'DRAW'),
    ('FIVE', 'LINE_PROJECT'),
    *(('NONE', brush) for brush in UNBOUND),
)
