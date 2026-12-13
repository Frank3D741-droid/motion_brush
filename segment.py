"""The point of a segment nearest to a point (2D or 3D), for both editors' brushes."""


def segment_param(p, a, b):
    """0..1 along a-b of the point nearest to p (0 when a == b).

    Not mathutils.geometry.intersect_point_line: it differs in the last digits, and where keys cost exactly the same
    to remove (a regular curve) Simplify then picks another one."""
    ab = b - a
    if not ab.length_squared:
        return 0.0
    return max(0.0, min(1.0, (p - a).dot(ab) / ab.length_squared))


def segment_distance(p, a, b):
    """Distance from p to the segment a-b (3D View; the Graph Editor's differs in the last digits, see there)."""
    nearest = a.lerp(b, segment_param(p, a, b))
    return (p - nearest).length
