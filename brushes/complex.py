"""Complex: split the widest key gap in the brush with a location key at its middle frame (value from the path: shape
unchanged). The gaps are between the target's key frames on any channel (the Dope Sheet's row), so a bone with one
location key still gets keys between its rotation keys. Both ends must be editable (not masked, inside Path Range and
the Cycle; Keep Ends keys count): a gap next to a protected key is never split. A gap is 2 frames or more: the middle
is a whole frame. A target with one key frame, or keys on every frame, has nothing to split: the stroke says so."""
import random

from .shared.base import DabBrush
from .shared.screen import screen
from ..measure import measure_keys


def key_frames_and_blocked(key_path):
    """(the key frames of the target's row, in order; the ones no gap may border)."""
    other = key_path.other_key_frames() - set(key_path.location)
    # the ends Keep Ends holds still can still border a split
    blocked = key_path.protected - key_path.anchors | {f for f in other if not key_path.in_edit_range(f)}
    return sorted(set(key_path.sampled_frames()) | other), blocked


def splittable_gaps(frames, blocked):
    """[(width, a, b)]: the gaps of 2 frames or more between neighbouring key frames that no protected key borders."""
    return [(b - a, a, b) for a, b in zip(frames, frames[1:]) if b - a >= 2 and not {a, b} & blocked]


def nothing_to_split(key_paths):
    """Why a Complex stroke could not add a key anywhere (no target has a gap to split), or None."""
    if any(splittable_gaps(*key_frames_and_blocked(k)) for k in key_paths):
        return None
    counts = [(k.target.name, len(key_frames_and_blocked(k)[0])) for k in key_paths]
    names = ", ".join(f"{name} ({n} key frame{'' if n == 1 else 's'})" for name, n in counts)
    return ("Complex: nothing to split. It adds a key in the middle of a gap of 2 or more frames between two editable "
            f"keys: {names}")


def dab_complex(context, region, key_path, center, r, strength):
    if random.random() > strength:
        return
    fr, blocked = key_frames_and_blocked(key_path)
    near = lambda f: (s := screen(region, key_path.point(f))) is not None and (s - center).length < r
    inside = {f for f in fr if f not in blocked and near(f)}
    mid = lambda a, b: float(round((a + b) / 2))
    gaps = [g for g in splittable_gaps(fr, blocked) if g[1] in inside or g[2] in inside]
    if gaps:
        _, a, b = max(gaps)
        m = mid(a, b)
        measure_keys(context, key_path, [m])
        key_path.write(m, key_path.location[m])
        key_path.flush()  # the next track's sample() may evaluate the scene


class Complex(DabBrush):
    def press(self, context, event):
        if why := nothing_to_split(self.stroke.key_paths):
            return why  # the stroke is cancelled with this message
        super().press(context, event)

    def dab(self, context, key_path, center, r, strength):
        dab_complex(context, self.stroke.region, key_path, center, r, strength)
