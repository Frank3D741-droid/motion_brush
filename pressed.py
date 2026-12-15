"""The user's keys: which item an event is."""
import bpy


def is_pressed(kmi, event):
    """The event is this item's key, with exactly its modifiers."""
    modifiers = (bool(kmi.shift), bool(kmi.ctrl), bool(kmi.alt))
    same_key = kmi.type == event.type
    same_modifiers = modifiers == (event.shift, event.ctrl, event.alt)
    return same_key and same_modifiers


def pressed_item(event, keymap_name, idname):
    """The user's active key map item of operator idname that this press is, or None. For keys read inside a modal
    operator, so they follow Preferences > Keymap."""
    keymap = bpy.context.window_manager.keyconfigs.user.keymaps.get(keymap_name)
    if event.value not in {'PRESS', 'DOUBLE_CLICK'} or not keymap:  # a quick second press is a double click
        return None
    items = (kmi for kmi in keymap.keymap_items if kmi.idname == idname and kmi.active)
    pressed = (kmi for kmi in items if is_pressed(kmi, event))
    return next(pressed, None)


def goes_to_blender(event):
    """What a stroke lets through, so playback goes on and can be started and stopped while dragging: the timers and
    the user's playback keys. Everything else could change the curves under the stroke."""
    if event.type.startswith('TIMER'):
        return True
    playback = pressed_item(event, "Frames", "screen.animation_play")
    return playback is not None
