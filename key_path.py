"""The location keys of one target, mirror, key snapshot, and building them for a stroke."""
import math
from bisect import bisect_right

import bpy
import numpy as np
from mathutils import Matrix, Vector

from . import world_cache
from .measure import measure_keys
from .properties import cycle_range, file_settings, user_settings
from .runs import runs_where
from .targets import channelbag, selected_targets


def key_selected(k):
    """Selected as the Dope Sheet draws it: the key or either of its handles."""
    selected = k.select_control_point or k.select_left_handle or k.select_right_handle
    return selected


def has_key_at(fc, f):
    return any(abs(k.co.x - f) < 1e-4 for k in fc.keyframe_points)


def remove_keys_at(fc, f):
    for k in [k for k in fc.keyframe_points if abs(k.co.x - f) < 1e-4]:
        fc.keyframe_points.remove(k)
    fc.update()


# ---- deleting the same stretch of time in the other channels (Trim)

def gaps(gone, kept):
    """(left, right, first, last) per run of consecutive removed frames in gone: the kept frames next to the run (None
    at the ends of the animation) and the run's first / last frame."""
    gone = set(gone)
    runs = runs_where(sorted(gone | set(kept)), lambda f: f in gone)

    def gap(i, removed):
        left = runs[i - 1][1][-1] if i else None
        right = runs[i + 1][1][0] if i + 1 < len(runs) else None
        return left, right, removed[0], removed[-1]

    found = [gap(i, frames) for i, (is_gone, frames) in enumerate(runs) if is_gone]
    return found


def pin_edge(fc, f):
    """A Free-handle key at frame f with the curve's value and slope there, unless the curve has a key at f: the curve
    outside the gap keeps its shape when the keys inside are deleted."""
    if has_key_at(fc, f):
        return
    slope = (fc.evaluate(f + 0.01) - fc.evaluate(f - 0.01)) / 0.02
    k = fc.keyframe_points.insert(f, fc.evaluate(f), options={'FAST'})
    k.handle_left_type = k.handle_right_type = 'FREE'
    k.handle_left, k.handle_right = (f - 1, k.co.y - slope), (f + 1, k.co.y + slope)


def first_key_between(fc, low, high):
    key = next((k for k in fc.keyframe_points if low <= k.co.x <= high), None)
    return key


def cut_gap(fc, left, right, first, last):
    """Delete the keys of fc inside the gap, after pinning the kept frames on both sides (see pin_edge)."""
    for edge in (left, right):
        if edge is not None:
            pin_edge(fc, edge)
    low = first - 1e-4 if left is None else left + 1e-4
    high = last + 1e-4 if right is None else right - 1e-4
    while True:  # one at a time: a removal makes the other key references stale
        key = first_key_between(fc, low, high)
        if not key:
            break
        fc.keyframe_points.remove(key)
    fc.update()


def spare_directions(columns):
    """Directions perpendicular to the free Jacobian columns (one or two of them)."""
    if len(columns) == 2:
        return [columns[0].cross(columns[1])]
    first = columns[0].orthogonal()
    return [first, columns[0].cross(first)]


def value_at(fc, t, static):
    """The F-Curve's value at time t; the static value for a channel without one."""
    return fc.evaluate(t) if fc else static


