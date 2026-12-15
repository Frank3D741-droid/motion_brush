"""Item lists, brush groups and per-brush defaults.

An item is (ID, name, description[, icon, number]); the Sub-brush key cycles a brush's items in the order given."""
import os

# ---- brushes

# Space Switches stay last
BRUSHES = [
    ('GRAB', "Grab", "Drag the keys under the brush", 'NONE', 0),
    ('SMOOTH', "Smooth", "Even out the shape of the path under the brush", 'NONE', 1),
    ('RANDOMIZE', "Randomize", "Move the keys under the brush by random amounts", 'NONE', 2),
    ('SIMPLIFY', "Simplify", "Remove keys under the brush while keeping the shape of the path", 'NONE', 3),
    ('COMPLEX', "Complex", "Add keys under the brush while keeping the shape of the path", 'NONE', 4),
    ('TRIM', "Trim", "Draw a lasso: the keys inside it are deleted", 'NONE', 7),
    ('LINE_PROJECT', "Line Project",
     ("Drag a straight line: on release the keys move onto it, keeping their depth. Side picks which keys: right"
      " or left of the line, or alongside the segment (Sub-brush key, also while dragging)"),
     'NONE', 5),
    ('CURVE_PROJECT', "Curve Project",
     ("Draw a curve: on release the keys alongside it move onto it, keeping their depth. Drawing back over the "
      "curve erases it. Side picks which keys (Sub-brush key, also while dragging)"),
     'NONE', 20),
    ('OVERSHOOT', "Overshoot",
     ("Like Extend, from any key: press on the edge key and draw where the move overshoots to. New keys go out "
      "along the stroke and back to the edge; the later keys move later. Timing spreads the new keys over "
      "frames (Sub-brush key)"),
     'NONE', 16),
    ('TWIST', "Twist",
     ("Rotate part of the path around a pivot, in the view plane. A Constant falloff turns it rigidly, softer "
      "ones turn far keys less. Side picks which keys turn (Sub-brush key)"),
     'NONE', 14),
    ('SLIDE_NUDGE', "Slide Nudge",
     ("Like sculpt's Nudge, along the path: push the keys the brush passes over in the stroke direction (shape "
      "kept). Direction picks which way in time (Sub-brush key)"),
     'NONE', 8),
    ('SLIDE_GRAB', "Slide Grab",
     "Like sculpt's Grab, along the path: drag the keys under the brush at the stroke start (shape kept)",
     'NONE', 9),
    ('SLIDE_PINCH', "Slide Pinch",
     "Bunch keys along the path toward the brush (shape kept); Invert: magnify",
     'NONE', 10),
    ('RELAX', "Relax", "Even out key spacing along the path (constant speed, shape kept)", 'NONE', 11),
    ('EXTEND', "Extend",
     ("Start at the first/last key and draw: new keys (one per frame) continue the path. Timing spreads the "
      "new keys over frames (Sub-brush key)"),
     'NONE', 12),
    ('MASK', "Mask",
     ("Select keys under the brush (Invert: deselect). With Use Mask, the other brushes only edit selected keys "
      "(the keyframe selection, shared with the Dope Sheet / Graph Editor). Mode picks how: Circle, Box, "
      "Lasso or Extreme (Sub-brush key)"),
     'NONE', 13),
    ('PINCH', "Pinch",
     ("Gather the keys under the brush onto one line in the view plane; Invert spreads them away from it. Target "
      "picks the line (Sub-brush key)"),
     'NONE', 19),
    ('SELECT_EMPTIES', "Select Empties",
     ("Select the empties (Space Switch ones and yours) under the circle you paint, inside a box or inside a "
      "lasso (Sub-brush key, also while dragging); Invert deselects them. Object mode"),
     'NONE', 23),
    ('AIM', "Aim",
     ("Drag to place an aim point: the rotation is edited by moving it, then Bake Back (X / Y / Z while dragging"
      " locks to a local axis)"),
     'NONE', 17),
    ('WORLD_LOCATION', "World Location",
     ("Put a world-space empty on each target that its location follows: edit the empty, then Bake Back. "
      "Placement (Sub-brush key, also while dragging): Offset, drag to place it beside the target (X / Y / Z "
      "locks to a local axis; a click: on the target), or Same Place"),
     'NONE', 18),
    ('WORLD_TRANSFORM', "World Transform",
     ("Put an empty on each target that its whole transform follows: edit the empty, then Bake Back. Placement "
      "(Sub-brush key, also while dragging): Same Place, or Offset: drag to place it beside the target"),
     'NONE', 21),
    ('FK', "FK",
     ("Put objects under one another like an FK chain. Chain: drag across the selected objects, the top one "
      "first. Link: click the parent, the other selected ones go under it. The objects' own keys do not change "
      "until Bake Back"),
     'NONE', 22),
    ('IK', "IK",
     ("Drag across the selected objects from the root through the joints to the end, then to where the pole "
      "goes, and release. Then brush the root, the end and the pole: the joints between follow through a "
      "temporary IK. The objects' own keys do not change until Bake Back"),
     'NONE', 24),
]

