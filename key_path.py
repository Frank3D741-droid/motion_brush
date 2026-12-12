"""The location keys of one target, mirror, key snapshot, and building them for a stroke."""
from bisect import bisect_right
import math

from mathutils import Matrix
from mathutils import Vector
import bpy
import numpy as np

from .runs import runs_where
from .properties import user_settings, file_settings, cycle_range
from . import world_cache
from .measure import measure_keys
from .targets import channelbag, selected_targets


def key_selected(k):
    """Selected as the Dope Sheet draws it: the key or either of its handles."""
    return k.select_control_point or k.select_left_handle or k.select_right_handle


def remove_keys_at(fc, f):
    for k in [k for k in fc.keyframe_points if abs(k.co.x - f) < 1e-4]:
        fc.keyframe_points.remove(k)
    fc.update()


def gaps(gone, kept):
    """(left, right, first, last) per run of consecutive removed frames in gone: the kept frames next to the run (None
    at the ends of the animation) and the run's first / last frame."""
    gone = set(gone)
    runs = runs_where(sorted(gone | set(kept)), lambda f: f in gone)
    return [(runs[i - 1][1][-1] if i else None, runs[i + 1][1][0] if i + 1 < len(runs) else None, fs[0], fs[-1])
            for i, (g, fs) in enumerate(runs) if g]


def pin_edge(fc, f):
    """A Free-handle key at frame f with the curve's value and slope there, unless the curve has a key at f: the curve
    outside the gap keeps its shape when the keys inside are deleted."""
    if any(abs(k.co.x - f) < 1e-4 for k in fc.keyframe_points):
        return
    slope = (fc.evaluate(f + 0.01) - fc.evaluate(f - 0.01)) / 0.02
    k = fc.keyframe_points.insert(f, fc.evaluate(f), options={'FAST'})
    k.handle_left_type = k.handle_right_type = 'FREE'
    k.handle_left, k.handle_right = (f - 1, k.co.y - slope), (f + 1, k.co.y + slope)


def cut_gap(fc, left, right, first, last):
    """Delete the keys of fc inside the gap, after pinning the kept frames on both sides (see pin_edge)."""
    for edge in (left, right):
        if edge is not None:
            pin_edge(fc, edge)
    lo = first - 1e-4 if left is None else left + 1e-4
    hi = last + 1e-4 if right is None else right - 1e-4
    while (k := next((k for k in fc.keyframe_points if lo <= k.co.x <= hi), None)):  # a removal makes the other references stale
        fc.keyframe_points.remove(k)
    fc.update()


