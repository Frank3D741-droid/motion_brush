"""Item lists, brush groups and per-brush defaults."""
import os


BRUSHES = [('GRAB', "Grab", "Drag the keys under the brush", 'VIEW_PAN', 0),
           ('SMOOTH', "Smooth", "Even out the shape of the path under the brush", 'MOD_SMOOTH', 1),
           ('RANDOMIZE', "Randomize", "Move the keys under the brush by random amounts", 'RNDCURVE', 2),
           ('SIMPLIFY', "Simplify", "Remove keys under the brush while keeping the shape of the path", 'MOD_DECIM', 3),
           ('COMPLEX', "Complex", "Add keys under the brush while keeping the shape of the path", 'MOD_SUBSURF', 4),
           ('TRIM', "Trim", "Draw a lasso: the keys inside it are deleted", 'SELECT_SUBTRACT', 7),
           ('LINE_PROJECT', "Line Project",
            "Drag a straight line: on release the keys move onto it, keeping their depth. Side picks which keys: right or left of the line, or alongside the segment (Brush Option key, also while dragging)",
            'IPO_LINEAR', 5),
           ('CURVE_PROJECT', "Curve Project", "Draw a curve: on release the keys alongside it move onto it, keeping their depth. Drawing back over the curve erases it. Side picks which keys (Brush Option key, also while dragging)", 'CURVE_BEZCURVE', 20),
           ('OVERSHOOT', "Overshoot", "Like Extend, from any key: press on the edge key and draw where the move "
                                      "overshoots to. New keys go out along the stroke and back to the edge; the "
                                      "later keys move later",
            'IPO_BACK', 16),
           ('TWIST', "Twist", "Rotate part of the path around a pivot, in the view plane. A Constant falloff turns it rigidly, softer ones turn far keys less",
            'POSE_HLT', 14),
           ('SLIDE_NUDGE', "Slide Nudge", "Like sculpt's Nudge, along the path: push the keys the brush passes over in "
                                    "the stroke direction (shape kept)", 'FORWARD', 8),
           ('SLIDE_GRAB', "Slide Grab", "Like sculpt's Grab, along the path: drag the keys under the brush at the "
                                        "stroke start (shape kept)", 'TRACKING', 9),
           ('SLIDE_PINCH', "Slide Pinch", "Bunch keys along the path toward the brush (shape kept); Shift: magnify",
            'FULLSCREEN_EXIT', 10),
           ('RELAX', "Relax", "Even out key spacing along the path (constant speed, shape kept)", 'ALIGN_JUSTIFY', 11),
           ('EXTEND', "Extend", "Start at the first/last key and draw: new keys (one per frame) continue the path",
            'CON_FOLLOWPATH', 12),
           ('MASK', "Mask", "Select keys under the brush (Shift: deselect). With Use Mask, the other brushes only "
                            "edit selected keys (the keyframe selection, shared with the Dope Sheet / Graph Editor)",
            'MOD_MASK', 13),
           ('PINCH', "Pinch", "Gather the keys under the brush onto one line in the view plane; Shift spreads them away from it. Target picks the line (Brush Option key)", 'FULLSCREEN_EXIT', 19),
           ('SELECT_EMPTIES', "Select Empties",
            "Select the empties (Space Switch ones and yours) under the circle you paint, inside a box or inside a lasso "
            "(Brush Option key, also while dragging); Shift removes them from the selection. Object mode", 'RESTRICT_SELECT_OFF', 23),
           ('AIM', "Aim", "Drag to place an aim point: the rotation is edited by moving it, then Bake Back (X / Y / Z "
                          "while dragging locks to a local axis)", 'EMPTY_ARROWS', 17),
           ('WORLD_LOCATION', "World Location",
            "Put a world-space empty on each target that its location follows: edit the empty, then Bake Back. "
            "Placement (Brush Option key, also while dragging): Offset, drag to place it beside the target (X / Y / Z "
            "locks to a local axis; a click: on the target), or Same Place", 'EMPTY_AXIS', 18),
           ('WORLD_TRANSFORM', "World Transform",
            "Put an empty on each target that its whole transform follows: edit the empty, then Bake Back. Placement "
            "(Brush Option key, also while dragging): Same Place, or Offset: drag to place it beside the target", 'CON_TRANSLIKE', 21),
           ('FK', "FK",
            "Put objects under one another like an FK chain. Chain: drag across the selected objects, the top one "
            "first. Link: click the parent, the other selected ones go under it. The objects' own keys do not change "
            "until Bake Back", 'CON_CHILDOF', 22),
           ('IK', "IK",
            "Drag across the selected objects from the root through the joints to the end, then to where the pole goes, "
            "and release. Then brush the root, the end and the pole: the joints between follow through a temporary IK. "
            "The objects' own keys do not change until Bake Back", 'CON_KINEMATIC', 24)]
