"""Keyboard shortcuts: saved as modifiers plus one Windows virtual-key code.

A binding is {"action": "key_shortcut", "modifiers": [...], "key": vk or None}.
The key is a Windows virtual-key code so any layout (AZERTY, QWERTY) replays
the physical key that was recorded; its name comes from Windows at display time.
On macOS the same codes are translated to Mac keycodes, and "win" is Command.
"""
import ctypes
import sys

MODIFIERS = ("ctrl", "alt", "shift", "win")
MODIFIER_VK = {"ctrl": 0xA2, "alt": 0xA4, "shift": 0xA0, "win": 0x5B}
MODIFIER_LABELS = {"ctrl": "Ctrl", "alt": "Alt", "shift": "Shift", "win": "Win"}
# Every left, right and generic modifier code, so a modifier is never the main key.
MODIFIER_CODES = {0x10: "shift", 0x11: "ctrl", 0x12: "alt", 0xA0: "shift", 0xA1: "shift",
                  0xA2: "ctrl", 0xA3: "ctrl", 0xA4: "alt", 0xA5: "alt", 0x5B: "win", 0x5C: "win"}
# Keys Windows expects with KEYEVENTF_EXTENDEDKEY: navigation block, arrows, Win, numpad divide.
EXTENDED = {0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28, 0x2C, 0x2D, 0x2E, 0x5B, 0x5C, 0x5D, 0x6F, 0x90}
FALLBACK_NAMES = {0x08: "Backspace", 0x09: "Tab", 0x0D: "Enter", 0x13: "Pause", 0x1B: "Esc", 0x20: "Space",
                  0x21: "Page Up", 0x22: "Page Down", 0x23: "End", 0x24: "Home", 0x25: "←", 0x26: "↑",
                  0x27: "→", 0x28: "↓", 0x2C: "Print Screen", 0x2D: "Insert", 0x2E: "Delete"}
FALLBACK_NAMES.update({0x70 + i: f"F{i + 1}" for i in range(24)})
FALLBACK_NAMES.update({c: chr(c) for c in range(0x30, 0x3A)})
FALLBACK_NAMES.update({c: chr(c) for c in range(0x41, 0x5B)})
KEYEVENTF_EXTENDEDKEY, KEYEVENTF_KEYUP = 0x0001, 0x0002


def validate_shortcut(binding):
    if not isinstance(binding, dict) or set(binding) != {"action", "modifiers", "key"}:
        raise ValueError("Record a keyboard shortcut")
    modifiers, key = binding["modifiers"], binding["key"]
    if (not isinstance(modifiers, list) or len(set(modifiers)) != len(modifiers)
            or any(m not in MODIFIERS for m in modifiers)):
        raise ValueError("Invalid shortcut modifiers")
    if key is not None and (type(key) is not int or not 1 <= key <= 254 or key in MODIFIER_CODES):
        raise ValueError("Invalid shortcut key")
    if key is None and not modifiers:
        raise ValueError("Record a keyboard shortcut")


def modifier_labels():
    if sys.platform == "darwin":
        from swift_click.system.mac_native import MODIFIER_LABELS as labels
        return labels
    return MODIFIER_LABELS


def native_key(code):
    """Windows virtual-key code for a key event's native code (0 when unknown)."""
    if sys.platform == "linux":
        from swift_click.system import linux_native
        return linux_native.native_key_to_vk(code)
    if sys.platform != "darwin":
        return code
    from swift_click.system.mac_native import MAC_MODIFIER_CODES, MAC_TO_VK
    if code in MAC_MODIFIER_CODES:
        return MODIFIER_VK[MAC_MODIFIER_CODES[code]]
    return MAC_TO_VK.get(code, 0)


def held_modifiers(qt_modifiers):
    """Saved modifier names from Qt flags. Qt on macOS reports Command as Control."""
    from PySide6.QtCore import Qt
    flags = {"ctrl": Qt.KeyboardModifier.ControlModifier, "alt": Qt.KeyboardModifier.AltModifier,
             "shift": Qt.KeyboardModifier.ShiftModifier, "win": Qt.KeyboardModifier.MetaModifier}
    if sys.platform == "darwin":
        flags["ctrl"], flags["win"] = flags["win"], flags["ctrl"]
    return {name for name, flag in flags.items() if qt_modifiers & flag}


def ordered(modifiers):
    return [m for m in MODIFIERS if m in modifiers]


def key_label(vk):
    if sys.platform == "win32" and vk not in (0x25, 0x26, 0x27, 0x28):
        try:
            api = ctypes.WinDLL("user32")
            scan = api.MapVirtualKeyW(vk, 0)
            if scan:
                buffer = ctypes.create_unicode_buffer(32)
                lparam = (scan << 16) | ((1 << 24) if vk in EXTENDED else 0)
                if api.GetKeyNameTextW(lparam, buffer, 32) > 0:
                    text = buffer.value
                    return text if len(text) > 1 else text.upper()
        except (OSError, AttributeError):
            pass
    return FALLBACK_NAMES.get(vk, f"Key {vk:#04x}")


def shortcut_label(binding):
    labels = modifier_labels()
    parts = [labels[m] for m in ordered(binding.get("modifiers", []))]
    if binding.get("key") is not None:
        parts.append(key_label(binding["key"]))
    return " + ".join(parts)


def shortcut_codes(binding):
    """Virtual keys in press order: modifiers first, then the main key."""
    codes = [MODIFIER_VK[m] for m in ordered(binding["modifiers"])]
    if binding["key"] is not None:
        codes.append(binding["key"])
    return codes


def shortcut_events(binding):
    from swift_click.system.media_controls import Input, KeyboardInput
    codes = shortcut_codes(binding)
    sequence = [(vk, 0) for vk in codes] + [(vk, KEYEVENTF_KEYUP) for vk in reversed(codes)]
    events = (Input * len(sequence))()
    for event, (vk, flags) in zip(events, sequence):
        event.type = 1
        event.ki = KeyboardInput(vk, 0, flags | (KEYEVENTF_EXTENDEDKEY if vk in EXTENDED else 0), 0, 0)
    return events


def send_shortcut(binding):
    validate_shortcut(binding)
    if sys.platform == "darwin":
        from swift_click.system import mac_native
        return mac_native.send_shortcut(ordered(binding["modifiers"]), binding["key"])
    if sys.platform == "linux":
        from swift_click.system import linux_native
        return linux_native.send_shortcut(binding)
    if sys.platform != "win32":
        raise RuntimeError("Keyboard shortcuts are available on Windows in this version.")
    from swift_click.system.media_controls import Input, _api
    events = shortcut_events(binding)
    api = _api()
    sent = api.SendInput(len(events), events, ctypes.sizeof(Input))
    if sent != len(events):
        # Never leave a modifier pressed: release everything that may be down.
        half = len(events) // 2
        releases = (Input * half)(*events[half:])
        api.SendInput(half, releases, ctypes.sizeof(Input))
        raise RuntimeError("Windows did not accept the keyboard shortcut.")
