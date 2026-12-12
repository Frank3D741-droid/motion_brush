"""The brush cursor, the drawn line and the preview of what a release gives."""
import math

import bpy
import gpu
from gpu_extras.batch import batch_for_shader
from mathutils import Vector

from .brushes import BRUSH_CLASSES, SIDED
from .settings import settings
from .table import BRUSH_INDEX


def ring(center, r, n=48):
    return [center + Vector((math.cos(2 * math.pi * i / n), math.sin(2 * math.pi * i / n))) * r for i in range(n + 1)]


def side_ticks(line, side, spacing=40.0, length=12.0):
    """Short vertical ticks along the drawn line on the side(s) whose keys move: where the keys come from."""
    if len(line) < 2:
        return []
    total = sum((b - a).length for a, b in zip(line, line[1:]))
    signs = {'BOTH': (1, -1), 'BELOW': (-1,), 'ABOVE': (1,)}[side]

    def point_at(d):  # the point d px along the line
        for a, b in zip(line, line[1:]):
            if d <= (b - a).length:
                return a.lerp(b, d / max((b - a).length, 1e-6))
            d -= (b - a).length
        return line[-1]

    points = [point_at(i * spacing) for i in range(int(total // spacing) + 1)]
    return [q for p in points for sign in signs for q in (p, p + Vector((0.0, sign * length)))]


def draw_brush(op):
    if bpy.context.region != op.region or op.mouse is None:
        return
    s = settings()
    strength = s.strengths[BRUSH_INDEX[op.running_brush()]]
    shader = gpu.shader.from_builtin('POLYLINE_UNIFORM_COLOR')
    shader.uniform_float("viewportSize", gpu.state.viewport_get()[2:])
    shader.uniform_float("lineWidth", 1.5)
    gpu.state.blend_set('ALPHA')
    color = (0.4, 0.7, 1.0) if op.invert else (1.0, 0.55, 0.2)
    brush, stroke = op.running_brush(), op.stroke if op.stroking else None
    rings = [(s.size, 0.9), (s.size * strength, 0.35)][:BRUSH_CLASSES[brush].rings]
    height = bpy.context.region.height
    for radius, alpha in rings:  # the Time brushes act by time only: a band (two vertical lines), not a ring
        shader.uniform_float("color", (*color, alpha))
        if BRUSH_CLASSES[brush].band:
            band = [Vector((op.mouse.x + side * radius, y)).to_3d() for side in (-1, 1) for y in (0.0, height)]
            batch_for_shader(shader, 'LINES', {"pos": band}).draw(shader)
        else:
            batch_for_shader(shader, 'LINE_STRIP', {"pos": [p.to_3d() for p in ring(op.mouse, radius)]}).draw(shader)
    if op.stroking and s.use_stabilize:  # Stabilize Stroke: cursor -> brush, as paint_draw_smooth_cursor
        shader.uniform_float("color", (1.0, 100 / 255, 100 / 255, 0.5))
        batch_for_shader(shader, 'LINES', {"pos": [op.cursor.to_3d(), op.mouse.to_3d()]}).draw(shader)
    if stroke and stroke.line and len(stroke.line) > 1:  # the gesture's line (blue, as Motion Brush's gestures)
        shader.uniform_float("color", (0.3, 0.55, 1.0, 0.9))
        batch_for_shader(shader, 'LINE_STRIP', {"pos": [p.to_3d() for p in stroke.line]}).draw(shader)
        if brush in SIDED:  # the side whose keys move
            ticks = side_ticks(stroke.line, s.line_side)
            batch_for_shader(shader, 'LINES', {"pos": [p.to_3d() for p in ticks]}).draw(shader)
        for pts in stroke.preview:  # what the release gives
            if len(pts) > 1:
                shader.uniform_float("color", (1.0, 0.85, 0.3, 0.9))
                batch_for_shader(shader, 'LINE_STRIP', {"pos": [p.to_3d() for p in pts]}).draw(shader)
    if stroke and stroke.marks:  # a key that will move: where it will be, all in one draw call
        shader.uniform_float("color", (1.0, 0.85, 0.3, 0.9))
        circle = [p.to_3d() for p in ring(Vector((0.0, 0.0)), 5.0, 12)]
        pairs = [end for a, b in zip(circle, circle[1:]) for end in (a, b)]
        batch_for_shader(shader, 'LINES', {"pos": [p + q.to_3d() for q in stroke.marks for p in pairs]}).draw(shader)
    gpu.state.blend_set('NONE')
