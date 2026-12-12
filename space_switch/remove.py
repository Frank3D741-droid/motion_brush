"""Remove a Space Switch without baking: its constraints, its empty (also when the empty was already deleted from the
scene and only its link still holds it), its action and the link. One at a time (X on a row) or all those of the
selection (Remove)."""
import bpy

from ..properties import file_settings
from .bake_back import drop_stale, remove_empty
from .fk import refusal, release, world_transform_links
from .ik import chain_of, remove_chain
from .kinds import unexpected
from .setup import aimed, link_of


def remove_aim(scene, link):
    """Returns warnings. What is already gone (Ctrl+Z, a deleted empty) is skipped; the link always goes."""
    held = aimed(link) if link.target and link.empty else []
    warnings = [f"{holder.name}: not only Aim's / World Location's constraints ({why}), left as they are"
                for holder, constraints in held if (why := unexpected(link, constraints))]
    for holder, constraints in held:
        if not unexpected(link, constraints):
            for c in constraints:
                holder.constraints.remove(c)
    if link.empty:
        remove_empty(scene, link.empty)
    drop_stale()
    return warnings


def built_on(things):
    """The Space Switches built on these objects (their target is one of them), and on those in turn: their empties,
    each before the one it is built on."""
    found, todo = [], list(things)
    while todo:
        thing = todo.pop()
        for link in file_settings().space_switch_links:
            if link.empty and link.kind != 'IK' and link.target == thing and link.empty not in found:
                found.append(link.empty)
                todo.append(link.empty)
    return found[::-1]  # found after what it is built on: reversed, the top ones go first


def remove_one(context, empty):
    """Take one Space Switch away (an IK chain it is a joint of goes first); what hangs under its empty goes under the
    one above, keeping its motion. Returns messages."""
    link = link_of(empty)
    if link is None:  # already gone
        return []
    if link.kind == 'IK':
        remove_chain(context.scene, link)
        return []
    messages = []
    if chain := chain_of(empty):  # an IK chain cannot lose a joint
        remove_chain(context.scene, chain)
        messages.append(f"{empty.name}: the IK chain through it was taken away too")
    if why := release(context, empty):
        messages.append(f"{empty.name}: {why}")
    return messages + remove_aim(context.scene, link_of(empty))  # found again: the removals above moved the links


def remove_switch(context, empty):
    """X on the Space Switch whose empty this is (an IK chain: its armature), and on every Space Switch built on what
    goes with it (its empty, an IK chain's pole), the top ones first. Returns (removed, messages). Nothing is changed
    when one of them cannot go (what hangs under its empty could not keep its motion)."""
    link = link_of(empty)
    if link is None:  # an earlier removal in this call took it with it
        return False, []
    chain = link if link.kind == 'IK' else chain_of(empty)
    upper = built_on([empty, *([chain.target] if chain else [])])
    for e in [*upper, *([] if link.kind == 'IK' else [empty])]:
        under = [link.empty for link in world_transform_links() if link.empty.parent == e]
        if under and e.parent and (why := refusal(context, {c: e.parent for c in under})):
            return False, [f"{e.name}: {why}"]
    messages = [f"{empty.name}: the Space Switches built on it were removed too: "
                f"{', '.join(e.name for e in upper)}"] if upper else []
    for e in [*upper, empty]:
        messages += remove_one(context, e)
    return True, messages


def picked(context):
    """The Space Switches whose empty or target is selected."""
    chosen = set(context.selected_objects or ())
    return [link for link in file_settings().space_switch_links
            if link.empty and link.target and (link.empty in chosen or link.target in chosen)]


class MOTION_BRUSH_OT_space_switch_remove(bpy.types.Operator):
    """Remove this Space Switch without baking: its constraints and empty go, the target keeps its own keys"""
    bl_idname = "motion_brush.space_switch_remove"
    bl_label = "Remove Space Switch"
    bl_options = {'REGISTER', 'UNDO'}

    index: bpy.props.IntProperty(options={'HIDDEN', 'SKIP_SAVE'})

    def execute(self, context):
        links = file_settings().space_switch_links
        if not 0 <= self.index < len(links):
            return {'CANCELLED'}
        if not links[self.index].empty:  # its empty was deleted: only the link is left
            remove_aim(context.scene, links[self.index])
            return {'FINISHED'}
        removed, messages = remove_switch(context, links[self.index].empty)
        for m in messages:
            self.report({'WARNING'}, m)
        return {'FINISHED'} if removed else {'CANCELLED'}


class MOTION_BRUSH_OT_space_switch_remove_selected(bpy.types.Operator):
    bl_description = ("Remove the Space Switches of the selected targets or empties without baking, as X on "
                      "each of their rows: the targets keep their own keys")
    bl_idname = "motion_brush.space_switch_remove_selected"
    bl_label = "Remove"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return context.mode in {'OBJECT', 'POSE'} and bool(picked(context))

    def execute(self, context):
        empties = [link.empty for link in picked(context)]
        results = [remove_switch(context, e) for e in empties]
        for m in (m for _, messages in results for m in messages):
            self.report({'WARNING'}, m)
        count = sum(removed for removed, _ in results)
        self.report({'INFO'}, f"Removed {count} Space Switch(es)")
        return {'FINISHED'} if count else {'CANCELLED'}
