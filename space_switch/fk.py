"""Temporary FK between World Transform Space Switches: an empty goes under another one, so the target it carries
follows that one's turns. The targets' own keys are not touched (Bake Back writes the result); only the keys of the
empties that go under another become relative to their new parent, so nothing shown moves."""
import bpy
from mathutils import Matrix

from .. import pose_keeper
from ..properties import file_settings
from .kinds import kind_of
from .setup import (
    aimed,
    holders,
    key_frames,
    make_world_transforms_on,
    rotation_path,
    sample,
    scene_frames,
    set_rotation,
)


def carries_transform(link):
    if not (link.empty and link.target):
        return False
    kind = kind_of(link)
    return bool(kind and kind.carries_transform)


def world_transform_links():
    """The Space Switches whose empty is a whole transform (World Transform)."""
    links = [link for link in file_settings().space_switch_links if carries_transform(link)]
    return links


def followers_of(links):
    """{object: the World Transform empty it follows}."""
    followers = {holder: link.empty
                 for link in links
                 for holder, _ in aimed(link) if isinstance(holder, bpy.types.Object)}
    return followers


def carriers(objects):
    """{object: its World Transform empty, None while it has none} for the objects that can go into an FK: not cameras,
    lights, nor the empties of Aim / World Location (FK passes a whole transform, their targets read only the
    location). An object that follows a World Transform empty stands for it; a bone is not an object: only its empty
    can be picked."""
    links = world_transform_links()
    followers = followers_of(links)
    own = {link.empty for link in links}
    other = {link.empty for link in file_settings().space_switch_links if link.empty} - own

    def empty_of(obj):
        return obj if obj in own else followers.get(obj)

    carried = {o: empty_of(o) for o in objects if o.type not in {'CAMERA', 'LIGHT'} and o not in other}
    return carried


def with_empties(context, objects):
    """{object: its World Transform empty}; the objects that have none get one (Same Place)."""
    found = carriers(objects)
    missing = [o for o in objects if found[o] is None]
    made = dict(zip(missing, make_world_transforms_on(context, missing))) if missing else {}
    return {o: found[o] or made[o] for o in objects}


def returns_to_itself(start, above):
    seen, o = set(), start
    while o in above:
        if o in seen:
            return True
        seen.add(o)
        o = above[o]
    return False


def loop(relations):
    """Would {child: parent} make a loop with the parents the empties already have?"""
    above = {link.empty: link.empty.parent for link in world_transform_links()} | relations
    has_loop = any(returns_to_itself(start, above) for start in relations)
    return has_loop


def is_uneven(scale):
    return max(scale) - min(scale) > 1e-4 * max(1.0, max(scale))


def uneven_scale(matrices):
    """Is any of these world matrices scaled differently along its axes? What is under such a parent cannot keep its
    motion (a rotated child would need shear, which location / rotation / scale cannot give)."""
    return any(is_uneven(m.to_scale()) for m in matrices)


def uneven_text(obj):
    return f"{obj.name} is scaled unevenly: what is under it would not keep its motion"


def stand_ins(objects):
    """{object: what goes into the FK / IK for it}: its World Transform empty, or the object itself where it has none
    yet (the empty it would get sits on it: Same Place)."""
    found = carriers(objects)
    return {o: found.get(o) or o for o in objects}


CONSTRAINT_TARGETS = ("target", "pole_target", "space_object")


def constraint_reads(constraint):
    """The objects a constraint reads."""
    named = (getattr(constraint, name, None) for name in CONSTRAINT_TARGETS)
    yield from (t for t in named if isinstance(t, bpy.types.Object))
    if constraint.type == 'ARMATURE':
        yield from (t.target for t in constraint.targets if t.target)


def dependencies(obj):
    """The objects obj's transform is read from: its parent, and the targets of its constraints and of its bones'
    (an armature is one node: a bone following another bone of the same armature is no loop between objects)."""
    found = {obj.parent} if obj.parent else set()
    for holder in holders(obj):
        for constraint in holder.constraints:
            found.update(constraint_reads(constraint))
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
        real = dependencies(node) if isinstance(node, bpy.types.Object) else set()
        ahead = (real - dropped.get(node, set())) | planned.get(node, set())
        todo.extend((n, [*path, n]) for n in ahead)
    return None


def node_name(node):
    name = node.name if isinstance(node, bpy.types.Object) else node
    return name


