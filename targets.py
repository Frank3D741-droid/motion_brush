"""Reading the targets (objects / pose bones): channels, world positions, Jacobians."""
import bpy
from mathutils import Matrix


def channelbag(idb):
    """The F-Curve container of the data-block's action: the slot's channelbag (Blender 4.4+ layered actions), else
    the action itself (4.2 / 4.3: Action.fcurves)."""
    ad = idb.animation_data
    if not (ad and ad.action):
        return None
    if not hasattr(ad, "action_slot"):
        return ad.action
    strips = (s for layer in ad.action.layers for s in layer.strips)
    return next((bag for s in strips if ad.action_slot and (bag := s.channelbag(ad.action_slot))), None)


def selected_targets(context):
    """The selected pose bones in Pose mode, else the selected objects."""
    return (context.selected_pose_bones if context.mode == 'POSE' else context.selected_objects) or ()


def world_pos(target):
    return target.id_data.matrix_world @ target.head if isinstance(target, bpy.types.PoseBone) \
        else target.matrix_world.translation.copy()


def world_matrix(target):
    return target.id_data.matrix_world @ target.matrix if isinstance(target, bpy.types.PoseBone) \
        else target.matrix_world.copy()


def linear_location(target):
    """Can jacobian_from_matrices() be used? Nothing after the channels may change the transform (no constraints of
    its own), and for a bone the location must go through the same parent transform as rotation / scale. That holds
    for Blender's defaults (Inherit Scale Full, Inherit Rotation, Local Location; Relative Parent too); the other
    Inherit Scale modes, no Inherit Rotation or no Local Location do not (Blender transforms location with its own
    parent matrix then). A connected bone ignores its location."""
    if isinstance(target, bpy.types.PoseBone):
        b = target.bone
        return not (target.constraints or b.use_connect) and b.inherit_scale == 'FULL' and b.use_inherit_rotation \
            and b.use_local_location
    return not target.constraints


def jacobian_from_matrices(target):
    """d(world point)/d(location channels) from the evaluated matrices, no scene evaluation: the transform above
    the channels, M = matrix · matrix_basis⁻¹ (bone: armature world too), as world = M @ basis and basis moves
    its origin by the location. None if matrix_basis is singular (zero scale)."""
    basis = target.matrix_basis
    if abs(basis.determinant()) < 1e-12:
        return None
    m = target.id_data.matrix_world @ target.matrix if isinstance(target, bpy.types.PoseBone) else target.matrix_world
    return (m @ basis.inverted()).to_3x3()


def jacobian_by_nudges(target, view_layer, base):
    """d(world point)/d(location channels) by moving each channel 1 unit and evaluating (exact, 3 evaluations)."""
    def nudge(i):
        target.location[i] += 1.0
        view_layer.update()
        d = world_pos(target) - base
        target.location[i] -= 1.0
        return d

    cols = [nudge(i) for i in range(3)]
    view_layer.update()
    return Matrix(cols).transposed()


def update_builtin_paths(context, targets):
    """paths_update for the targets' objects (Object / Pose mode operators need a 3D view in the context)."""
    area = next((a for a in context.window.screen.areas if a.type == 'VIEW_3D'), None)
    if area is None:
        return
    region = next(r for r in area.regions if r.type == 'WINDOW')
    with context.temp_override(area=area, region=region):
        if bpy.context.mode == 'POSE':
            bpy.ops.pose.paths_update()
        elif bpy.context.mode == 'OBJECT':
            bpy.ops.object.paths_update()


def brush_is_active(context):
    """True while the add-on's toolbar tool is the active tool."""
    tool = context.workspace.tools.from_space_view3d_mode(context.mode, create=False)
    return tool is not None and tool.idname in {"motion_brush.object", "motion_brush.pose"}
