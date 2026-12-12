"""The user's keys: which item an event is, and one row of a Hotkeys panel: active toggle, name, key combo, restore if modified.
Follows CloudRig's bs_utils/hotkeys.py draw_kmi() (GPL-3.0-or-later, Blender Foundation)."""
import bpy


def draw_key_row(layout, keymap, kmi, label, group="", icon='NONE'):
    split = layout.split(factor=0.75)
    row = split.row(align=True)
    row.prop(kmi, "active", text="", emboss=False)
    row.label(text=label)
    if icon != 'NONE':
        row.label(text=group, icon=icon)
    right = split.row(align=True)
    sub = right.row(align=True)
    sub.enabled = kmi.active
    sub.prop(kmi, "type", text="", full_event=True)
    if kmi.is_user_modified:
        right.context_pointer_set("keymap", keymap)
        right.operator("preferences.keyitem_restore", text="", icon='BACK').item_id = kmi.id


def pressed_item(event, keymap_name, idname):
    """The user's active key map item of operator idname that this press is, or None. For keys read inside a modal
    operator, so they follow the Hotkeys panel."""
    keymap = bpy.context.window_manager.keyconfigs.user.keymaps.get(keymap_name)
    if event.value not in {'PRESS', 'DOUBLE_CLICK'} or not keymap:  # a quick second press is a double click
        return None
    return next((k for k in keymap.keymap_items
                 if k.idname == idname and k.active and k.type == event.type and bool(k.shift) == event.shift
                 and bool(k.ctrl) == event.ctrl and bool(k.alt) == event.alt), None)


def goes_to_blender(event):
    """What a stroke lets through, so playback goes on and can be started and stopped while dragging: the timers and
    the user's playback keys. Everything else could change the curves under the stroke."""
    return event.type.startswith('TIMER') or pressed_item(event, "Frames", "screen.animation_play") is not None