def loop_text(path):
    names = " → ".join(map(node_name, path))
    return f"That would make a loop: {names} (each follows the next): nothing was made"


def planned_empties(objects):
    """(node per object: its World Transform empty or the name of the one it would get, {object: {that name}})."""
    found = carriers(objects)
    node = {o: found.get(o) or f"the World Transform empty of {o.name}" for o in objects}
    made = node, {o: {node[o]} for o in objects if not found.get(o)}
    return made


def fk_loop(relations):
    """The loop {child object: parent object} would make (an empty goes under another), or None."""
    node, planned = planned_empties([*relations, *relations.values()])
    dropped = {}
    for child, parent in relations.items():
        planned.setdefault(node[child], set()).add(node[parent])
        if isinstance(node[child], bpy.types.Object) and node[child].parent:
            dropped.setdefault(node[child], set()).add(node[child].parent)  # the parent it leaves
    for child, parent in relations.items():
        path = follows(node[parent], node[child], planned, dropped)
        if path:
            return [node[child], *path]
    return None


def frames_for(scene, objects):
    """The frames that play plus every frame one of the objects holds a key on."""
    frames = sorted({*scene_frames(scene), *(f for o in objects for f in key_frames(o))})
    return frames


def refusal(context, relations):
    """Why {child object: parent object} cannot be linked, read before any empty is made (nothing is changed when an FK
    is refused: an operator that changed data and reports it did nothing confuses Undo), or None."""
    found = fk_loop(relations)
    if found:
        return loop_text(found)
    stand = stand_ins([*relations, *relations.values()])
    mapped = {stand[c]: stand[p] for c, p in relations.items()}
    scene, parents = context.scene, list(dict.fromkeys(mapped.values()))
    span = frames_for(scene, parents)
    hand = pose_keeper.remember(scene)
    matrices = sample(context, parents, span)
    pose_keeper.put_back(hand)
    for i, parent in enumerate(parents):
        if uneven_scale(matrices[f][i] for f in span):
            return uneven_text(parent)
    return None


def key_local(empty, matrix, frame, previous):
    """Key the channels of `empty` so that they give `matrix` (relative to its parent); previous: {empty: last rotation}
    so the rotation does not jump between frames."""
    location, rotation, scale = matrix.decompose()
    empty.location, empty.scale = location, scale
    previous[empty] = set_rotation(empty, rotation, previous.get(empty))
    for path in ("location", rotation_path(empty), "scale"):
        empty.keyframe_insert(path, frame=frame)


def rekey_under(relations, motion, span):
    """Parent every child and key it relative to its parent, so what it showed (motion) stays."""
    for child, parent in relations.items():
        child.parent = parent
        child.matrix_parent_inverse = Matrix.Identity(4)
    previous = {}
    for f in span:
        for child, parent in relations.items():
            local = motion[parent][f].inverted_safe() @ motion[child][f] if parent else motion[child][f]
            key_local(child, local, f, previous)


def put_under(context, relations):
    """relations {child empty: parent empty, or None for a top}: every child under its parent, what everything shows
    unchanged, in one pass over the frames. Returns why not (nothing is changed then), or None."""
    scene = context.scene
    if loop(relations):
        return "That would make a loop"
    involved = list(dict.fromkeys([*(p for p in relations.values() if p), *relations]))
    span = frames_for(scene, involved)
    hand = [posed for posed in pose_keeper.remember(scene) if posed[0] not in involved]  # those are re-keyed
    matrices = sample(context, involved, span)

    def motion_of(i):
        return {f: matrices[f][i] for f in span}

    motion = {e: motion_of(i) for i, e in enumerate(involved)}
    parents = (p for p in set(relations.values()) if p)
    uneven = next((p for p in parents if uneven_scale(motion[p].values())), None)
    if uneven:
        pose_keeper.put_back(hand)
        return uneven_text(uneven)
    rekey_under(relations, motion, span)
    scene.frame_set(scene.frame_current)  # keying left the empties with the values of the last frame
    pose_keeper.put_back(hand)
    return None


def release(context, empty):
    """The empties under `empty` go under the one above it (or become tops), what they show unchanged. Returns why not,
    or None."""
    under = {link.empty: empty.parent for link in world_transform_links() if link.empty.parent == empty}
    return put_under(context, under) if under else None
