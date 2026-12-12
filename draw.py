"""Viewport overlay."""
from itertools import pairwise
import math
import time

from gpu_extras.batch import batch_for_shader
from mathutils import Vector
from mathutils.geometry import tessellate_polygon
import blf
import bpy
import gpu

from .brushes.line_project import side_normal
from .brushes.mask import box_corners, find_extremes
from .brushes.shared.screen import screen, screen_array
from .constants import GESTURES, MODE_ICONS, SNAP_KINDS, SPACE_BRUSHES
from .debug_log import _recording
from .key_path import KeyPath, is_shown, shown_range
from .properties import brush_uses, file_settings, cycle_range, session_settings, stroke_kind, user_settings
from .targets import brush_is_active, selected_targets


_ui = {}  # mouse (window coords) + stroke key points (region coords), for the overlay


# gesture look, as wm_gesture.cc draws sculpt's line / lasso gestures
DASH_COLORS = ((0.4, 0.4, 0.4, 1.0), (1.0, 1.0, 1.0, 1.0))


LINE_DASH, LASSO_DASH = 8.0, 2.0  # dash_width (px) for straight line / lasso, udash_factor 0.5


LASSO_FILL = 16 / 255  # additive tint inside the lasso


def dashes(pts, period):
    """(positions, colors) for 'LINES': the polyline cut into alternating half-period dashes."""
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
    if pts:
        sized = bpy.app.version >= (4, 5, 0)  # older: no point shader, the size is GPU state
        shader = gpu.shader.from_builtin('POINT_UNIFORM_COLOR' if sized else 'UNIFORM_COLOR')
        shader.uniform_float("color", color)
        if sized:
            shader.uniform_float("size", size)
        else:
            gpu.state.point_size_set(size)
        batch_for_shader(shader, 'POINTS', {"pos": xyz(pts)}).draw(shader)


def ring_points(center, radius, n=64):
    """Closed circle of n segments around a region point."""
    return [(center[0] + radius * math.cos(a), center[1] + radius * math.sin(a))
            for a in (2 * math.pi * i / n for i in range(n + 1))]


SIDE_GRADIENT = 150.0  # px × UI scale, line color (0.2, 0.2, 0.2, 0.4) fading to transparent


SIDE_SMOOTH = 6  # segments each side whose normals are averaged for a curve point (hand jitter would fan the strip)
SIDE_CURVE_GRADIENT = 50.0  # px × UI scale for a curve: short, so the strip stays inside the bends


def tight_reach(edge, normals, reach):
    """Reach per point of a strip along edge. Where the curve bends toward the active side the far edge would
    cross itself (and draw twice over), so the reach is cut to 70 % of the bend's radius there."""
    def squeeze(i, j):  # how much the far edge shrinks between points i and j (over 1: it runs backwards)
        step = edge[j] - edge[i]
        far = (edge[j] + normals[j] * reach) - (edge[i] + normals[i] * reach)
        return 1.0 - far.dot(step) / step.length_squared if step.length_squared else 0.0
    shrink = [max(squeeze(i, i + 1) if i < len(edge) - 1 else 0.0, squeeze(i - 1, i) if i else 0.0, 0.0)
              for i in range(len(edge))]
    return [min(reach, 0.7 * reach / k) if k > 0.7 else reach for k in shrink]


def draw_active_side(pts, flip):
    """Shade the active side of a line (2 points) or a curve: a strip along it, each point pushed out along the
    normals of the segments around it (averaged, so a jittery hand does not fan the strip out)."""
    segments = [(a, b) for a, b in pairwise(pts) if (b - a).length_squared >= 1.0]
    if not segments:
        return
    normals = [side_normal(a, b, flip) for a, b in segments]
    n = len(normals)
    around = [sum(normals[max(0, i - SIDE_SMOOTH):i + SIDE_SMOOTH], Vector((0.0, 0.0))).normalized()
              for i in range(n + 1)] if n > 1 else normals * 2
    reach = (SIDE_GRADIENT if n == 1 else SIDE_CURVE_GRADIENT) * bpy.context.preferences.system.ui_scale
    edge = [segments[0][0]] + [b for _, b in segments]
    reaches = tight_reach(edge, around, reach)
    far = [p + v * r for p, v, r in zip(edge, around, reaches)]
    on, out = (0.2, 0.2, 0.2, 0.4), (0.0, 0.0, 0.0, 0.0)
    quads = [([a, b, f1, a, f1, f0], [on, on, out, on, out, out])
             for (a, b), f0, f1 in zip(segments, far, far[1:])]
    shader = gpu.shader.from_builtin('SMOOTH_COLOR')
    batch_for_shader(shader, 'TRIS', {"pos": [(*p, 0.0) for q, _ in quads for p in q],
                                      "color": [c for _, colors in quads for c in colors]}).draw(shader)