class KeyPath:
    """Location keys of one object / pose bone. Per key frame f: location[f] channel values (live),
    start_world/start_location world/channel values at stroke start, jacobian[f] world-per-channel Jacobian."""

    def __init__(self, target):
        self.target, self.owner = target, target.id_data
        self.path = target.path_from_id("location") if isinstance(target, bpy.types.PoseBone) else "location"
        self.start_world, self.start_location, self.location, self.jacobian = {}, {}, {}, {}
        self.protected = set()  # key frames the mask (or Path Range) protects during this stroke
        self.anchors = set()  # Keep Ends: ends of the editable runs (in protected, but Complex may split next to them)
        self.shown = None  # (first, last) frame shown and editable in this stroke, None = all (shown_range)
        self.mirror = self.reflect = None  # Mirror on: the stroke's Mirror; the world reflection (3×3)
        self.cycle = None  # Cycle on: (Start, End), one pose; the keys between are a loop (see ring())
        self._fcs = self._idx = None  # cached F-Curves / frame -> key index (see fcurves(), index())
        self._locked = None  # per channel: its F-Curve is locked, read once per stroke (see locked())
        self._other = None  # key frames of the target's other channels, read once per stroke (see other_key_frames())
        self._frames = self._order = None  # cached sorted key frames / frame -> position (see frames())
        self.buffers = {}  # F-Curve -> [co, handle_left, handle_right] being edited (see write(), flush())
        self.touched = set()  # F-Curves written in this stroke: fc.update() in finish()
        self.moved = {}  # F-Curve -> frames (rounded) of keys whose value this stroke changed (see update_fcurves())

    def fcurves(self):
        if self._fcs is None:
            cb = channelbag(self.owner)
            self._fcs = [cb.fcurves.find(self.path, index=i) if cb else None for i in range(3)]
        return self._fcs

    def value_curves(self):
        """The location F-Curves that have keys, None for a channel without: Blender does not apply an F-Curve with no
        keys (the property keeps its own value) but fc.evaluate() gives 0 for it. Read each time: the first key
        inserted into an empty F-Curve changes the answer without the cached F-Curves being reset."""
        return [fc if fc and len(fc.keyframe_points) else None for fc in self.fcurves()]

    def locked(self):
        """Per channel: its F-Curve is locked (the Graph Editor's lock). Brushes leave a locked channel as it is."""
        if self._locked is None:
            self._locked = [bool(fc and fc.lock) for fc in self.fcurves()]
        return self._locked

    def channel_offset(self, f, delta):
        """Channel change that moves key f by the world offset delta. With locked channels: only the others move,
        to the reachable offset nearest delta (least squares)."""
        j, free = self.jacobian[f], [not lk for lk in self.locked()]
        if all(free):
            return j.inverted_safe() @ delta
        if not any(free):
            return Vector()
        # locked columns replaced by directions perpendicular to the free ones: solving then splits delta into the
        # free columns' part (the least-squares offset) and a perpendicular rest, which is dropped
        a = [j.col[i] for i, c in enumerate(free) if c]
        fill = iter([a[0].cross(a[1])] if len(a) == 2 else [a[0].orthogonal(), a[0].cross(a[0].orthogonal())])
        x = Matrix([j.col[i] if c else next(fill) for i, c in enumerate(free)]).transposed().inverted_safe() @ delta
        return Vector([v if c else 0.0 for v, c in zip(x, free)])

    def other_fcurves(self):
        """F-Curves of the target's channels other than location (rotation, scale, custom properties ...)."""
        cb = channelbag(self.owner)
        own = self.path[:-len(".location")] if isinstance(self.target, bpy.types.PoseBone) else None
        mine = (lambda p: p.startswith(own)) if own else (lambda p: not p.startswith("pose.bones["))
        return [fc for fc in (cb.fcurves if cb else ()) if fc.data_path != self.path and mine(fc.data_path)]

    def cut_other_channels(self, gone):
        """After the location keys at frames gone were removed: the same gaps in the target's other channels (rotation,
        scale, custom properties). Nothing with a locked location channel (its keys stay, so do the others)."""
        if any(self.locked()):
            return
        for fc, gap in ((fc, gap) for fc in self.other_fcurves() for gap in gaps(gone, self.sampled_frames())):
            cut_gap(fc, *gap)

    def other_key_frames(self):
        """Key frames of the target's channels other than location (rotation, scale ...): with the location keys, the
        keys the Dope Sheet shows on the target's row."""
        if self._other is None:
            cb = channelbag(self.owner)
            own = self.path[:-len(".location")] if isinstance(self.target, bpy.types.PoseBone) else None
            mine = (lambda p: p.startswith(own)) if own else (lambda p: not p.startswith("pose.bones["))
            self._other = {k.co.x for fc in (cb.fcurves if cb else ()) if fc.data_path != self.path
                           and mine(fc.data_path) for k in fc.keyframe_points}
        return self._other

    def in_edit_range(self, f):
        """Frame f is inside Path Range and the Cycle (keys outside are protected, see build_key_paths())."""
        c = self.cycle
        return is_shown(self.shown, f) and (not c or c[0] - 1e-4 <= f <= c[1] + 1e-4)

    def removable(self, f):
        """Key frame f has a key on an unlocked channel (what remove() can delete)."""
        return any(round(f, 3) in idx for idx, lk in zip(self.keyframe_number_by_frame(), self.locked()) if not lk)

    def keyframe_number_by_frame(self):
        """Per channel {frame (rounded): keyframe_points index}. Reset (None) whenever a key is inserted or
        removed: the collection reallocates, so keyframe references and indices go stale."""
        if self._idx is None:
            self._idx = [{round(k.co.x, 3): i for i, k in enumerate(fc.keyframe_points)} if fc else {}
                         for fc in self.fcurves()]
        return self._idx

    def keys_at(self, f):
        return [fc.keyframe_points[i] for fc, idx in zip(self.fcurves(), self.keyframe_number_by_frame())
                if fc and (i := idx.get(round(f, 3))) is not None]

    def selected_frames(self):
        """Key frames (rounded) whose keyframe is selected on any location channel, in one pass."""
        return {round(k.co.x, 3) for fc in self.fcurves() if fc for k in fc.keyframe_points if key_selected(k)}

    def is_selected(self, f):
        """Mask state of key frame f: its keyframe selection (any location channel)."""
        return any(key_selected(k) for k in self.keys_at(f))

    def set_selected(self, f, value):
        """Mask key frame f (and its mirror key): the key and both handles, as the Dope Sheet does."""
        for g in self.with_mirror_keys(f):
            for k in self.keys_at(g):
                k.select_control_point = k.select_left_handle = k.select_right_handle = value

    def fcurve_frames(self):
        return sorted({k.co.x for fc in self.fcurves() if fc for k in fc.keyframe_points})

    def sampled_frames(self):
        """Sampled key frames in order; cached until a key is added or removed (forget_frames())."""
        if self._frames is None:
            self._frames = sorted(self.location)
            self._order = {f: i for i, f in enumerate(self._frames)}
        return self._frames

    def order_of(self, f):
        """Index of key frame f in frames()."""
        self.sampled_frames()
        return self._order[f]

    def forget_frames(self):
        self._frames = self._order = None

    def edit_offset(self, f):
        """World offset of key f the brushes made since stroke start (L), without the mirror's share."""
        return self.jacobian[f] @ (self.location[f] - self.start_location[f])

    def mirror_key(self, f):
        """Frame of key f's mirror key (on this track) while both are editable, else None."""
        if not self.mirror or f in self.protected:
            return None
        g = self.mirror.mirrored_frame(f)
        return g if g is not None and g in self.location and g not in self.protected else None

    def seam(self):
        """(Start, End) of the loop whose two end keys are one pose: the Cycle, else Mirror Half's range; or None."""
        m = self.mirror
        return self.cycle or ((m.a, m.b) if m else None)

    def ring(self):
        """Cycle on and both seam keys there: the key frames Start .. End in order (End is Start again), else None."""
        if not self.cycle:
            return None
        a, b = self.cycle
        fr = [f for f in self.sampled_frames() if a - 1e-4 <= f <= b + 1e-4]
        return fr if len(fr) > 2 and abs(fr[0] - a) < 1e-4 and abs(fr[-1] - b) < 1e-4 else None

    def other_cycle_end(self, f):
        """The seam's other end key (Start and End are one pose of the loop) while both are editable, else None."""
        s = self.seam()
        if not s or f in self.protected:
            return None
        a, b = s
        g = b if abs(f - a) < 1e-4 else a if abs(f - b) < 1e-4 else None
        return g if g is not None and g in self.location and g not in self.protected else None

    def shared_edit_offset(self, f):
        """Key f's own offset (direct); Mirror Half's Start and End keys share the mean of theirs, so brushing either
        (or both, as they sit on one spot) moves both alike and the loop stays closed."""
        g = self.other_cycle_end(f)
        return self.edit_offset(f) if g is None else (self.edit_offset(f) + self.edit_offset(g)) / 2

    def with_mirror_keys(self, f):
        """Key f and the keys an edit of it moves too: its other cycle end, its mirror key and that one's other cycle
        end."""
        g = self.mirror_key(f)
        out = [f, self.other_cycle_end(f), g, self.other_cycle_end(g) if g is not None else None]
        return list(dict.fromkeys(k for k in out if k is not None))

    def mirrored_offset(self, f):
        """The mirror key's own offset, reflected (sculpt-like: both add up). A key that is its own mirror key
        keeps the part along the mirror plane: (own + reflected) / 2."""
        g = self.mirror_key(f)
        if g is None:
            return Vector()
        d = self.reflect @ self.shared_edit_offset(g)
        return (d - self.shared_edit_offset(f)) / 2 if g == f else d

    def world(self, f):
        if not self.mirror:
            return self.start_world[f] + self.shared_edit_offset(f)
        return self.start_world[f] + self.shared_edit_offset(f) + self.mirrored_offset(f)

    def channels(self, f):
        """Channel values that put key f at world(f)."""
        return self.start_location[f] + self.jacobian[f].inverted_safe() @ (self.world(f) - self.start_world[f])

    def channel_location(self, t):
        """Location channels at time t from the F-Curves (the static value where a channel has none)."""
        return Vector([fc.evaluate(t) if fc else self.target.location[c] for c, fc in enumerate(self.value_curves())])

    def basis_translation(self, t):
        """matrix_basis translation at time t: the channels, plus the object's delta location."""
        loc = self.channel_location(t)
        return loc if isinstance(self.target, bpy.types.PoseBone) else loc + Vector(self.target.delta_location)

    def world_at(self, t):
        """World point at any time t (also between keys) from the F-Curves at t, no scene evaluation. With a path
        cache: its baked frames around t (F / B / J interpolated between the two whole frames; exact on whole
        frames while only the target's own channels changed). Without: the nearest sampled key's Jacobian."""
        c = world_cache.lookup(self.target)
        a = math.floor(t)
        if c and c.has(a) and (t == a or c.has(a + 1)):
            loc = self.basis_translation(t)
            if t == a:
                return c.position(a, loc)
            s = t - a
            (w0, b0, j0), (w1, b1, j1) = c.data(a), c.data(a + 1)
            return w0.lerp(w1, s) + (j0 * (1.0 - s) + j1 * s) @ (loc - b0.lerp(b1, s))
        fr = self.sampled_frames()
        i = bisect_right(fr, t)
        k = min(fr[max(i - 1, 0):i + 1], key=lambda f: abs(f - t))
        loc = Vector([fc.evaluate(t) if fc else self.start_location[k][c] for c, fc in enumerate(self.value_curves())])
        return self.start_world[k] + self.jacobian[k] @ (loc - self.start_location[k])

    def path_array(self):
        """(frames, world points n×3) over the cache range from the current F-Curves, as numpy arrays: the channels
        are evaluated per frame, the position math (F + J (loc - B), as the cache's position()) for all frames at once.
        Empty arrays without a cache."""
        c = world_cache.lookup(self.target)
        if not c:
            return np.empty(0), np.empty((0, 3))
        fr, F, B, J = c.arrays()  # whole frames, world / basis translations n×3, Jacobians n×3×3
        times = fr.tolist()
        loc = np.array([[fc.evaluate(x) for x in times] if fc else [self.target.location[i]] * len(times)
                        for i, fc in enumerate(self.value_curves())]).T
        if not isinstance(self.target, bpy.types.PoseBone):
            loc += np.array(self.target.delta_location)
        return fr, F + np.einsum('nij,nj->ni', J, loc - B)

    def cached_path(self):
        """{whole frame: world point} over the cache range from the current F-Curves ({} without a cache)."""
        fr, pts = self.path_array()
        return {int(f): Vector(p) for f, p in zip(fr, pts)}

    def point(self, f):
        """World point of frame f: the key's own sample, or world_at() for a frame without a key."""
        return self.world(f) if f in self.location else self.world_at(f)

    def write(self, f, loc):
        """Set key frame f's own channel values (L). Without a mirror they are stored as they are; with one the
        stored value is world(f) (own + reflected offsets) and the mirror key is stored again too (a new key
        gets a mirror key first, see add_mirror_key)."""
        if f not in self.location:
            self.forget_frames()
        old = self.location.get(f, loc)
        loc = Vector([o if lk else v for v, o, lk in zip(loc, old, self.locked())])  # locked channels stay
        self.location[f] = loc
        if not self.mirror and not self.seam():
            return self.store(f, loc)
        if self.mirror and not self.keys_at(f):  # a new key (it may be sampled already, as Complex does)
            self.add_mirror_key(f)
        for g in self.with_mirror_keys(f):
            self.store(g, self.channels(g))

    def add_mirror_key(self, f):
        """Mirror: a new key at f gets a key at its mirrored frame (value from the path: shape unchanged), if that
        frame is shown and has none."""
        g = self.mirror.mirrored_frame(f)
        if g is not None and g not in self.location and is_shown(self.shown, g):
            self.flush()  # sampling may evaluate the scene
            measure_keys(bpy.context, self, [g])
            self.store(g, self.location[g])

    def store(self, f, loc):
        """Write channel values loc at key frame f (keys inserted where a channel has none). Existing keys are
        changed in a buffer (key + both handles moved by the same amount); flush() writes it with foreach_set and
        finish() runs fc.update(). Why: editing keys one by one through RNA (or fc.update()) tags the object for
        re-evaluation, so every mouse move would make Blender evaluate the whole frame (rig and deformed meshes);
        foreach_set only tags the action."""
        for i, (fc, idx) in enumerate(zip(self.fcurves(), self.keyframe_number_by_frame())):
            if self.locked()[i]:
                continue
            if fc is None:
                self.flush()
                self.target.location[i] = loc[i]
                self.owner.keyframe_insert(self.path, index=i, frame=f)
                self._fcs = self._idx = None
                continue
            ki = idx.get(round(f, 3))
            if ki is None:
                self.flush()  # inserting reallocates the keys: write the buffer first
                fc.keyframe_points.insert(f, loc[i])
                self._idx = None
                self.touched.add(fc)
                continue
            co, hl, hr = self.buffer(fc)
            d = loc[i] - co[2 * ki + 1]
            if d:
                self.moved.setdefault(fc, set()).add(round(f, 3))
            co[2 * ki + 1] += d
            hl[2 * ki + 1] += d
            hr[2 * ki + 1] += d

    def buffer(self, fc):
        """[co, handle_left, handle_right] of fc's keys as flat lists (read once, written by flush())."""
        if fc not in self.buffers:
            kps = fc.keyframe_points
            self.buffers[fc] = [[0.0] * (2 * len(kps)) for _ in range(3)]
            for attr, buf in zip(("co", "handle_left", "handle_right"), self.buffers[fc]):
                kps.foreach_get(attr, buf)
        return self.buffers[fc]

    def flush(self):
        """Write the buffered keys (foreach_set: tags only the action, no re-evaluation of the object)."""
        for fc, bufs in self.buffers.items():
            for attr, buf in zip(("co", "handle_left", "handle_right"), bufs):
                fc.keyframe_points.foreach_set(attr, buf)
            self.touched.add(fc)
        self.buffers.clear()

    def update_fcurves(self):
        """At the end of a stroke: flush, moved keys with fixed handles (Free / Aligned) to Auto Clamped -- a fixed
        handle keeps its old slope on the moved key (a flat one on a slope makes the curve step at the key) --, then
        fc.update() (sort, recalculate auto handles) once per F-Curve."""
        self.flush()
        for fc, frames in self.moved.items():
            for k in fc.keyframe_points:
                if round(k.co.x, 3) in frames and {k.handle_left_type, k.handle_right_type} & {'FREE', 'ALIGNED'}:
                    k.handle_left_type = k.handle_right_type = 'AUTO_CLAMPED'
        for fc in self.touched:
            fc.update()
        self.touched.clear()
        self.moved.clear()

    def remove(self, f, mirrored=True):
        """Delete key frame f (and its mirror key); keys on locked channels stay."""
        if mirrored:
            for g in self.with_mirror_keys(f)[1:]:
                self.remove(g, mirrored=False)
        self.flush()  # removing reallocates the keys: write the buffer first
        for fc in (fc for fc, lk in zip(self.fcurves(), self.locked()) if fc and not lk):
            remove_keys_at(fc, f)
        self._idx = None
        self.forget_frames()
        for d in (self.start_world, self.start_location, self.location, self.jacobian):
            d.pop(f, None)