class KeyPath:
    """Location keys of one object / pose bone. Per key frame f: location[f] channel values (live),
    start_world/start_location world/channel values at stroke start, jacobian[f] world-per-channel Jacobian."""

    def __init__(self, target):
        self.target, self.owner = target, target.id_data
        self.is_bone = isinstance(target, bpy.types.PoseBone)
        self.path = target.path_from_id("location") if self.is_bone else "location"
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

    # ---- the F-Curves

    def fcurves(self):
        if self._fcs is None:
            bag = channelbag(self.owner)

            def find(i):
                return bag.fcurves.find(self.path, index=i) if bag else None

            self._fcs = [find(i) for i in range(3)]
        return self._fcs

    def value_curves(self):
        """The location F-Curves that have keys, None for a channel without: Blender does not apply an F-Curve with no
        keys (the property keeps its own value) but fc.evaluate() gives 0 for it. Read each time: the first key
        inserted into an empty F-Curve changes the answer without the cached F-Curves being reset."""

        def with_keys(fc):
            return fc if fc and len(fc.keyframe_points) else None

        curves = list(map(with_keys, self.fcurves()))
        return curves

    def locked(self):
        """Per channel: its F-Curve is locked (the Graph Editor's lock). Brushes leave a locked channel as it is."""
        if self._locked is None:
            self._locked = [bool(fc and fc.lock) for fc in self.fcurves()]
        return self._locked

    def is_own_path(self, data_path):
        """The F-Curve belongs to this target (a bone's own, or the object's but no bone's)."""
        if self.is_bone:
            return data_path.startswith(self.path[:-len(".location")])
        return not data_path.startswith("pose.bones[")

    def channel_offset(self, f, delta):
        """Channel change that moves key f by the world offset delta. With locked channels: only the others move,
        to the reachable offset nearest delta (least squares)."""
        jacobian, free = self.jacobian[f], [not is_locked for is_locked in self.locked()]
        if all(free):
            return jacobian.inverted_safe() @ delta
        if not any(free):
            return Vector()
        # locked columns replaced by directions perpendicular to the free ones: solving then splits delta into the
        # free columns' part (the least-squares offset) and a perpendicular rest, which is dropped
        fill = iter(spare_directions([jacobian.col[i] for i, is_free in enumerate(free) if is_free]))

        def column(i):
            return jacobian.col[i] if free[i] else next(fill)

        columns = [column(i) for i in range(3)]
        solved = Matrix(columns).transposed().inverted_safe() @ delta

        def unless_locked(v, is_free):
            return v if is_free else 0.0

        offset = Vector(list(map(unless_locked, solved, free)))
        return offset

    def other_fcurves(self):
        """F-Curves of the target's channels other than location (rotation, scale, custom properties ...)."""
        bag = channelbag(self.owner)
        curves = bag.fcurves if bag else ()
        others = [fc for fc in curves if fc.data_path != self.path and self.is_own_path(fc.data_path)]
        return others

    def cut_other_channels(self, gone):
        """After the location keys at frames gone were removed: the same gaps in the target's other channels (rotation,
        scale, custom properties). Nothing with a locked location channel (its keys stay, so do the others)."""
        if any(self.locked()):
            return
        cuts = [(fc, gap) for fc in self.other_fcurves() for gap in gaps(gone, self.sampled_frames())]
        for fc, gap in cuts:
            cut_gap(fc, *gap)

    def other_key_frames(self):
        """Key frames of the target's channels other than location (rotation, scale ...): with the location keys, the
        keys the Dope Sheet shows on the target's row."""
        if self._other is None:
            self._other = {k.co.x for fc in self.other_fcurves() for k in fc.keyframe_points}
        return self._other

    # ---- which keys there are

    def in_edit_range(self, f):
        """Frame f is inside Path Range and the Cycle (keys outside are protected, see build_key_paths())."""
        if not is_shown(self.shown, f):
            return False
        inside = not self.cycle or self.cycle[0] - 1e-4 <= f <= self.cycle[1] + 1e-4
        return inside

    def removable(self, f):
        """Key frame f has a key on an unlocked channel (what remove() can delete)."""
        by_channel = zip(self.keyframe_number_by_frame(), self.locked())
        has_key = any(round(f, 3) in numbers for numbers, is_locked in by_channel if not is_locked)
        return has_key

    def keyframe_number_by_frame(self):
        """Per channel {frame (rounded): keyframe_points index}. Reset (None) whenever a key is inserted or
        removed: the collection reallocates, so keyframe references and indices go stale."""
        def numbers(fc):
            numbers_by_frame = {round(k.co.x, 3): i for i, k in enumerate(fc.keyframe_points)} if fc else {}
            return numbers_by_frame

        if self._idx is None:
            self._idx = [numbers(fc) for fc in self.fcurves()]
        return self._idx

    def keys_at(self, f):
        found = []
        for fc, numbers in zip(self.fcurves(), self.keyframe_number_by_frame()):
            number = numbers.get(round(f, 3))
            if fc and number is not None:
                found.append(fc.keyframe_points[number])
        return found

    def keys(self):
        """Every location key of every channel."""
        for fc in self.fcurves():
            if fc:
                yield from fc.keyframe_points

    def selected_frames(self):
        """Key frames (rounded) whose keyframe is selected on any location channel, in one pass."""
        frames = {round(k.co.x, 3) for k in self.keys() if key_selected(k)}
        return frames

    def is_selected(self, f):
        """Mask state of key frame f: its keyframe selection (any location channel)."""
        return any(key_selected(k) for k in self.keys_at(f))

    def set_selected(self, f, value):
        """Mask key frame f (and its mirror key): the key and both handles, as the Dope Sheet does."""
        for g in self.with_mirror_keys(f):
            for k in self.keys_at(g):
                k.select_control_point = k.select_left_handle = k.select_right_handle = value

    def fcurve_frames(self):
        return sorted({k.co.x for k in self.keys()})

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

    # ---- mirror and cycle: which keys move together

    def edit_offset(self, f):
        """World offset of key f the brushes made since stroke start (L), without the mirror's share."""
        return self.jacobian[f] @ (self.location[f] - self.start_location[f])

    def editable_key(self, f):
        """f when it is a sampled key that no mask protects, else None."""
        editable = f if f is not None and f in self.location and f not in self.protected else None
        return editable

    def mirror_key(self, f):
        """Frame of key f's mirror key (on this track) while both are editable, else None."""
        if not self.mirror or f in self.protected:
            return None
        return self.editable_key(self.mirror.mirrored_frame(f))

    def seam(self):
        """(Start, End) of the loop whose two end keys are one pose: the Cycle, else Mirror Half's range; or None."""
        if self.cycle:
            return self.cycle
        return (self.mirror.a, self.mirror.b) if self.mirror else None

    def ring(self):
        """Cycle on and both seam keys there: the key frames Start .. End in order (End is Start again), else None."""
        if not self.cycle:
            return None
        a, b = self.cycle
        frames = [f for f in self.sampled_frames() if a - 1e-4 <= f <= b + 1e-4]
        if len(frames) > 2 and abs(frames[0] - a) < 1e-4 and abs(frames[-1] - b) < 1e-4:
            return frames
        return None

    def other_cycle_end(self, f):
        """The seam's other end key (Start and End are one pose of the loop) while both are editable, else None."""
        seam = self.seam()
        if not seam or f in self.protected:
            return None
        a, b = seam
        if abs(f - a) < 1e-4:
            return self.editable_key(b)
        return self.editable_key(a) if abs(f - b) < 1e-4 else None

    def shared_edit_offset(self, f):
        """Key f's own offset (direct); Mirror Half's Start and End keys share the mean of theirs, so brushing either
        (or both, as they sit on one spot) moves both alike and the loop stays closed."""
        g = self.other_cycle_end(f)
        offset = self.edit_offset(f) if g is None else (self.edit_offset(f) + self.edit_offset(g)) / 2
        return offset

    def with_mirror_keys(self, f):
        """Key f and the keys an edit of it moves too: its other cycle end, its mirror key and that one's other cycle
        end."""
        g = self.mirror_key(f)
        keys = [f, self.other_cycle_end(f), g]
        if g is not None:
            keys.append(self.other_cycle_end(g))
        return list(dict.fromkeys(k for k in keys if k is not None))

    def mirrored_offset(self, f):
        """The mirror key's own offset, reflected (sculpt-like: both add up). A key that is its own mirror key
        keeps the part along the mirror plane: (own + reflected) / 2."""
        g = self.mirror_key(f)
        if g is None:
            return Vector()
        d = self.reflect @ self.shared_edit_offset(g)
        return (d - self.shared_edit_offset(f)) / 2 if g == f else d

    # ---- where keys and the path are

    def world(self, f):
        own = self.start_world[f] + self.shared_edit_offset(f)
        return own + self.mirrored_offset(f) if self.mirror else own

    def channels(self, f):
        """Channel values that put key f at world(f)."""
        values = self.start_location[f] + self.jacobian[f].inverted_safe() @ (self.world(f) - self.start_world[f])
        return values

    def channel_location(self, t):
        """Location channels at time t from the F-Curves (the static value where a channel has none)."""
        curves = enumerate(self.value_curves())
        location = Vector([value_at(fc, t, self.target.location[c]) for c, fc in curves])
        return location

    def basis_translation(self, t):
        """matrix_basis translation at time t: the channels, plus the object's delta location."""
        location = self.channel_location(t)
        translation = location if self.is_bone else location + Vector(self.target.delta_location)
        return translation

    def cached_world_at(self, cache, a, t):
        """world_at() between the cache's whole frames a and a + 1."""
        location = self.basis_translation(t)
        if t == a:
            return cache.position(a, location)
        s = t - a
        (w0, b0, j0), (w1, b1, j1) = cache.data(a), cache.data(a + 1)
        point = w0.lerp(w1, s) + (j0 * (1.0 - s) + j1 * s) @ (location - b0.lerp(b1, s))
        return point

    def sampled_world_at(self, t):
        """world_at() from the nearest sampled key's Jacobian."""
        frames = self.sampled_frames()
        i = bisect_right(frames, t)
        k = min(frames[max(i - 1, 0):i + 1], key=lambda f: abs(f - t))
        curves = enumerate(self.value_curves())
        location = Vector([value_at(fc, t, self.start_location[k][c]) for c, fc in curves])
        return self.start_world[k] + self.jacobian[k] @ (location - self.start_location[k])

    def world_at(self, t):
        """World point at any time t (also between keys) from the F-Curves at t, no scene evaluation. With a path
        cache: its baked frames around t (F / B / J interpolated between the two whole frames; exact on whole
        frames while only the target's own channels changed). Without: the nearest sampled key's Jacobian."""
        cache = world_cache.lookup(self.target)
        a = math.floor(t)
        if cache and cache.has(a) and (t == a or cache.has(a + 1)):
            return self.cached_world_at(cache, a, t)
        return self.sampled_world_at(t)

    def path_array(self):
        """(frames, world points n×3) over the cache range from the current F-Curves, as numpy arrays: the channels
        are evaluated per frame, the position math (F + J (loc - B), as the cache's position()) for all frames at once.
        Empty arrays without a cache."""
        cache = world_cache.lookup(self.target)
        if not cache:
            return np.empty(0), np.empty((0, 3))
        frames, world, basis, jacobians = cache.arrays()  # whole frames, translations n×3, Jacobians n×3×3
        times = frames.tolist()

        def samples(i, fc):
            if fc:
                return [fc.evaluate(x) for x in times]
            return [self.target.location[i]] * len(times)

        location = np.array([samples(i, fc) for i, fc in enumerate(self.value_curves())]).T
        if not self.is_bone:
            location += np.array(self.target.delta_location)
        points = frames, world + np.einsum('nij,nj->ni', jacobians, location - basis)
        return points

    def cached_path(self):
        """{whole frame: world point} over the cache range from the current F-Curves ({} without a cache)."""
        frames, points = self.path_array()
        return {int(f): Vector(p) for f, p in zip(frames, points)}

    def point(self, f):
        """World point of frame f: the key's own sample, or world_at() for a frame without a key."""
        point = self.world(f) if f in self.location else self.world_at(f)
        return point

    # ---- editing

    def write(self, f, location):
        """Set key frame f's own channel values (L). Without a mirror they are stored as they are; with one the
        stored value is world(f) (own + reflected offsets) and the mirror key is stored again too (a new key
        gets a mirror key first, see add_mirror_key)."""
        if f not in self.location:
            self.forget_frames()
        old = self.location.get(f, location)

        def keep_locked(value, before, is_locked):
            return before if is_locked else value

        location = Vector(list(map(keep_locked, location, old, self.locked())))
        self.location[f] = location
        if not self.mirror and not self.seam():
            self.store(f, location)
            return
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

    def store(self, f, location):
        """Write channel values at key frame f (keys inserted where a channel has none). Existing keys are
        changed in a buffer (key + both handles moved by the same amount); flush() writes it with foreach_set and
        finish() runs fc.update(). Why: editing keys one by one through RNA (or fc.update()) tags the object for
        re-evaluation, so every mouse move would make Blender evaluate the whole frame (rig and deformed meshes);
        foreach_set only tags the action."""
        channels = zip(self.fcurves(), self.keyframe_number_by_frame())
        for i, (fc, numbers) in enumerate(channels):
            if self.locked()[i]:
                continue
            if fc is None:
                self.new_fcurve_key(i, f, location[i])
            elif round(f, 3) not in numbers:
                self.insert_key(fc, f, location[i])
            else:
                self.buffer_value(fc, numbers[round(f, 3)], f, location[i])

    def new_fcurve_key(self, i, f, value):
        self.flush()
        self.target.location[i] = value
        self.owner.keyframe_insert(self.path, index=i, frame=f)
        self._fcs = self._idx = None

    def insert_key(self, fc, f, value):
        self.flush()  # inserting reallocates the keys: write the buffer first
        fc.keyframe_points.insert(f, value)
        self._idx = None
        self.touched.add(fc)

    def buffer_value(self, fc, number, f, value):
        co, handle_left, handle_right = self.buffer(fc)
        d = value - co[2 * number + 1]
        if d:
            self.moved.setdefault(fc, set()).add(round(f, 3))
        co[2 * number + 1] += d
        handle_left[2 * number + 1] += d
        handle_right[2 * number + 1] += d

    def buffer(self, fc):
        """[co, handle_left, handle_right] of fc's keys as flat lists (read once, written by flush())."""
        if fc not in self.buffers:
            kps = fc.keyframe_points
            self.buffers[fc] = [[0.0] * (2 * len(kps)) for _ in range(3)]
            for attribute, values in zip(BUFFERED, self.buffers[fc]):
                kps.foreach_get(attribute, values)
        return self.buffers[fc]

    def flush(self):
        """Write the buffered keys (foreach_set: tags only the action, no re-evaluation of the object)."""
        for fc, buffers in self.buffers.items():
            for attribute, values in zip(BUFFERED, buffers):
                fc.keyframe_points.foreach_set(attribute, values)
            self.touched.add(fc)
        self.buffers.clear()

    def update_fcurves(self):
        """At the end of a stroke: flush, moved keys with fixed handles (Free / Aligned) to Auto Clamped -- a fixed
        handle keeps its old slope on the moved key (a flat one on a slope makes the curve step at the key) --, then
        fc.update() (sort, recalculate auto handles) once per F-Curve."""
        self.flush()
        for fc, frames in self.moved.items():
            free_fixed_handles(fc, frames)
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
        for fc, is_locked in zip(self.fcurves(), self.locked()):
            if fc and not is_locked:
                remove_keys_at(fc, f)
        self._idx = None
        self.forget_frames()
        for cache in (self.start_world, self.start_location, self.location, self.jacobian):
            cache.pop(f, None)


