"""The brush cursor, the drawn line and the preview of what a release gives."""
import math
from itertools import pairwise

import bpy
import gpu
from gpu_extras.batch import batch_for_shader
from mathutils import Vector

from .brushes import BRUSH_CLASSES, SIDED
from .settings import settings
from .table import BRUSH_INDEX

SIGNS = {'BOTH': (1, -1), 'BELOW': (-1,), 'ABOVE': (1,)}  # the side(s) of the line whose keys move
GESTURE_COLOR = (0.3, 0.55, 1.0, 0.9)  # as Motion Brush's gestures
RESULT_COLOR = (1.0, 0.85, 0.3, 0.9)
STABILIZE_COLOR = (1.0, 100 / 255, 100 / 255, 0.5)


def ring(center, r, n=48):
    angles = (2 * math.pi * i / n for i in range(n + 1))
    directions = (Vector((math.cos(a), math.sin(a))) for a in angles)
    points = [center + direction * r for direction in directions]
    return points


def along(line, distance):
    """The point `distance` px along the line."""
    for a, b in pairwise(line):
        length = (b - a).length
        if distance <= length:
            return a.lerp(b, distance / max(length, 1e-6))
        distance -= length
    return line[-1]


def side_ticks(line, side, spacing=40.0, length=12.0):
    """Short vertical ticks along the drawn line on the side(s) whose keys move: where the keys come from."""
    if len(line) < 2:
        return []
    total = sum((b - a).length for a, b in pairwise(line))
    points = [along(line, i * spacing) for i in range(int(total // spacing) + 1)]
    ticks = [(p, p + Vector((0.0, sign * length))) for p in points for sign in SIGNS[side]]
    return [end for tick in ticks for end in tick]


def segments(shader, kind, points, color=None):
    """Draw 2D points as 'LINES' or 'LINE_STRIP'; color None: the one set last."""
    if color:
        shader.uniform_float("color", color)
    batch_for_shader(shader, kind, {"pos": [p.to_3d() for p in points]}).draw(shader)


def draw_rings(shader, op, brush, s):
    """Size and Strength circles; the Time brushes act by time only: a band (two vertical lines), not a ring."""
    strength = s.strengths[BRUSH_INDEX[brush]]
    color = (0.4, 0.7, 1.0) if op.invert else (1.0, 0.55, 0.2)
    rings = [(s.size, 0.9), (s.size * strength, 0.35)][:BRUSH_CLASSES[brush].rings]
    height = bpy.context.region.height
    for radius, alpha in rings:
        if BRUSH_CLASSES[brush].band:
            band = [Vector((op.mouse.x + side * radius, y)) for side in (-1, 1) for y in (0.0, height)]
            segments(shader, 'LINES', band, (*color, alpha))
        else:
            segments(shader, 'LINE_STRIP', ring(op.mouse, radius), (*color, alpha))


def draw_gesture(shader, stroke, brush, side):
    """The drawn line, the side whose keys move, and what the release gives."""
    segments(shader, 'LINE_STRIP', stroke.line, GESTURE_COLOR)
    if brush in SIDED:
        segments(shader, 'LINES', side_ticks(stroke.line, side))
    for points in stroke.preview:
        if len(points) > 1:
            segments(shader, 'LINE_STRIP', points, RESULT_COLOR)


def draw_marks(shader, marks):
    """Where every key that will move lands, all in one draw call."""
    circle = ring(Vector((0.0, 0.0)), 5.0, 12)
    offsets = [end for pair in pairwise(circle) for end in pair]
    segments(shader, 'LINES', [mark + offset for mark in marks for offset in offsets], RESULT_COLOR)


def draw_brush(op):
    if bpy.context.region != op.region or op.mouse is None:
        return
    s, brush = settings(), op.running_brush()
    stroke = op.stroke if op.stroking else None
    shader = gpu.shader.from_builtin('POLYLINE_UNIFORM_COLOR')
    shader.uniform_float("viewportSize", gpu.state.viewport_get()[2:])
    shader.uniform_float("lineWidth", 1.5)
    gpu.state.blend_set('ALPHA')
    draw_rings(shader, op, brush, s)
    if op.stroking and s.use_stabilize:  # Stabilize Stroke: cursor -> brush, as paint_draw_smooth_cursor
        segments(shader, 'LINES', [op.cursor, op.mouse], STABILIZE_COLOR)
    if stroke and stroke.line and len(stroke.line) > 1:
        draw_gesture(shader, stroke, brush, s.line_side)
    if stroke and stroke.marks:
        draw_marks(shader, stroke.marks)
    gpu.state.blend_set('NONE')