# keyframe state saved at stroke start, restored on Esc / right-click (types first: fc.update() then recomputes the
# auto handles from the restored positions exactly as before)
KEY_ATTRS = ("handle_left_type", "handle_right_type", "interpolation", "easing", "back", "amplitude", "period",
             "co", "handle_left", "handle_right", "select_control_point", "select_left_handle", "select_right_handle")


def key_snapshot(key_path):
    """(channel values now, per channel None (no F-Curve) or [key attribute tuples])."""
    keep = lambda v: tuple(v) if hasattr(v, "__len__") and not isinstance(v, str) else v
    return Vector(key_path.target.location), [
        None if fc is None else [tuple(keep(getattr(k, a)) for a in KEY_ATTRS) for k in fc.keyframe_points]
        for fc in key_path.fcurves()]


def key_restore(key_path, snap):
    """Put the track's location keys back as snapshot() saw them; F-Curves made during the stroke are removed."""
    loc, keys = snap
    key_path.buffers.clear()  # unwritten edits of the stroke are dropped
    key_path.touched.clear()
    key_path.moved.clear()
    key_path._fcs = key_path._idx = None
    cb = channelbag(key_path.owner)
    for fc, saved in zip(key_path.fcurves(), keys):
        if saved is None:
            if fc:
                cb.fcurves.remove(fc)
            continue
        fc.keyframe_points.clear()
        fc.keyframe_points.add(len(saved))
        for k, values in zip(fc.keyframe_points, saved):
            for a, v in zip(KEY_ATTRS, values):
                setattr(k, a, v)
        fc.update()
    key_path.target.location = loc
    key_path._fcs = key_path._idx = None
    key_path.forget_frames()


