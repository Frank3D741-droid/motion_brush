"""Viewport overlay."""
import math
from itertools import pairwise

import blf
import bpy
import gpu
from gpu_extras.batch import batch_for_shader
from mathutils import Vector
from mathutils.geometry import tessellate_polygon

from .brushes.line_project import side_normal
from .brushes.mask import box_corners, find_extremes
from .brushes.shared.screen import screen, screen_array
from .constants import GESTURES, MODE_ICONS, SNAP_KINDS, SPACE_BRUSHES
from .key_path import KeyPath, is_shown, shown_range
from .properties import (
    brush_uses,
    cycle_range,
    file_settings,
    session_settings,
    stroke_kind,
    user_settings,
)
from .targets import brush_is_active, selected_targets

# What the overlay shows besides the settings: the mouse (window coords) and the running stroke's points (region
# coords). Only show() and hide() change it.
_ui = {}

# gesture look, as wm_gesture.cc draws sculpt's line / lasso gestures
DASH_COLORS = ((0.4, 0.4, 0.4, 1.0), (1.0, 1.0, 1.0, 1.0))
LINE_DASH, LASSO_DASH = 8.0, 2.0  # dash_width (px) for straight line / lasso, udash_factor 0.5
LASSO_FILL = 16 / 255  # additive tint inside the lasso

SIDE_GRADIENT = 150.0  # px × UI scale, line color (0.2, 0.2, 0.2, 0.4) fading to transparent
SIDE_SMOOTH = 6  # segments each side whose normals are averaged for a curve point (hand jitter would fan the strip)
SIDE_CURVE_GRADIENT = 50.0  # px × UI scale for a curve: short, so the strip stays inside the bends

ORANGE = (1.0, 0.55, 0.2, 1.0)  # the brush
BLUE = (0.4, 0.7, 1.0, 1.0)  # the drawn stroke
EXTREME_COLOR = (1.0, 0.85, 0.3, 1.0)
LIVE_PATH_COLOR = (1.0, 0.8, 0.3, 0.8)
STABILIZE_COLOR = (1.0, 100 / 255, 100 / 255, 0.5)
CURRENT_OUTLINE = (0.0, 0.0, 0.0, 0.9)  # the current frame's point: a dark outline under a green dot
CURRENT_COLOR = (0.4, 1.0, 0.5, 1.0)


def show(**entries):
    _ui.update(entries)


def hide(*names):
    for name in names:
        _ui.pop(name, None)


# ---- primitives

def xyz(pts):
    """Region points (2D) as 3D positions (z 0) for gpu batches."""
    return [(p[0], p[1], 0.0) for p in pts]


def draw_lines(region, pts, color, width=1.5, kind='LINE_STRIP'):
    """Polyline (or 'LINES' pairs) through region points, uniform color, width in px."""
    shader = gpu.shader.from_builtin('POLYLINE_UNIFORM_COLOR')
    shader.uniform_float("viewportSize", (region.width, region.height))
    shader.uniform_float("lineWidth", width)
    shader.uniform_float("color", color)
    batch_for_shader(shader, kind, {"pos": xyz(pts)}).draw(shader)


def draw_points(pts, color, size):
    """Square dots of size px at region points (nothing for an empty list)."""
    if not pts:
        return
    sized = bpy.app.version >= (4, 5, 0)  # older: no point shader, the size is GPU state
    shader = gpu.shader.from_builtin('POINT_UNIFORM_COLOR' if sized else 'UNIFORM_COLOR')
    shader.uniform_float("color", color)
    if sized:
        shader.uniform_float("size", size)
    else:
        gpu.state.point_size_set(size)
    batch_for_shader(shader, 'POINTS', {"pos": xyz(pts)}).draw(shader)


def draw_current_point(pts):
    draw_points(pts, CURRENT_OUTLINE, 13.0)
    draw_points(pts, CURRENT_COLOR, 9.0)


def ring_points(center, radius, n=64):
    """Closed circle of n segments around a region point. (gpu_extras' draw_circle_2d only draws: these points also
    make the extreme markers.)"""
    angles = (2 * math.pi * i / n for i in range(n + 1))
    points = [(center[0] + radius * math.cos(a), center[1] + radius * math.sin(a)) for a in angles]
    return points


# ---- gestures (Trim, Line / Curve Project, the boxes and the lasso)

