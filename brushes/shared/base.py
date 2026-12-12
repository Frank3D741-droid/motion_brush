"""What a brush is: the stroke operator makes one object per stroke and calls press / move / release on it."""
from ...properties import user_settings
from .screen import in_brush, keys_with_neighbours, move_world


def dab_smooth(region, key_path, center, r, strength):
    """Pull each key toward the midpoint of its neighbour keys (the Smooth brush, and Auto-Smooth)."""
    nb = keys_with_neighbours(key_path)
    moves = [(f, (key_path.world(nb[f][0]) + key_path.world(nb[f][1])) * 0.5 - key_path.world(f), w)
             for f, w in in_brush(region, key_path, center, r) if f in nb]
    for f, d, w in moves:
        move_world(key_path, f, d * (0.5 * strength * w))


class Brush:
    """stroke: the running operator (region, key_paths, start, pos, invert, radius_strength(), refresh(), ...)."""

    def __init__(self, stroke):
        self.stroke = stroke

    def press(self, context, event):
        """Start the stroke; a warning text cancels it."""

    def move(self, context, event):
        """The brush moved to stroke.pos."""

    def release(self, context):
        """Apply what waits for the release (not called on cancel)."""

    def cycle_option(self, context):
        """The Brush Option key during the stroke; True if this brush used it."""
        return False

    def smooth_key_path(self, key_path, center, r, strength):
        """One Auto-Smooth step on one key path."""
        dab_smooth(self.stroke.region, key_path, center, r, strength)

    def selected_after_release(self, key_path, f, selected):
        """Mask display during the stroke: is key f selected once the stroke is released?"""
        return selected

    def overlay(self, context):
        """This brush's own entries for the viewport overlay (draw._ui)."""
        return {}


class DabBrush(Brush):
    """Applies dab() on press and again every max(3 px, size × 0.2) of brush travel."""

    def press(self, context, event):
        self.last = self.stroke.start
        self.apply_dab(context, event)

    def move(self, context, event):
        r, _ = self.stroke.radius_strength(context, event)
        if (self.stroke.pos - self.last).length >= max(3.0, r * 0.2):
            self.apply_dab(context, event)
            self.last = self.stroke.pos

    def apply_dab(self, context, event):
        r, s = self.stroke.radius_strength(context, event)
        for key_path in self.stroke.key_paths:
            self.dab(context, key_path, self.stroke.pos, r, s)
        self.stroke.auto_smooth(context, event)
        self.after_dab(context)

    def dab(self, context, key_path, center, r, strength):
        """Edit one key path once."""

    def after_dab(self, context):
        self.stroke.refresh(context)


class HeldBrush(Brush):
    """The keys are picked at the press and follow the mouse (Grab, Slide Grab)."""

    def press(self, context, event):
        self.prev, self.travel = self.stroke.start, 0.0  # increments / mouse travel since the last spacing mark
        self.held = self.pick(user_settings().size)  # within the full Size: the most any pen pressure reaches

    def pick(self, reach):
        return []

    def move(self, context, event):
        r, s = self.stroke.radius_strength(context, event)

        def move_to(q):
            self.move_held(q, r, s)
            self.prev = q

        self.drag_steps(context, event, move_to)
        self.stroke.refresh(context)

    def move_held(self, q, r, strength):
        """Move the held keys from the mouse at self.prev to q."""

    def drag_steps(self, context, event, move_to):
        """Walk the mouse path prev -> pos; at every spacing mark (max(3 px, r × 0.2) of mouse travel, like sculpt's
        paint_space_stroke) move there and Auto-Smooth, then move to pos. The result depends on the distance
        travelled, not on the mouse event rate."""
        r, _ = self.stroke.radius_strength(context, event)
        spacing = max(3.0, r * 0.2)
        a, seg = self.prev.copy(), self.stroke.pos - self.prev
        length, d = seg.length, spacing - self.travel
        while length > 0.0 and d <= length:
            q = a + seg * (d / length)
            move_to(q)
            self.stroke.auto_smooth(context, event, q)
            d += spacing
        move_to(self.stroke.pos.copy())
        self.travel = length - (d - spacing)


class GestureBrush(Brush):
    """Draw a shape while dragging, apply it to each key path on release."""

    def press(self, context, event):
        self.gesture = [self.stroke.start]

    def move(self, context, event):
        self.gesture = [self.stroke.start, self.stroke.pos]

    def release(self, context):
        for key_path in self.stroke.key_paths:
            self.apply(key_path)

    def apply(self, key_path):
        """Apply the finished gesture to one key path."""

    def overlay(self, context):
        return dict(gesture=list(self.gesture))