def mask_locked(key_path, invert):
    """Key frames the mask protects: unselected keys (selected ones with Invert)."""
    sel = key_path.selected_frames()
    return {f for f in key_path.sampled_frames() if (round(f, 3) in sel) == invert}


def shown_range(context):
    """(first, last) frame the brush shows and edits: Around Frame = the current frame - Before .. + After (like the
    built-in motion path's Around Frame); All = None (no limit)."""
    now = context.scene.frame_current
    return (now - file_settings().range_before, now + file_settings().range_after) \
        if file_settings().path_range == 'AROUND' else None


def is_shown(rng, f):
    return rng is None or rng[0] <= f <= rng[1]


# --- mirror: a time symmetry over the range [a, b] (+ an optional reflection), applied like sculpt's symmetry ---

class Mirror:
    """Which frame a key is mirrored to: [a, b] is the range (b = a, the same pose), f <-> f + half the range,
    wrapping."""

    def __init__(self, a, b):
        self.a, self.b = float(min(a, b)), float(max(a, b))

    @classmethod
    def from_settings(cls):
        return cls(*cycle_range())

    def whole_frames(self):
        """Do the pairs land on whole frames? An odd length would give half frames, so it has no pairs."""
        return abs((self.b - self.a) % 2) < 1e-4

    def mirrored_frame(self, f):
        """Counterpart frame of frame f; None outside [a, b], for an empty range, and for an odd length
        (see whole_frames)."""
        a, b, eps = self.a, self.b, 1e-4
        if b - a < 1 or not a - eps <= f <= b + eps or not self.whole_frames():
            return None
        g = f + (b - a) / 2
        return g - (b - a) if g >= b - eps else g