def draw_gesture(region, pts, lasso, side=None):
    """side: None, or the flip flag of a one-sided Line / Curve Project to shade its active side."""
    if len(pts) < 2:
        return
    if side is not None:
        draw_active_side(pts, side)
    if lasso and len(pts) > 2:
        tris = tessellate_polygon([[(*p, 0.0) for p in pts]])
        fill = gpu.shader.from_builtin('UNIFORM_COLOR')
        fill.uniform_float("color", (1.0, 1.0, 1.0, LASSO_FILL))
        gpu.state.blend_set('ADDITIVE')
        batch_for_shader(fill, 'TRIS', {"pos": [(*p, 0.0) for p in pts]}, indices=tris).draw(fill)
        gpu.state.blend_set('ALPHA')
    pos, col = dashes(pts + pts[:1] if lasso else pts, LASSO_DASH if lasso else LINE_DASH)
    dash = gpu.shader.from_builtin('POLYLINE_FLAT_COLOR')
    dash.uniform_float("viewportSize", (region.width, region.height))
    dash.uniform_float("lineWidth", 1.0)
    batch_for_shader(dash, 'LINES', {"pos": pos, "color": col}).draw(dash)


def mask_display(key_paths_keys):
    """(editable points, masked points, editable segments) from per track [(frame, editable, screen pos,
    path points to the next key or None)] in frame order. A segment joins two consecutive editable keys,
    along the given path points, else straight."""
    segments = [seg or [s, s2] for keys in key_paths_keys
                for (_, ed, s, seg), (_, ed2, s2, _) in pairwise(keys) if ed and ed2]
    keys = [k for ks in key_paths_keys for k in ks]
    return [k[2] for k in keys if k[1]], [k[2] for k in keys if not k[1]], segments


def motion_path_key_paths(context):
    """[(track, {whole frame: world point})] of the selected objects/bones for the previews, without evaluating the
    scene: the path cache with the current F-Curves, else the built-in motion path's points (already world space).
    The track gives key frames and the mask."""
    rng = shown_range(context)

    def path(t):
        pts = t.cached_path() or ({t.target.motion_path.frame_start + i: Vector(p.co)
                                   for i, p in enumerate(t.target.motion_path.points)} if t.target.motion_path else {})
        return {f: p for f, p in pts.items() if is_shown(rng, f)}

    return [(t, p) for t in map(KeyPath, selected_targets(context)) if (p := path(t))]


def mask_preview(context, region):
    """Mask display outside a stroke for the selected objects/bones, from their motion paths."""
    invert = file_settings().mask_invert

    def track_keys(t, path):
        xy, ok = screen_array(region, list(path.values()))
        scr = {g: s for g, s, k in zip(path, xy, ok) if k}
        fr = [f for f in t.fcurve_frames() if round(f) in scr]
        sel = t.selected_frames()  # one pass (is_selected per key would be O(keys²) on every redraw)
        return [(f, (round(f, 3) in sel) != invert, scr[round(f)],
                 [scr[g] for g in range(round(f), round(b) + 1) if g in scr] if b is not None else None)
                for f, b in zip(fr, fr[1:] + [None])]

    return mask_display([track_keys(t, path) for t, path in motion_path_key_paths(context)])


def draw_mask(region, editable, masked, segments):
    """Selection-like contrast on a dark viewport: editable path segments and keys in the Editable color (keys
    with a dark outline), masked keys small in the Masked color (sculpt-style 'darkened')."""
    ed_color, ms_color = (*user_settings().mask_editable, 1.0), (*user_settings().mask_masked, 1.0)
    for seg in (s for s in segments if len(s) > 1):
        draw_lines(region, seg, ed_color, 3.0)
    for pts, color, size in ((masked, ms_color, 5.0), (editable, (0.0, 0.0, 0.0, 0.8), 11.0),
                             (editable, ed_color, 7.0)):
        draw_points(pts, color, size)