BUFFERED = ("co", "handle_left", "handle_right")


def free_fixed_handles(fc, frames):
    """Keys at these frames (rounded) with a fixed handle get Auto Clamped ones."""
    for k in fc.keyframe_points:
        fixed = {k.handle_left_type, k.handle_right_type} & {'FREE', 'ALIGNED'}
        if round(k.co.x, 3) in frames and fixed:
            k.handle_left_type = k.handle_right_type = 'AUTO_CLAMPED'


# ---- the keys at stroke start, to put back on cancel

# types first: fc.update() then recomputes the auto handles from the restored positions exactly as before
KEY_ATTRS = ("handle_left_type", "handle_right_type", "interpolation", "easing", "back", "amplitude", "period",
             "co", "handle_left", "handle_right", "select_control_point", "select_left_handle", "select_right_handle")


def copied(value):
    """A value that does not change with the key (vectors become tuples)."""
    plain = tuple(value) if hasattr(value, "__len__") and not isinstance(value, str) else value
    return plain


def curve_snapshot(fc):
    def values(key):
        return tuple(copied(getattr(key, name)) for name in KEY_ATTRS)

    keys = None if fc is None else [values(key) for key in fc.keyframe_points]
    return keys


def key_snapshot(key_path):
    """(channel values now, per channel None (no F-Curve) or [key attribute tuples])."""
    snapshot = Vector(key_path.target.location), [curve_snapshot(fc) for fc in key_path.fcurves()]
    return snapshot