def mirror_space(target):
    """World matrix of the space the mirror planes live in: the armature for a bone, the parent space for an object
    (world without a parent)."""
    obj = target.id_data
    return obj.matrix_world.copy() if isinstance(target, bpy.types.PoseBone) \
        else obj.matrix_world @ obj.matrix_basis.inverted_safe()


def mirror_origin(target):
    """World position of the target's location 0: the origin of the space its location channels live in (an object:
    its parent space's origin, the world origin without a parent; a bone: its rest head)."""
    obj = target.id_data
    if isinstance(target, bpy.types.PoseBone):
        return obj.matrix_world @ target.bone.head_local
    return mirror_space(target).translation.copy()


def reflection(target, axes):
    """World 3×3 mirroring an offset across the mirror space's planes picked by axes (X / Y / Z); none = identity."""
    s = mirror_space(target).to_3x3()
    return s @ Matrix.Diagonal([-1.0 if on else 1.0 for on in axes]) @ s.inverted_safe()


def run_ends(frames, protected, ring=False):
    """First and last frame of every run (two keys or more) of consecutive unprotected frames. ring: frames is a
    loop (its first and last frame are one pose): a run through the seam is one run, and a loop that is all one run
    has no ends."""
    runs = [run for blocked, run in runs_where(frames, lambda f: f in protected) if not blocked]
    if ring and runs and runs[0][0] == frames[0] and runs[-1][-1] == frames[-1]:
        if len(runs) == 1:
            return set()
        runs = [runs[-1] + runs[0], *runs[1:-1]]
    return {f for run in runs if len(run) > 1 for f in (run[0], run[-1])}