def dashes(pts, period):
    """(positions, colors) for 'LINES': the polyline cut into alternating half-period dashes (gpu has no dashed
    line shader for add-ons)."""
    pos, col, walked = [], [], 0.0
    for a, b in pairwise(pts):
        length, t = (b - a).length, 0.0
        while t < length:
            phase = (walked + t) % period
            step = min(period / 2 - phase % (period / 2) or period / 2, length - t)
            c = DASH_COLORS[phase >= period / 2]
            pos += [(*a.lerp(b, t / length), 0.0), (*a.lerp(b, (t + step) / length), 0.0)]
            col += [c, c]
            t += step
        walked += length
    return pos, col


def tight_reach(edge, normals, reach):
    """Reach per point of a strip along edge. Where the curve bends toward the active side the far edge would
    cross itself (and draw twice over), so the reach is cut to 70 % of the bend's radius there."""
    def squeeze(i, j):  # how much the far edge shrinks between points i and j (over 1: it runs backwards)
        step = edge[j] - edge[i]
        far = (edge[j] + normals[j] * reach) - (edge[i] + normals[i] * reach)
        shrunk = 1.0 - far.dot(step) / step.length_squared if step.length_squared else 0.0
        return shrunk

    def shrink(i):
        ahead = squeeze(i, i + 1) if i < len(edge) - 1 else 0.0
        behind = squeeze(i - 1, i) if i else 0.0
        return max(ahead, behind, 0.0)

    def capped(k):
        return min(reach, 0.7 * reach / k) if k > 0.7 else reach

    shrinks = map(shrink, range(len(edge)))
    reaches = list(map(capped, shrinks))
    return reaches


def point_normals(normals):
    """One normal per point of the strip: of the segments around it, averaged (one segment: its own, twice)."""
    n = len(normals)
    if n == 1:
        return normals * 2

    def around(i):
        near = normals[max(0, i - SIDE_SMOOTH):i + SIDE_SMOOTH]
        return sum(near, Vector((0.0, 0.0))).normalized()

    return [around(i) for i in range(n + 1)]


def side_quads(segments, far):
    """[(6 corners, 6 colors)]: two triangles per segment, fading from the line to the far edge."""
    on, out = (0.2, 0.2, 0.2, 0.4), (0.0, 0.0, 0.0, 0.0)
    for (a, b), far_a, far_b in zip(segments, far, far[1:]):
        yield [a, b, far_b, a, far_b, far_a], [on, on, out, on, out, out]


def draw_active_side(pts, flip):
    """Shade the active side of a line (2 points) or a curve: a strip along it, each point pushed out along the
    normals of the segments around it (averaged, so a jittery hand does not fan the strip out)."""
    segments = [(a, b) for a, b in pairwise(pts) if (b - a).length_squared >= 1.0]
    if not segments:
        return
    normals = [side_normal(a, b, flip) for a, b in segments]
    around = point_normals(normals)
    width = SIDE_GRADIENT if len(normals) == 1 else SIDE_CURVE_GRADIENT
    reach = width * bpy.context.preferences.system.ui_scale
    edge = [segments[0][0]] + [b for _, b in segments]
    reaches = tight_reach(edge, around, reach)
    far = [p + v * r for p, v, r in zip(edge, around, reaches)]
    quads = list(side_quads(segments, far))
    positions = [(*p, 0.0) for corners, _ in quads for p in corners]
    colors = [c for _, shades in quads for c in shades]
    shader = gpu.shader.from_builtin('SMOOTH_COLOR')
    batch_for_shader(shader, 'TRIS', {"pos": positions, "color": colors}).draw(shader)


def fill_lasso(pts):
    flat = [(*p, 0.0) for p in pts]
    triangles = tessellate_polygon([flat])
    shader = gpu.shader.from_builtin('UNIFORM_COLOR')
    shader.uniform_float("color", (1.0, 1.0, 1.0, LASSO_FILL))
    gpu.state.blend_set('ADDITIVE')
    batch_for_shader(shader, 'TRIS', {"pos": flat}, indices=triangles).draw(shader)
    gpu.state.blend_set('ALPHA')


def draw_gesture(region, pts, lasso, side=None):
    """side: None, or the flip flag of a one-sided Line / Curve Project to shade its active side."""
    if len(pts) < 2:
        return
    if side is not None:
        draw_active_side(pts, side)
    if lasso and len(pts) > 2:
        fill_lasso(pts)
    pos, col = dashes(pts + pts[:1] if lasso else pts, LASSO_DASH if lasso else LINE_DASH)
    shader = gpu.shader.from_builtin('POLYLINE_FLAT_COLOR')
    shader.uniform_float("viewportSize", (region.width, region.height))
    shader.uniform_float("lineWidth", 1.0)
    batch_for_shader(shader, 'LINES', {"pos": pos, "color": col}).draw(shader)