SPACE_BRUSHES = {'AIM', 'WORLD_LOCATION', 'WORLD_TRANSFORM', 'FK', 'IK'}  # a drag makes or links empties
SWITCH_BRUSHES = SPACE_BRUSHES - {'FK', 'IK'}  # the ones that make empties
ONLY_WITH_SPACE_SWITCH = SPACE_BRUSHES | {'SELECT_EMPTIES'}  # usable only while the Space Switch preference is on
STROKE_BRUSHES = [b for b in BRUSHES if b[0] not in SPACE_BRUSHES]
BRUSH_INDEX = {b[0]: i for i, b in enumerate(BRUSHES)}

# ---- brush groups

SELECT_BRUSHES = {'SELECT_EMPTIES', 'SELECT_BOX', 'SELECT_LASSO'}  # by shape; they select, they do not stroke
MASK_BRUSHES = {'MASK', 'MASK_BOX', 'MASK_LASSO', 'MASK_EXTREME'}
GESTURES = {'LINE_PROJECT', 'CURVE_PROJECT', 'TRIM', 'MASK_BOX', 'MASK_LASSO', 'MASK_EXTREME', 'SELECT_BOX',
            'SELECT_LASSO'}  # drawn while dragging, applied on release
NEW_KEY_BRUSHES = {'EXTEND', 'OVERSHOOT'}  # draw a stroke from a key; new keys follow it on release
SLIDES = {'SLIDE_NUDGE', 'SLIDE_GRAB', 'SLIDE_PINCH', 'RELAX'}  # keys move only along the path (spacing, not shape)
AUTO_SMOOTH = {'GRAB', 'SMOOTH', 'RANDOMIZE'} | SLIDES  # brushes followed by Auto-Smooth (Relax for slides)

# a locked location channel (Graph Editor): these move key times on every channel at once (or add keys past the
# ends), so they refuse; the others edit only the unlocked channels, which changes what they do: they say so
TIME_BRUSHES = SLIDES | NEW_KEY_BRUSHES
LOCK_NOTICE_BRUSHES = {'LINE_PROJECT', 'CURVE_PROJECT', 'TRIM', 'SIMPLIFY', 'COMPLEX'}

# settings a brush does not use (hidden in the UI)
WITHOUT_SIZE = GESTURES | SPACE_BRUSHES
WITHOUT_STRENGTH = ({'LINE_PROJECT', 'CURVE_PROJECT', 'TRIM', 'EXTEND', 'OVERSHOOT'}
                    | SELECT_BRUSHES | MASK_BRUSHES | SPACE_BRUSHES)
WITH_FALLOFF = {'GRAB', 'SMOOTH', 'RANDOMIZE', 'TWIST', 'PINCH'} | SLIDES

# ---- per-brush defaults

DEFAULT_SIZE = 50
DEFAULT_STRENGTH = {'GRAB': 1.0, 'TWIST': 1.0}  # others 0.5
# Strength Pressure off by default, as Blender 5.3's sculpt brushes (essentials_brushes-mesh_sculpt.blend): Grab,
# Thumb (~ Slide Grab) and Pose have it off, the rest on. Size Pressure is off on all of them.
NO_STRENGTH_PRESSURE = {'GRAB', 'SLIDE_GRAB', 'TWIST'}

# ---- brush options

SELECT_SHAPES = [
    ('CIRCLE', "Circle", "Paint with the brush circle"),
    ('BOX', "Box", "Drag a box"),
    ('LASSO', "Lasso", "Draw a lasso around them"),
]

PLACEMENTS = [
    ('SAME_PLACE', "Same Place", "The empty sits exactly on the target, wherever you click or drag"),
    ('OFFSET', "Offset",
     ("Drag: the empty goes where you release (X / Y / Z locks to a local axis), the target follows it that far "
      "away. Click: on the target")),
]

# brush -> its placement setting
PLACEMENT = {'WORLD_LOCATION': "world_location_placement", 'WORLD_TRANSFORM': "world_transform_placement"}

TWIST_PIVOTS = [
    ('AUTO', "Auto",
     ("With Use Mask: the masked key at the mask boundary nearest the press (all editable keys turn). Else the "
      "key under the brush (the keys on its Side turn)")),
    ('CURSOR', "3D Cursor", "Turn the editable keys around the 3D cursor (Cursor Snap puts it on a key)"),
]

TWIST_SIDES = [
    ('AFTER', "After", "Turn the keys later in time than the pivot key"),
    ('BEFORE', "Before", "Turn the keys earlier in time than the pivot key"),
]

