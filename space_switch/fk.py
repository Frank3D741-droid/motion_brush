"""Temporary FK between World Transform Space Switches: an empty goes under another one, so the target it carries follows that
one's turns. The targets' own keys are not touched (Bake Back writes the result); only the keys of the empties that
go under another become relative to their new parent, so nothing shown moves."""
import bpy
from mathutils import Matrix

from ..properties import file_settings
from .. import pose_keeper
from .bake_back import key_frames
from .kinds import kind_of
from .setup import aimed, make_world_transforms_on, rotation_path, sample, scene_frames, set_rotation


def world_transform_links():
    """The Space Switches whose empty is a whole transform (World Transform)."""
    return [link for link in file_settings().space_switch_links
            if link.empty and link.target and (kind := kind_of(link)) and kind.carries_transform]


def carriers(objects):
    """{object: its World Transform empty, None while it has none} for the objects that can go into an FK: not cameras,
    lights, nor the empties of Aim / World Location (they are not a transform). An object that follows a World Transform
    empty stands for it; a bone is not an object: only its empty can be picked."""
    links = world_transform_links()
    followers = {holder: link.empty for link in links for holder, _ in aimed(link)
                 if isinstance(holder, bpy.types.Object)}
    own = {link.empty for link in links}
    other = {link.empty for link in file_settings().space_switch_links if link.empty} - own
    return {o: o if o in own else followers.get(o) for o in objects
            if o.type not in {'CAMERA', 'LIGHT'} and o not in other}


def with_empties(context, objects):
    """{object: its World Transform empty}; the objects that have none get one (Same Place)."""
    found = carriers(objects)
    missing = [o for o in objects if found[o] is None]
    made = dict(zip(missing, make_world_transforms_on(context, missing))) if missing else {}
    return {o: found[o] or made[o] for o in objects}


def loop(relations):
    """Would {child: parent} make a loop with the parents the empties already have?"""
    above = {link.empty: link.empty.parent for link in world_transform_links()} | relations
    for start in relations:
        seen, o = set(), start
        while o in above:
            if o in seen:
                return True
            seen.add(o)
            o = above[o]
    return False


def uneven_scale(matrices):
    """Is any of these world matrices scaled differently along its axes? What is under such a parent cannot keep its
    motion (a rotated child would need shear, which location / rotation / scale cannot give)."""
    return any(max(s) - min(s) > 1e-4 * max(1.0, max(s)) for s in (m.to_scale() for m in matrices))


def stand_ins(objects):
    """{object: what goes into the FK / IK for it}: its World Transform empty, or the object itself where it has none
    yet (the empty it would get sits on it: Same Place)."""
    found = carriers(objects)
    return {o: found.get(o) or o for o in objects}


def dependencies(obj):
    """The objects obj's transform is read from: its parent, and the targets of its constraints and of its bones'
    (an armature is one node: a bone following another bone of the same armature is no loop between objects)."""
    found = {obj.parent} if obj.parent else set()
    for holder in (obj, *(obj.pose.bones if obj.pose else ())):
        for c in holder.constraints:
            found.update(t for t in (getattr(c, "target", None), getattr(c, "pole_target", None),
                                     getattr(c, "space_object", None)) if isinstance(t, bpy.types.Object))
            found.update(t.target for t in getattr(c, "targets", ()) if c.type == 'ARMATURE' and t.target)
    return found - {obj}


def follows(start, goal, planned, dropped):
    """A path start -> ... -> goal, each following the next: the scene's dependencies, without `dropped` and with
    `planned` ({node: {nodes}}; a node not made yet is a name). None if there is none."""
    seen, todo = set(), [(start, [start])]
    while todo:
        node, path = todo.pop()
        if node == goal:
            return path
        if node in seen:
            continue
        seen.add(node)
        ahead = (dependencies(node) if isinstance(node, bpy.types.Object) else set()) - dropped.get(node, set())
        todo.extend((n, [*path, n]) for n in ahead | planned.get(node, set()))
    return None