EXTREME_COLOR = (1.0, 0.85, 0.3, 1.0)


def extreme_preview(context, region):
    """Extreme markers outside a stroke for the selected objects/bones, from their motion path points at the
    key frames (no sampling), so where Mask Extreme will snap is visible."""
    out = []
    for t, path in motion_path_key_paths(context):
        fs = file_settings()
        cycle = cycle_range() if fs.cycle_on else None  # a Cycle loop: its keys, no path ends
        pts = [(f, path[round(f)]) for f in t.fcurve_frames()
               if round(f) in path and (not cycle or cycle[0] <= f <= cycle[1])]
        ext = find_extremes(pts, user_settings().extreme_prominence, user_settings().extreme_angle, user_settings().extreme_window, ends=not cycle)
        pos, allowed = dict(pts), SNAP_KINDS[user_settings().extreme_snap]
        out += [(s, ks & allowed) for f, ks in ext.items() if ks & allowed and (s := screen(region, pos[f]))]
    return out


def draw_extremes(region, markers):
    """Speed extremes = circle, direction extremes = diamond, path ends = small square (both kinds: both)."""
    shapes = {'SPEED': ring_points((0, 0), 7, 16),
              'DIRECTION': [(0, 9), (9, 0), (0, -9), (-9, 0), (0, 9)],
              'END': [(-4, -4), (4, -4), (4, 4), (-4, 4), (-4, -4)]}
    for s, kinds in markers:
        for k in kinds:
            draw_lines(region, [(s.x + x, s.y + y) for x, y in shapes[k]], EXTREME_COLOR)


def draw_extreme_label(label, at):
    """The frame range next to the cursor (the range itself is drawn by the mask display)."""
    color = (*user_settings().mask_editable, 1.0)
    blf.position(0, at.x + 16, at.y + 12, 0)
    blf.size(0, 14)
    blf.color(0, *color)
    blf.draw(0, label)


def draw_overlay():
    """The viewport overlay; while recording, each draw's time goes to the stroke being recorded."""
    start = time.perf_counter()
    draw_overlay_contents()
    if _recording:
        _recording[0].draw((time.perf_counter() - start) * 1000)


def draw_idle_paths(context, region):
    """Outside a stroke: each selected object's / bone's path from the path cache, so the built-in motion paths can
    be off. Before / after the current frame in the Path Before / After colors, a dot per frame, the keys, and the
    current frame's point (the stroke draws its own live path instead)."""
    now, rng = context.scene.frame_current, shown_range(context)
    gpu.state.blend_set('ALPHA')
    for t in map(KeyPath, selected_targets(context)):
        fr, pts = t.path_array()
        xy, ok = screen_array(region, pts)
        scr = {int(f): s for f, s, k in zip(fr.tolist(), xy, ok) if k and is_shown(rng, f)}
        if not scr:
            continue
        fr = sorted(scr)
        for part, color in (([f for f in fr if f <= now], user_settings().path_before),
                            ([f for f in fr if f >= now], user_settings().path_after)):
            if len(part) > 1:
                draw_lines(region, [scr[f] for f in part], (*color, 1.0), 2.0)
        draw_points([scr[f] for f in fr], (*user_settings().path_after, 1.0), 4.0)
        fs = file_settings()
        if fs.cycle_on:  # the seam under the key dots, larger: a ring of the seam color around them
            seam = [scr[f] for f in cycle_range() if f in scr]
            draw_points(seam, (*user_settings().cycle_seam, 1.0), 11.0)
        draw_points([scr[k] for k in {round(f) for f in t.fcurve_frames()} if k in scr], (1.0, 0.55, 0.2, 1.0), 6.0)
        if now in scr:
            draw_points([scr[now]], (0.0, 0.0, 0.0, 0.9), 13.0)
            draw_points([scr[now]], (0.4, 1.0, 0.5, 1.0), 9.0)
    gpu.state.blend_set('NONE')