def restore_curve(fc, saved):
    fc.keyframe_points.clear()
    fc.keyframe_points.add(len(saved))
    for key, values in zip(fc.keyframe_points, saved):
        for name, value in zip(KEY_ATTRS, values):
            setattr(key, name, value)
    fc.update()


def key_restore(key_path, snapshot):
    """Put the track's location keys back as key_snapshot() saw them; F-Curves made during the stroke are removed."""
    location, keys = snapshot
    key_path.buffers.clear()  # unwritten edits of the stroke are dropped
    key_path.touched.clear()
    key_path.moved.clear()
    key_path._fcs = key_path._idx = None
    bag = channelbag(key_path.owner)
    for fc, saved in zip(key_path.fcurves(), keys):
        if saved is not None:
            restore_curve(fc, saved)
        elif fc:
            bag.fcurves.remove(fc)
    key_path.target.location = location
    key_path._fcs = key_path._idx = None
    key_path.forget_frames()


# ---- what is shown and protected

def mask_locked(key_path, invert):
    """Key frames the mask protects: unselected keys (selected ones with Invert)."""
    selected = key_path.selected_frames()
    protected = {f for f in key_path.sampled_frames() if (round(f, 3) in selected) == invert}
    return protected


def shown_range(context):
    """(first, last) frame the brush shows and edits: Around Frame = the current frame - Before .. + After (like the
    built-in motion path's Around Frame); All = None (no limit)."""
    if file_settings().path_range != 'AROUND':
        return None
    now = context.scene.frame_current
    span = now - file_settings().range_before, now + file_settings().range_after
    return span