NUDGE_DIRECTIONS = [
    ('STROKE', "Stroke",
     "Keys slide the way the brush moves along the path (a path that goes back and forth has no single direction)"),
    ('FORWARD', "Forward", "Any brush movement pushes the keys later in time (along the path)"),
    ('BACKWARD', "Backward", "Any brush movement pushes the keys earlier in time (against the path)"),
]

PINCH_TARGETS = [
    ('PATH', "Pressed Path",
     "Gather onto the path you press on (it stays where it is): for a lead path and the paths that follow it"),
    ('AVERAGE', "Average Line",
     ("Gather onto the best-fit line of all the keys under the brush (nothing stays: one path folded back many "
      "times, or paths drawn together)")),
]

LINE_SIDES = [
    ('RIGHT', "Right", "Keys on the shaded (right) side of the infinite line move onto it, like sculpt"),
    ('LEFT', "Left", "Keys on the shaded (left) side of the infinite line move onto it (sculpt's Flip)"),
    ('BOTH', "Segment", "Keys alongside the segment, on both sides, move onto it"),
]

CURVE_SIDES = [
    ('BOTH', "Both", "Keys on both sides of the curve move onto it"),
    ('RIGHT', "Right", "Only the keys on the right of the direction you draw"),
    ('LEFT', "Left", "Only the keys on the left of the direction you draw"),
]

EXTEND_AFFECT = [
    ('UNDER', "Under Brush", "Each path whose first or last key is under the brush extends along the stroke"),
    ('ALL', "All Selected",
     "The end under the brush leads; every selected path follows with the same offsets on the same frames"),
    ('FALLOFF', "All Selected + Falloff",
     ("Like All Selected, followers scaled by the brush falloff (distance of their end from the leader's, within"
      " Size)")),
]

EXTEND_TIMING = [
    ('HAND', "Hand Speed", "Timing from the stroke: drawing time × fps ÷ Time Scale"),
    ('CONTINUE', "Continue Speed", "Keep the speed of the path's last frames"),
    ('SHAPE', "Shape Only", "Spread a fixed number of frames evenly along the stroke"),
]

MASK_MODES = [
    ('BRUSH', "Circle", "Paint the mask with the brush circle"),
    ('BOX', "Box", "Drag a box: keys inside get selected (Invert: deselected), like sculpt's Box Mask"),
    ('LASSO', "Lasso", "Draw a lasso: keys inside get selected (Invert: deselected), like sculpt's Lasso Mask"),
    ('EXTREME', "Extreme",
     ("Press: snap to the nearest extreme. Slide along the path: the range grows forward or backward to the key "
      "nearest the cursor (snapping to extremes). Release: the range is selected (Invert: deselected)")),
]

EXTREME_SNAPS = [
    ('BOTH', "Both", "Speed and direction extremes"),
    ('SPEED', "Speed", "Slowest points"),
    ('DIRECTION', "Direction", "Sharp turns"),
    ('NONE', "None", "No snapping (nearest key)"),
]

SNAP_KINDS = {'NONE': set(), 'SPEED': {'SPEED', 'END'}, 'DIRECTION': {'DIRECTION', 'END'},
              'BOTH': {'SPEED', 'DIRECTION', 'END'}}
EXTREME_SNAP_PX, EXTREME_SNAP_FRAMES = 15.0, 4  # snap to an extreme this close on screen / along the path

# ---- path and mirror

PATH_RANGES = [
    ('ALL', "All", "Show and edit the whole path"),
    ('AROUND', "Around Frame",
     ("Show and edit only the frames around the current frame (Before / After); keys outside are not drawn and "
      "not changed")),
]

# the numbers are stored in .blend files, so they stay as they are (1 is not used)
MIRROR_MODES = [
    ('OFF', "Off", "No mirror", 0),
    ('HALF_OFFSET', "Mirror Half",
     "Mirrored over time inside Start / End: frame f <-> f + half the range, wrapping at End",
     2),
]

MIRROR_PIVOTS = [
    ('ORIGIN', "Origin",
     ("Symmetrize mirrors about where location 0 is: the origin of the space the location channels live in (the "
      "world origin without a parent; a bone's rest position)")),
    ('MEDIAN', "Median Point", "Symmetrize mirrors about the mean of the keys' positions "),
    ('CURSOR', "3D Cursor", "Symmetrize mirrors about the 3D Cursor"),
]

# ---- icons

ICON_DIR = os.path.join(os.path.dirname(__file__), "icons")
MODE_ICONS = {'OBJECT': 'OBJECT_DATAMODE', 'POSE': 'POSE_HLT'}


def timing_prop(brush, name):
    """Setting name of a drawn brush's timing setting: name = 'timing' / 'time_scale' / 'frames'."""
    return f"{brush.lower()}_{name}"