SELECT_SHAPES = [('CIRCLE', "Circle", "Paint with the brush circle"),  # the Brush Option key cycles in this order
                 ('BOX', "Box", "Drag a box"),
                 ('LASSO', "Lasso", "Draw a lasso around them")]
PLACEMENTS = [('SAME_PLACE', "Same Place", "The empty sits exactly on the target, wherever you click or drag"),  # V cycles in this order
                   ('OFFSET', "Offset", "Drag: the empty goes where you release (X / Y / Z locks to a local axis), "
                                        "the target follows it that far away. Click: on the target")]
PLACEMENT = {'WORLD_LOCATION': "world_location_placement", 'WORLD_TRANSFORM': "world_transform_placement"}  # brush -> its setting
SPACE_BRUSHES = {'AIM', 'WORLD_LOCATION', 'WORLD_TRANSFORM', 'FK', 'IK'}  # Space Switches: a drag makes an empty or links them, no Size / Strength
SWITCH_BRUSHES = SPACE_BRUSHES - {'FK', 'IK'}  # the ones that make empties
SELECT_BRUSHES = {'SELECT_EMPTIES', 'SELECT_BOX', 'SELECT_LASSO'}  # by shape; they select, they do not stroke
ONLY_WITH_SPACE_SWITCH = SPACE_BRUSHES | {'SELECT_EMPTIES'}  # shown and usable only while the Space Switch preference is on
STROKE_BRUSHES = [b for b in BRUSHES if b[0] not in SPACE_BRUSHES]  # Space Switches stay last in BRUSHES


# drawn while dragging, applied on release
GESTURES = {'LINE_PROJECT', 'CURVE_PROJECT', 'TRIM', 'MASK_BOX', 'MASK_EXTREME', 'SELECT_BOX', 'SELECT_LASSO'}




NEW_KEY_BRUSHES = {'EXTEND', 'OVERSHOOT'}  # draw a stroke from a key; new keys follow it on release (Extend's Timing)


MASK_BRUSHES = {'MASK', 'MASK_BOX', 'MASK_EXTREME'}


TWIST_PIVOTS = [('AUTO', "Auto", "With Use Mask: the masked key at the mask boundary nearest the press (all editable "
                                "keys turn). Else the key under the brush (the keys on its Side turn)"),
               ('CURSOR', "3D Cursor", "Turn the editable keys around the 3D cursor (Cursor Snap puts it on a key)")]


MASK_MODES = [('BRUSH', "Brush", "Paint the mask with the brush"),
              ('BOX', "Box", "Drag a box: keys inside get selected (Shift: deselected), like sculpt's Box Mask"),
              ('EXTREME', "Extreme", "Press: snap to the nearest extreme. Slide along the path: the range grows "
                                     "forward or backward to the key nearest the cursor (snapping to extremes). "
                                     "Release: the range is selected (Shift: deselected)")]


EXTREME_SNAPS = [('BOTH', "Both", "Speed and direction extremes"), ('SPEED', "Speed", "Slowest points"),
                 ('DIRECTION', "Direction", "Sharp turns"), ('NONE', "None", "No snapping (nearest key)")]


LINE_SIDES = [('RIGHT', "Right", "Keys on the shaded (right) side of the infinite line move onto it, like sculpt"),
              ('LEFT', "Left", "Keys on the shaded (left) side of the infinite line move onto it (sculpt's Flip)"),
              ('BOTH', "Segment", "Keys alongside the segment, on both sides, move onto it")]  # the option key cycles in this order


CURVE_SIDES = [  # V cycles in this order
    ('BOTH', "Both", "Keys on both sides of the curve move onto it"),
    ('RIGHT', "Right", "Only the keys on the right of the direction you draw"),
    ('LEFT', "Left", "Only the keys on the left of the direction you draw")]


PINCH_TARGETS = [  # V cycles in this order
    ('PATH', "Pressed Path", "Gather onto the path you press on (it stays where it is): for a lead path and the "
                             "paths that follow it"),
    ('AVERAGE', "Average Line", "Gather onto the best-fit line of all the keys under the brush (nothing stays: one "
                                "path folded back many times, or paths drawn together)")]


TWIST_SIDES = [('AFTER', "After", "Turn the keys later in time than the pivot key"),  # V cycles in this order
              ('BEFORE', "Before", "Turn the keys earlier in time than the pivot key")]