def is_shown(shown, f):
    return shown is None or shown[0] <= f <= shown[1]


# ---- mirror: a time symmetry over the range [a, b] (+ an optional reflection), applied like sculpt's symmetry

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
    if isinstance(target, bpy.types.PoseBone):
        return obj.matrix_world.copy()
    return obj.matrix_world @ obj.matrix_basis.inverted_safe()


def mirror_origin(target):
    """World position of the target's location 0: the origin of the space its location channels live in (an object:
    its parent space's origin, the world origin without a parent; a bone: its rest head)."""
    obj = target.id_data
    if isinstance(target, bpy.types.PoseBone):
        return obj.matrix_world @ target.bone.head_local
    return mirror_space(target).translation.copy()


def mirror_sign(on):
    return -1.0 if on else 1.0


def reflection(target, axes):
    """World 3×3 mirroring an offset across the mirror space's planes picked by axes (X / Y / Z); none = identity."""
    space = mirror_space(target).to_3x3()
    signs = list(map(mirror_sign, axes))
    return space @ Matrix.Diagonal(signs) @ space.inverted_safe()


def run_ends(frames, protected, ring=False):
    """First and last frame of every run (two keys or more) of consecutive unprotected frames. ring: frames is a
    loop (its first and last frame are one pose): a run through the seam is one run, and a loop that is all one run
    has no ends."""
    runs = [run for blocked, run in runs_where(frames, lambda f: f in protected) if not blocked]
    if ring and runs and runs[0][0] == frames[0] and runs[-1][-1] == frames[-1]:
        if len(runs) == 1:
            return set()
        runs = [runs[-1] + runs[0], *runs[1:-1]]
    ends = {f for run in runs if len(run) > 1 for f in (run[0], run[-1])}
    return ends