def build_key_paths(context, masked=True):
    """Tracks of the selected objects / bones, sampled; keys outside Path Range locked, and (masked) the mask's."""
    key_paths = [t for t in map(KeyPath, selected_targets(context)) if t.fcurve_frames()]
    if key_paths:
        # only stale / missing frames (none when nothing changed)
        world_cache.fill(context, [t.target for t in key_paths])
    fs = file_settings()
    a, b = cycle_range()
    cycle = (a, b) if fs.cycle_on and b - a >= 1 else None
    for t in key_paths:
        measure_keys(context, t, t.fcurve_frames())
        t.cycle = cycle
    if masked and fs.use_mask:
        for t in key_paths:
            t.protected = mask_locked(t, fs.mask_invert)
            if user_settings().keep_mask_ends:
                ring = t.ring()
                t.anchors = run_ends(ring or t.sampled_frames(), t.protected, ring=bool(ring))
    rng = shown_range(context)  # keys outside Path Range: not shown, so not edited
    for t in key_paths:
        t.shown = rng
        t.protected |= {f for f in t.sampled_frames() if not is_shown(rng, f)}
        if cycle:  # keys outside the Cycle are not edited (they stay neighbours, as masked keys do)
            t.protected |= {f for f in t.sampled_frames() if not cycle[0] - 1e-4 <= f <= cycle[1] + 1e-4}
        t.anchors = {f for f in t.anchors if is_shown(rng, f)}
        t.protected |= t.anchors
    if file_settings().mirror_mode == 'HALF_OFFSET':  # each track mirrors with itself
        m = Mirror.from_settings()
        for t in key_paths:
            t.mirror, t.reflect = m, reflection(t.target, file_settings().mirror_axes)
    return key_paths