def loop_text(path):
    return "That would make a loop: " + " → ".join(n.name if isinstance(n, bpy.types.Object) else n for n in path) \
        + " (each follows the next): nothing was made"


def planned_empties(objects):
    """(node per object: its World Transform empty or the name of the one it would get, {object: {that name}})."""
    found = carriers(objects)
    node = {o: found.get(o) or f"the World Transform empty of {o.name}" for o in objects}
    return node, {o: {node[o]} for o in objects if not found.get(o)}


def fk_loop(relations):
    """The loop {child object: parent object} would make (an empty goes under another), or None."""
    node, planned = planned_empties([*relations, *relations.values()])
    dropped = {}
    for c, p in relations.items():
        planned.setdefault(node[c], set()).add(node[p])
        if isinstance(node[c], bpy.types.Object) and node[c].parent:
            dropped.setdefault(node[c], set()).add(node[c].parent)  # the parent it leaves
    return next((loop for c, p in relations.items() if (path := follows(node[p], node[c], planned, dropped))
                 for loop in [[node[c], *path]]), None)


def refusal(context, relations):
    """Why {child object: parent object} cannot be linked, read before any empty is made (nothing is changed when an FK
    is refused: an operator that changed data and reports it did nothing confuses Undo), or None."""
    if found := fk_loop(relations):
        return loop_text(found)
    stand = stand_ins([*relations, *relations.values()])
    mapped = {stand[c]: stand[p] for c, p in relations.items()}
    scene, parents = context.scene, list(dict.fromkeys(mapped.values()))
    span = sorted({*scene_frames(scene), *(f for o in parents for f in key_frames(o))})
    hand = pose_keeper.remember(scene)
    matrices = sample(context, parents, span)
    pose_keeper.put_back(hand)
    uneven = next((p for i, p in enumerate(parents) if uneven_scale(matrices[f][i] for f in span)), None)
    return f"{uneven.name} is scaled unevenly: what is under it would not keep its motion" if uneven else None


def key_local(empty, matrix, frame, previous):
    """Key the channels of `empty` so that they give `matrix` (relative to its parent); previous: {empty: last rotation}
    so the rotation does not jump between frames."""
    location, rotation, scale = matrix.decompose()
    empty.location, empty.scale = location, scale
    previous[empty] = set_rotation(empty, rotation, previous.get(empty))
    for path in ("location", rotation_path(empty), "scale"):
        empty.keyframe_insert(path, frame=frame)


def put_under(context, relations):
    """relations {child empty: parent empty, or None for a top}: every child under its parent, what everything shows
    unchanged, in one pass over the frames. Returns why not (nothing is changed then), or None."""
    scene = context.scene
    if loop(relations):
        return "That would make a loop"
    involved = list(dict.fromkeys([*(p for p in relations.values() if p), *relations]))
    span = sorted({*scene_frames(scene), *(f for e in involved for f in key_frames(e))})
    hand = [posed for posed in pose_keeper.remember(scene) if posed[0] not in involved]  # the involved empties are re-keyed
    matrices = sample(context, involved, span)
    motion = {e: {f: matrices[f][i] for f in span} for i, e in enumerate(involved)}
    uneven = next((p for p in set(relations.values()) if p and uneven_scale(motion[p].values())), None)
    if uneven:
        pose_keeper.put_back(hand)
        return f"{uneven.name} is scaled unevenly: what is under it would not keep its motion"
    for child, parent in relations.items():
        child.parent = parent
        child.matrix_parent_inverse = Matrix.Identity(4)
    previous = {}
    for f in span:
        for child, parent in relations.items():
            local = motion[parent][f].inverted_safe() @ motion[child][f] if parent else motion[child][f]
            key_local(child, local, f, previous)
    scene.frame_set(scene.frame_current)  # keying left the empties with the values of the last frame
    pose_keeper.put_back(hand)
    return None


def release(context, empty):
    """The empties under `empty` go under the one above it (or become tops), what they show unchanged. Returns why not,
    or None."""
    under = {link.empty: empty.parent for link in world_transform_links() if link.empty.parent == empty}
    return put_under(context, under) if under else None
