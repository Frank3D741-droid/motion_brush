"""The kinds of Space Switch. Every kind has the same names (duck typing), so Bake Back, FK and the brush gesture ask the
kind instead of looking at constraint types:
  brush              the brush that makes it, also what MotionBrushSpaceSwitchLink.kind keeps
  parts              the channels it gives when baked back
  carries_transform  its empty is a whole transform: FK can put it under another
  owns(constraints)  are these exactly what this kind added on one holder (a check before anything is deleted)
  axis(constraints)  the local axis an Aim aims, (index, sign), else None
  make(context, point, lock)  make it for the selected targets (IK: made by its own gesture)
Which kind a Space Switch is, is kept on its link when it is made: it is not guessed from constraints, which may be anyone's."""
from typing import Callable, NamedTuple

from .setup import AXIS_OF_TRACK, aimed, make_aims, make_world_transforms, make_locations


class SwitchKind(NamedTuple):
    brush: str
    parts: frozenset
    carries_transform: bool
    owns: Callable
    axis: Callable
    make: Callable


def moves_location(c):
    return c.type == 'TRANSFORM' and c.map_to == 'LOCATION'


def owns_location(constraints):
    return len(constraints) == 1 and moves_location(constraints[0])


def owns_aim(constraints):
    types = [c.type for c in constraints]
    return set(types) <= {'DAMPED_TRACK', 'TRANSFORM'} and types.count('DAMPED_TRACK') == 1 \
        and types.count('TRANSFORM') in (0, 2) and not any(map(moves_location, constraints))


def owns_world_transform(constraints):
    return constraints[0].type == 'COPY_TRANSFORMS' and len(constraints) <= 2 and all(map(moves_location, constraints[1:]))


def aim_axis(constraints):
    return next((AXIS_OF_TRACK[c.track_axis] for c in constraints if c.type == 'DAMPED_TRACK'), None)


def no_axis(constraints):
    return None


KINDS = {k.brush: k for k in (
    SwitchKind('AIM', frozenset({'rotation'}), False, owns_aim, aim_axis, make_aims),
    SwitchKind('WORLD_LOCATION', frozenset({'location'}), False, owns_location, no_axis, make_locations),
    SwitchKind('IK', frozenset(), False, lambda constraints: False, no_axis, None),  # its joints are World Transforms
    SwitchKind('WORLD_TRANSFORM', frozenset({'location', 'rotation', 'scale'}), True, owns_world_transform, no_axis, make_world_transforms))}


def kind_of(link):
    """The kind of this Space Switch. A link made before kinds were kept has none: then the first kind that owns every
    constraint held (read only, nothing is written)."""
    if link.kind in KINDS:
        return KINDS[link.kind]
    held = aimed(link)
    return next((kind for kind in KINDS.values()
                 if held and all(kind.owns(constraints) for _, constraints in held)), None)


def unexpected(link, constraints):
    """Why these are not exactly what the link's kind added (so nothing gets deleted by mistake), or None."""
    kind = kind_of(link)
    return None if kind and kind.owns(constraints) else ", ".join(c.name for c in constraints)