# ---- building the paths of a stroke

def cycle_of(settings):
    """(Start, End) while Cycle is on and longer than a frame, else None."""
    a, b = cycle_range()
    return (a, b) if settings.cycle_on and b - a >= 1 else None


def apply_mask(key_path, invert, keep_ends):
    key_path.protected = mask_locked(key_path, invert)
    if keep_ends:
        ring = key_path.ring()
        frames = ring or key_path.sampled_frames()
        key_path.anchors = run_ends(frames, key_path.protected, ring=bool(ring))


def protect_outside(key_path, shown, cycle):
    """Keys outside Path Range are not shown, so not edited; keys outside the Cycle are not edited either (they stay
    neighbours, as masked keys do)."""
    key_path.shown = shown
    key_path.protected |= {f for f in key_path.sampled_frames() if not is_shown(shown, f)}
    if cycle:
        first, last = cycle[0] - 1e-4, cycle[1] + 1e-4
        key_path.protected |= {f for f in key_path.sampled_frames() if not first <= f <= last}
    key_path.anchors = {f for f in key_path.anchors if is_shown(shown, f)}
    key_path.protected |= key_path.anchors


def build_key_paths(context, masked=True):
    """Tracks of the selected objects / bones, sampled; keys outside Path Range locked, and (masked) the mask's."""
    with_location = map(KeyPath, selected_targets(context))
    key_paths = [t for t in with_location if t.fcurve_frames()]
    if key_paths:
        # only stale / missing frames (none when nothing changed)
        world_cache.fill(context, [t.target for t in key_paths])
    settings = file_settings()
    cycle = cycle_of(settings)
    for key_path in key_paths:
        measure_keys(context, key_path, key_path.fcurve_frames())
        key_path.cycle = cycle
    if masked and settings.use_mask:
        for key_path in key_paths:
            apply_mask(key_path, settings.mask_invert, user_settings().keep_mask_ends)
    shown = shown_range(context)
    for key_path in key_paths:
        protect_outside(key_path, shown, cycle)
    if settings.mirror_mode == 'HALF_OFFSET':  # each track mirrors with itself
        mirror = Mirror.from_settings()
        for key_path in key_paths:
            key_path.mirror = mirror
            key_path.reflect = reflection(key_path.target, settings.mirror_axes)
    return key_paths