# ---- the mask

def editable_segments(keys):
    """The path between two consecutive editable keys of one track: along its points, else straight."""
    for (_, editable, start, path), (_, next_editable, end, _) in pairwise(keys):
        if editable and next_editable:
            yield path or [start, end]


def mask_display(key_paths_keys):
    """(editable points, masked points, editable segments) from per track [(frame, editable, screen pos,
    path points to the next key or None)] in frame order."""
    segments = [segment for keys in key_paths_keys for segment in editable_segments(keys)]
    every_key = [key for keys in key_paths_keys for key in keys]
    editable = [key[2] for key in every_key if key[1]]
    masked = [key[2] for key in every_key if not key[1]]
    return editable, masked, segments


def motion_path(key_path, shown):
    """{whole frame: world point} without evaluating the scene: the path cache with the current F-Curves, else the
    built-in motion path's points (already world space)."""
    points = key_path.cached_path()
    built_in = key_path.target.motion_path
    if not points and built_in:
        points = {built_in.frame_start + i: Vector(p.co) for i, p in enumerate(built_in.points)}
    kept = {f: p for f, p in (points or {}).items() if is_shown(shown, f)}
    return kept


def motion_path_key_paths(context):
    """[(track, {whole frame: world point})] of the selected objects/bones for the previews; the track gives key
    frames and the mask."""
    shown = shown_range(context)
    with_paths = ((t, motion_path(t, shown)) for t in map(KeyPath, selected_targets(context)))
    return [(t, path) for t, path in with_paths if path]


def mask_keys(region, key_path, path, invert):
    """One track's [(frame, editable, screen pos, screen points to the next key or None)] for mask_display."""
    xy, ok = screen_array(region, list(path.values()))
    on_screen = {g: s for g, s, visible in zip(path, xy, ok) if visible}
    frames = [f for f in key_path.fcurve_frames() if round(f) in on_screen]
    selected = key_path.selected_frames()  # one pass (is_selected per key would be O(keys²) on every redraw)

    def between(a, b):
        points = [on_screen[g] for g in range(round(a), round(b) + 1) if g in on_screen]
        return points

    def entry(f, following):
        editable = (round(f, 3) in selected) != invert
        points = between(f, following) if following is not None else None
        return f, editable, on_screen[round(f)], points

    entries = [entry(f, following) for f, following in zip(frames, frames[1:] + [None])]
    return entries


def mask_preview(context, region):
    """Mask display outside a stroke for the selected objects/bones, from their motion paths."""
    invert = file_settings().mask_invert
    tracks = [mask_keys(region, t, path, invert) for t, path in motion_path_key_paths(context)]
    return mask_display(tracks)


def draw_mask(region, editable, masked, segments):
    """Selection-like contrast on a dark viewport: editable path segments and keys in the Editable color (keys
    with a dark outline), masked keys small in the Masked color (sculpt-style 'darkened')."""
    editable_color = (*user_settings().mask_editable, 1.0)
    masked_color = (*user_settings().mask_masked, 1.0)
    for segment in segments:
        if len(segment) > 1:
            draw_lines(region, segment, editable_color, 3.0)
    draw_points(masked, masked_color, 5.0)
    draw_points(editable, (0.0, 0.0, 0.0, 0.8), 11.0)
    draw_points(editable, editable_color, 7.0)


# ---- the extremes (Mask Extreme)

def extremes_on_screen(region, key_path, path):
    """[(screen point, kinds)] of one track's extremes of the snapped kinds."""
    user = user_settings()
    cycle = cycle_range() if file_settings().cycle_on else None  # a Cycle loop: its keys, no path ends
    in_loop = (f for f in key_path.fcurve_frames() if not cycle or cycle[0] <= f <= cycle[1])
    points = [(f, path[round(f)]) for f in in_loop if round(f) in path]
    extremes = find_extremes(points, user.extreme_prominence, user.extreme_angle, user.extreme_window,
                             ends=not cycle)
    positions, allowed = dict(points), SNAP_KINDS[user.extreme_snap]
    for f, kinds in extremes.items():
        if not kinds & allowed:
            continue
        s = screen(region, positions[f])
        if s:
            yield s, kinds & allowed