def draw_overlay_contents():
    context = bpy.context
    region = context.region
    if not region or not context.space_data.overlay.show_overlays:  # this viewport's Overlays switch
        return
    show = user_settings().show_path
    if show and context.mode in MODE_ICONS and "lines" not in _ui:  # any tool; not in a stroke
        draw_idle_paths(context, region)
    if not brush_is_active(context) or "mouse" not in _ui:
        return
    c = Vector((_ui["mouse"][0] - region.x, _ui["mouse"][1] - region.y))
    if not (0 <= c.x < region.width and 0 <= c.y < region.height):
        return
    r = user_settings().size
    orange, blue = (1.0, 0.55, 0.2, 1.0), (0.4, 0.7, 1.0, 1.0)  # brush / drawn stroke
    gpu.state.blend_set('ALPHA')
    brush = _ui.get("kind") or stroke_kind()  # during a stroke: what it runs (Shift: Smooth / Relax)
    if brush in SPACE_BRUSHES:
        pass  # no ring: space_switch.gesture draws the drag
    elif brush == 'MASK_EXTREME':  # extremes of this stroke's track + the range, else a preview of where it snaps
        if _ui.get("extreme"):
            markers, label = _ui["extreme"]
            draw_extremes(region, markers)
            draw_extreme_label(label, c)
        else:
            draw_extremes(region, extreme_preview(context, region))
    elif brush in GESTURES:
        side = user_settings().curve_side if brush == 'CURVE_PROJECT' else user_settings().line_side
        gesture = list(_ui.get("gesture", ()))
        if brush in {'MASK_BOX', 'SELECT_BOX'} and len(gesture) == 2:
            gesture = box_corners(*gesture)  # drawn like the lasso: dashed outline + faint fill
        draw_gesture(region, gesture, brush in {'TRIM', 'MASK_BOX', 'SELECT_BOX', 'SELECT_LASSO'},
                     side == 'LEFT' if brush in {'LINE_PROJECT', 'CURVE_PROJECT'} and side != 'BOTH' else None)
    elif brush == 'TWIST' and _ui.get("pivot"):  # during a Twist stroke: falloff reach around the pivot + arm
        pv = _ui["pivot"]
        draw_lines(region, ring_points(pv, r), (*orange[:3], 0.9))
        draw_lines(region, [pv, c], (*orange[:3], 0.9), kind='LINES')
        draw_points([pv], orange, 10.0)
    else:
        draw_lines(region, ring_points(c, r), (*orange[:3], 0.9))
        strength = _ui.get("strength", user_settings().strength)
        if brush in {'SMOOTH', 'RELAX'} or brush_uses('STRENGTH'):  # inner ring = strength
            draw_lines(region, ring_points(c, r * strength), (*orange[:3], 0.35))
    stroke = _ui.get("stroke", ())  # Extend / Overshoot: the drawn stroke
    if len(stroke) > 1:
        draw_lines(region, stroke, (*blue[:3], 0.9))
    over = _ui.get("overshoot", ())  # Overshoot: the new keys, out and back (drawn over)
    if len(over) > 1:
        draw_lines(region, over, orange)
        draw_points(over, orange, 6.0)
    follow = _ui.get("follow", ())  # Extend followers: ghost strokes (alpha = weight) and end dots (size = weight)
    for w, s, pts in follow:
        if len(pts) > 1:
            draw_lines(region, pts, (*blue[:3], 0.25 + 0.6 * w))
        draw_points([s], blue, 4.0 + 8.0 * w)
    if _ui.get("cursor"):  # Stabilize Stroke: cursor -> brush, as paint_draw_smooth_cursor
        cur = (_ui["cursor"][0] - region.x, _ui["cursor"][1] - region.y)
        draw_lines(region, [cur, c], (1.0, 100 / 255, 100 / 255, 0.5), kind='LINES')
    if show:
        # live preview during a stroke: the whole path + keys (the built-in motion path is recalculated on release)
        for pts in (p for p in _ui.get("lines", ()) if len(p) > 1):
            draw_lines(region, pts, (1.0, 0.8, 0.3, 0.8))
        draw_points(_ui.get("keys", []), orange, 6.0)
        # the current frame's point on the live path (the pose itself catches up on release)
        draw_points(_ui.get("current", []), (0.0, 0.0, 0.0, 0.9), 13.0)
        draw_points(_ui.get("current", []), (0.4, 1.0, 0.5, 1.0), 9.0)
        # mask: from the stroke while painting, else from the motion paths
        mask = _ui.get("mask") if "lines" in _ui else \
            mask_preview(context, region) if file_settings().use_mask or session_settings().brush == 'MASK' else None
        if mask:
            draw_mask(region, *mask)
    gpu.state.blend_set('NONE')