NUDGE_DIRECTIONS = [  # V cycles in this order
    ('STROKE', "Stroke", "Keys slide the way the brush moves along the path (a path that goes back and forth has "
                         "no single direction)"),
    ('FORWARD', "Forward", "Any brush movement pushes the keys later in time (along the path)"),
    ('BACKWARD', "Backward", "Any brush movement pushes the keys earlier in time (against the path)")]


SLIDES = {'SLIDE_NUDGE', 'SLIDE_GRAB', 'SLIDE_PINCH', 'RELAX'}  # keys move only along the path (spacing, not shape)


# a locked location channel (Graph Editor): these move key times on every channel at once (or add keys past the ends),
# so they refuse; these edit only the unlocked channels, which changes what they do, so they say so and go on
TIME_BRUSHES = SLIDES | NEW_KEY_BRUSHES
LOCK_NOTICE_BRUSHES = {'LINE_PROJECT', 'CURVE_PROJECT', 'TRIM', 'SIMPLIFY', 'COMPLEX'}
AUTO_SMOOTH = {'GRAB', 'SMOOTH', 'RANDOMIZE'} | SLIDES  # brushes followed by Auto-Smooth (Relax for slides)


EXTEND_AFFECT = [('UNDER', "Under Brush", "Each path whose first or last key is under the brush extends along the "
                                         "stroke"),
                 ('ALL', "All Selected", "The end under the brush leads; every selected path follows with the same "
                                         "offsets on the same frames"),
                 ('FALLOFF', "All Selected + Falloff", "Like All Selected, followers scaled by the brush falloff "
                                                       "(distance of their end from the leader's, within Size)")]


PATH_RANGES = [('ALL', "All", "Show and edit the whole path"),
               ('AROUND', "Around Frame", "Show and edit only the frames around the current frame (Before / After); "
                                          "keys outside are not drawn and not changed")]


# the numbers are stored in .blend files, so they stay as they are (1 is not used)
MIRROR_MODES = [('OFF', "Off", "No mirror", 0),
                ('HALF_OFFSET', "Mirror Half", "Mirrored over time inside Start / End: frame f <-> f + half the range, wrapping at End", 2)]


MIRROR_PIVOTS = [('ORIGIN', "Origin", "Symmetrize mirrors about where location 0 is: the origin of the space the location "
                                      "channels live in (the world origin without a parent; a bone's rest position)"),
                 ('MEDIAN', "Median Point", "Symmetrize mirrors about the mean of the keys' positions "),
                 ('CURSOR', "3D Cursor", "Symmetrize mirrors about the 3D Cursor")]


EXTEND_TIMING = [('HAND', "Hand Speed", "Timing from the stroke: drawing time × fps ÷ Time Scale"),
                 ('CONTINUE', "Continue Speed", "Keep the speed of the path's last frames"),
                 ('SHAPE', "Shape Only", "Spread a fixed number of frames evenly along the stroke")]


# --- extremes (Mask mode Extreme; shared: Twist pivots etc. could use them) ---

SNAP_KINDS = {'NONE': set(), 'SPEED': {'SPEED', 'END'}, 'DIRECTION': {'DIRECTION', 'END'},
              'BOTH': {'SPEED', 'DIRECTION', 'END'}}


EXTREME_SNAP_PX, EXTREME_SNAP_FRAMES = 15.0, 4  # snap to an extreme this close on screen / along the path


# --- static data ---

ICON_DIR = os.path.join(os.path.dirname(__file__), "icons")


MODE_ICONS = {'OBJECT': 'OBJECT_DATAMODE', 'POSE': 'POSE_HLT'}


# Size / Strength are per brush, like sculpt: stored per brush in hidden vectors, and "_size" / "_strength"
# read/write the current brush's slot (so the UI and F / Shift+F radial control act on the current brush).
BRUSH_INDEX = {b[0]: i for i, b in enumerate(BRUSHES)}


DEFAULT_SIZE = 50


DEFAULT_STRENGTH = {'GRAB': 1.0, 'TWIST': 1.0}  # others 0.5


# Strength Pressure off by default, as Blender 5.3's sculpt brushes (essentials_brushes-mesh_sculpt.blend): Grab,
# Thumb (~ Slide Grab) and sculpt's Pose have it off; Smooth, Nudge, Pinch/Magnify, Relax Slide, Snake Hook, Density, Draw, Mask
# have it on. Size Pressure is off on all of them.
NO_STRENGTH_PRESSURE = {'GRAB', 'SLIDE_GRAB', 'TWIST'}


def timing_prop(brush, name):
    """Setting name of a drawn brush's timing setting: name = 'timing' / 'time_scale' / 'frames'."""
    return f"{brush.lower()}_{name}"
