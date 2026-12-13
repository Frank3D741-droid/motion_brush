"""Complex: split the widest key gap in the brush with a location key at its middle frame (value from the path: shape
unchanged). The gaps are between the target's key frames on any channel (the Dope Sheet's row), so a bone with one
location key still gets keys between its rotation keys. Both ends must be editable (not masked, inside Path Range and
the Cycle; Keep Ends keys count): a gap next to a protected key is never split. A gap is 2 frames or more: the middle
is a whole frame. A target with one key frame, or keys on every frame, has nothing to split: the stroke says so."""
import random
from itertools import pairwise

from ..measure import measure_keys
from .shared.base import DabBrush
from .shared.screen import screen


def key_frames_and_blocked(key_path):
    """(the key frames of the target's row, in order; the ones no gap may border)."""
    other = key_path.other_key_frames() - set(key_path.location)
    outside = {f for f in other if not key_path.in_edit_range(f)}
    # the ends Keep Ends holds still can still border a split
    blocked = key_path.protected - key_path.anchors | outside
    frames = sorted(set(key_path.sampled_frames()) | other)
    return frames, blocked


def splittable_gaps(frames, blocked):
    """[(width, a, b)]: the gaps of 2 frames or more between neighbouring key frames that no protected key borders."""
    gaps = [(b - a, a, b) for a, b in pairwise(frames) if b - a >= 2 and not {a, b} & blocked]
    return gaps


def key_frame_count(key_path):
    count = len(key_frames_and_blocked(key_path)[0])
    plural = "" if count == 1 else "s"
    return f"{key_path.target.name} ({count} key frame{plural})"


def nothing_to_split(key_paths):
    """Why a Complex stroke could not add a key anywhere (no target has a gap to split), or None."""
    if any(splittable_gaps(*key_frames_and_blocked(k)) for k in key_paths):
        return None
    names = ", ".join(map(key_frame_count, key_paths))
    why = "Complex: nothing to split. It adds a key in the middle of a gap of 2 or more frames between two editable"
    return f"{why} keys: {names}"


def dab_complex(context, region, key_path, center, r, strength):
    if random.random() > strength:
        return
    frames, blocked = key_frames_and_blocked(key_path)

    def under_brush(f):
        s = screen(region, key_path.point(f))
        return s is not None and (s - center).length < r

    inside = {f for f in frames if f not in blocked and under_brush(f)}
    gaps = [gap for gap in splittable_gaps(frames, blocked) if gap[1] in inside or gap[2] in inside]
    if not gaps:
        return
    _, a, b = max(gaps)
    middle = float(round((a + b) / 2))
    measure_keys(context, key_path, [middle])
    key_path.write(middle, key_path.location[middle])
    key_path.flush()  # the next track's sample() may evaluate the scene


class Complex(DabBrush):
    def press(self, context, event):
        why = nothing_to_split(self.stroke.key_paths)
        if why:
            return why  # the stroke is cancelled with this message
        return super().press(context, event)

    def dab(self, context, key_path, center, r, strength):
        dab_complex(context, self.stroke.region, key_path, center, r, strength)