def extreme_preview(context, region):
    """Extreme markers outside a stroke for the selected objects/bones, from their motion path points at the
    key frames (no sampling), so where Mask Extreme will snap is visible."""
    markers = []
    for key_path, path in motion_path_key_paths(context):
        markers += extremes_on_screen(region, key_path, path)
    return markers


def draw_extremes(region, markers):
    """Speed extremes = circle, direction extremes = diamond, path ends = small square (both kinds: both)."""
    shapes = {
        'SPEED': ring_points((0, 0), 7, 16),
        'DIRECTION': [(0, 9), (9, 0), (0, -9), (-9, 0), (0, 9)],
        'END': [(-4, -4), (4, -4), (4, 4), (-4, 4), (-4, -4)],
    }
    for s, kinds in markers:
        for kind in kinds:
            outline = [(s.x + x, s.y + y) for x, y in shapes[kind]]
            draw_lines(region, outline, EXTREME_COLOR)


def draw_extreme_label(label, at):
    """The frame range next to the cursor (the range itself is drawn by the mask display)."""
    color = (*user_settings().mask_editable, 1.0)
    blf.position(0, at.x + 16, at.y + 12, 0)
    blf.size(0, 14)
    blf.color(0, *color)
    blf.draw(0, label)


# ---- outside a stroke: the paths

def draw_idle_path(region, key_path, now, shown):
    frames, pts = key_path.path_array()
    xy, ok = screen_array(region, pts)
    on_screen = {int(f): s for f, s, visible in zip(frames.tolist(), xy, ok) if visible and is_shown(shown, f)}
    if not on_screen:
        return
    user, settings = user_settings(), file_settings()
    frames = sorted(on_screen)
    before, after = [f for f in frames if f <= now], [f for f in frames if f >= now]
    for part, color in ((before, user.path_before), (after, user.path_after)):
        if len(part) > 1:
            draw_lines(region, [on_screen[f] for f in part], (*color, 1.0), 2.0)
    draw_points([on_screen[f] for f in frames], (*user.path_after, 1.0), 4.0)
    if settings.cycle_on:  # the seam under the key dots, larger: a ring of the seam color around them
        seam = [on_screen[f] for f in cycle_range() if f in on_screen]
        draw_points(seam, (*user.cycle_seam, 1.0), 11.0)
    key_frames = {round(f) for f in key_path.fcurve_frames()}
    draw_points([on_screen[k] for k in key_frames if k in on_screen], ORANGE, 6.0)
    if now in on_screen:
        draw_current_point([on_screen[now]])


def draw_idle_paths(context, region):
    """Outside a stroke: each selected object's / bone's path from the path cache, so the built-in motion paths can
    be off. Before / after the current frame in the Path Before / After colors, a dot per frame, the keys, and the
    current frame's point (the stroke draws its own live path instead)."""
    now, shown = context.scene.frame_current, shown_range(context)
    gpu.state.blend_set('ALPHA')
    for key_path in map(KeyPath, selected_targets(context)):
        draw_idle_path(region, key_path, now, shown)
    gpu.state.blend_set('NONE')


# ---- the brush and the running stroke

def draw_mask_extreme(context, region, cursor):
    """The extremes of this stroke's track and the range, else a preview of where it snaps."""
    if not _ui.get("extreme"):
        draw_extremes(region, extreme_preview(context, region))
        return
    markers, label = _ui["extreme"]
    draw_extremes(region, markers)
    draw_extreme_label(label, cursor)


def draw_brush_gesture(region, brush):
    one_sided_brushes = {'LINE_PROJECT', 'CURVE_PROJECT'}
    side = user_settings().curve_side if brush == 'CURVE_PROJECT' else user_settings().line_side
    gesture = list(_ui.get("gesture", ()))
    if brush in {'MASK_BOX', 'SELECT_BOX'} and len(gesture) == 2:
        gesture = box_corners(*gesture)  # drawn like the lasso: dashed outline + faint fill
    lasso = brush in {'TRIM', 'MASK_BOX', 'MASK_LASSO', 'SELECT_BOX', 'SELECT_LASSO'}
    flip = side == 'LEFT' if brush in one_sided_brushes and side != 'BOTH' else None
    draw_gesture(region, gesture, lasso, flip)


