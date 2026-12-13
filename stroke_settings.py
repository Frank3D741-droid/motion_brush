"""What every brush stroke has, in the 3D view and the Graph Editor: Stabilize Stroke. Each editor keeps its own values;
Falloff is per brush (each editor's settings keep one per brush, next to Size and Strength)."""
import bpy


class StrokeSettings:
    """Mixed into both editors' preference classes."""
    use_stabilize: bpy.props.BoolProperty(
        name="Stabilize Stroke",
        description="Brush lags behind the mouse and follows a smoother path",
        default=False,
    )
    stabilize_radius: bpy.props.IntProperty(
        name="Radius",
        description="Minimum distance from the last point before the stroke continues",
        default=35,
        min=10,
        max=200,
        subtype='PIXEL',
    )
    stabilize_factor: bpy.props.FloatProperty(
        name="Factor",
        description="Higher values give a smoother stroke",
        default=0.75,
        min=0.5,
        max=0.99,
        subtype='FACTOR',
    )


def stabilized(brush, mouse, settings):
    """Where the brush goes while the mouse is at `mouse`: there, or with Stabilize Stroke the lagging point of
    paint_stroke.cc (paint_smooth_stroke): no move within the radius, else lerp(mouse, brush, factor)."""
    if not settings.use_stabilize:
        return mouse
    if (mouse - brush).length < settings.stabilize_radius:
        return brush
    return mouse.lerp(brush, settings.stabilize_factor)