def draw_twist_reach(region, cursor, radius):
    """During a Twist stroke: falloff reach around the pivot + the arm."""
    pivot = _ui["pivot"]
    draw_lines(region, ring_points(pivot, radius), (*ORANGE[:3], 0.9))
    draw_lines(region, [pivot, cursor], (*ORANGE[:3], 0.9), kind='LINES')
    draw_points([pivot], ORANGE, 10.0)


def draw_ring(region, brush, cursor, radius):
    draw_lines(region, ring_points(cursor, radius), (*ORANGE[:3], 0.9))
    strength = _ui.get("strength", user_settings().strength)
    if brush in {'SMOOTH', 'RELAX'} or brush_uses('STRENGTH'):  # inner ring = strength
        draw_lines(region, ring_points(cursor, radius * strength), (*ORANGE[:3], 0.35))


def draw_brush(context, region, cursor):
    """The brush's own shape at the cursor."""
    brush = _ui.get("kind") or stroke_kind()  # during a stroke: what it runs (invert: Smooth / Relax)
    radius = user_settings().size
    if brush in SPACE_BRUSHES:
        return  # no ring: space_switch.gesture draws the drag
    if brush == 'MASK_EXTREME':
        draw_mask_extreme(context, region, cursor)
    elif brush in GESTURES:
        draw_brush_gesture(region, brush)
    elif brush == 'TWIST' and _ui.get("pivot"):
        draw_twist_reach(region, cursor, radius)
    else:
        draw_ring(region, brush, cursor, radius)


def draw_new_keys(region):
    stroke = _ui.get("stroke", ())  # Extend / Overshoot: the drawn stroke
    if len(stroke) > 1:
        draw_lines(region, stroke, (*BLUE[:3], 0.9))
    overshoot = _ui.get("overshoot", ())  # Overshoot: the new keys, out and back (drawn over)
    if len(overshoot) > 1:
        draw_lines(region, overshoot, ORANGE)
        draw_points(overshoot, ORANGE, 6.0)
    # Extend followers: ghost strokes (alpha = weight) and end dots (size = weight)
    for weight, end, pts in _ui.get("follow", ()):
        if len(pts) > 1:
            draw_lines(region, pts, (*BLUE[:3], 0.25 + 0.6 * weight))
        draw_points([end], BLUE, 4.0 + 8.0 * weight)


def draw_stabilize_line(region, cursor):
    """Stabilize Stroke: cursor -> brush, as paint_draw_smooth_cursor."""
    if not _ui.get("cursor"):
        return
    mouse = (_ui["cursor"][0] - region.x, _ui["cursor"][1] - region.y)
    draw_lines(region, [mouse, cursor], STABILIZE_COLOR, kind='LINES')


def shown_mask(context, region):
    """From the stroke while painting, else from the motion paths while a mask matters."""
    if "lines" in _ui:
        return _ui.get("mask")
    if file_settings().use_mask or session_settings().brush == 'MASK':
        return mask_preview(context, region)
    return None


def draw_live_path(context, region):
    """During a stroke the whole path + keys (the built-in motion path is recalculated on release), and the mask."""
    for pts in _ui.get("lines", ()):
        if len(pts) > 1:
            draw_lines(region, pts, LIVE_PATH_COLOR)
    draw_points(_ui.get("keys", []), ORANGE, 6.0)
    # the current frame's point on the live path (the pose itself catches up on release)
    draw_current_point(_ui.get("current", []))
    mask = shown_mask(context, region)
    if mask:
        draw_mask(region, *mask)


def cursor_in(region):
    """The mouse in region coordinates, or None when it is outside."""
    mouse = Vector((_ui["mouse"][0] - region.x, _ui["mouse"][1] - region.y))
    inside = 0 <= mouse.x < region.width and 0 <= mouse.y < region.height
    return mouse if inside else None


def draw_overlay():
    context = bpy.context
    region = context.region
    if not region or not context.space_data.overlay.show_overlays:  # this viewport's Overlays switch
        return
    show_path = user_settings().show_path
    if show_path and context.mode in MODE_ICONS and "lines" not in _ui:  # any tool; not in a stroke
        draw_idle_paths(context, region)
    if not brush_is_active(context) or "mouse" not in _ui:
        return
    cursor = cursor_in(region)
    if cursor is None:
        return
    gpu.state.blend_set('ALPHA')
    draw_brush(context, region, cursor)
    draw_new_keys(region)
    draw_stabilize_line(region, cursor)
    if show_path:
        draw_live_path(context, region)
    gpu.state.blend_set('NONE')
