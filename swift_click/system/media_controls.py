"""Multimedia keys, using the same global commands as a media keyboard.

Windows uses SendInput; macOS goes through mac_native (Quartz events).
"""
import ctypes
import sys

MEDIA_KEYS = {"volume_down": 0xAE, "volume_up": 0xAF,
              "volume_mute":0xAD,
              "media_previous": 0xB1, "media_next": 0xB0, "media_play_pause": 0xB3}


class KeyboardInput(ctypes.Structure):
    _fields_ = [("wVk", ctypes.c_uint16), ("wScan", ctypes.c_uint16),
                ("dwFlags", ctypes.c_uint32), ("time", ctypes.c_uint32),
                ("dwExtraInfo", ctypes.c_size_t)]


class MouseInput(ctypes.Structure):
    _fields_ = [("dx", ctypes.c_int32), ("dy", ctypes.c_int32),
                ("mouseData", ctypes.c_uint32), ("dwFlags", ctypes.c_uint32),
                ("time", ctypes.c_uint32), ("dwExtraInfo", ctypes.c_size_t)]


class InputUnion(ctypes.Union):
    _fields_ = [("ki", KeyboardInput), ("mi", MouseInput)]


class Input(ctypes.Structure):
    _anonymous_ = ("event",)
    _fields_ = [("type", ctypes.c_uint32), ("event", InputUnion)]


def key_events(action):
    vk = MEDIA_KEYS[action]
    events = (Input * 2)()
    for index, flags in ((0, 0x0001), (1, 0x0001 | 0x0002)):
        events[index].type = 1
        events[index].ki = KeyboardInput(vk, 0, flags, 0, 0)
    return events


def _api():
    api = ctypes.WinDLL("user32", use_last_error=True)
    api.SendInput.argtypes = [ctypes.c_uint32, ctypes.POINTER(Input), ctypes.c_int]
    api.SendInput.restype = ctypes.c_uint32
    return api


def send_media_key(action):
    if action not in MEDIA_KEYS:
        raise ValueError("Unknown media command")
    if sys.platform == "darwin":
        from swift_click.system import mac_native
        return mac_native.send_media_key(action)
    if sys.platform == "linux":
        from swift_click.system import linux_native
        return linux_native.send_media_key(action)
    if sys.platform != "win32":
        raise RuntimeError("Media controls are available on Windows in this version.")
    events = key_events(action)
    api = _api()
    sent = api.SendInput(2, events, ctypes.sizeof(Input))
    if sent != 2:
        if sent == 1:
            release = (Input * 1)(events[1])
            api.SendInput(1, release, ctypes.sizeof(Input))
        raise RuntimeError("Windows did not accept the media command.")

def send_video_key(action, stop=None):
    if sys.platform == "darwin":
        from swift_click.system import mac_native
        return mac_native.tap_key(mac_native.HELD_KEYS[action], stop)
    if sys.platform == "linux":
        from swift_click.system import linux_native
        return linux_native.send_video_key(action, stop)
    if sys.platform != "win32":
        raise RuntimeError("Video controls require Windows in this version.")
    vk = {"seek_back":0x25,"seek_forward":0x27}[action]
    api = _api()
    if any(api.GetAsyncKeyState(key) & 0x8000 for key in (0x10,0x11,0x12,0x5B,0x5C,vk)):
        raise RuntimeError("Release the keyboard keys")
    if stop and stop.is_set():
        return
    events = (Input * 2)()
    for event, flags in zip(events,(1,3)):
        event.type = 1
        event.ki = KeyboardInput(vk,0,flags,0,0)
    sent = api.SendInput(2,events,ctypes.sizeof(Input))
    if sent != 2:
        if sent == 1:
            release = (Input * 1)(events[1])
            api.SendInput(1,release,ctypes.sizeof(Input))
        raise RuntimeError("Windows did not accept the arrow key")


# Held keys: video arrows (extended scan codes) and MyWhoosh steering, which BikeControl maps to A/D.
HELD_KEYS = {"seek_back": (0x25, 0x4B, True), "seek_forward": (0x27, 0x4D, True),
             "steer_left": (0x41, 0x1E, False), "steer_right": (0x44, 0x20, False)}


def _held_event(action, release):
    vk, scan, extended = HELD_KEYS[action]
    event = Input(type=1)
    flags = 0x0008 | (0x0001 if extended else 0) | (0x0002 if release else 0)
    event.ki = KeyboardInput(0, scan, flags, 0, 0)
    return vk, event


def arrow_down(action):
    if sys.platform == "darwin":
        from swift_click.system import mac_native
        return mac_native.hold_key(action, True)
    if sys.platform == "linux":
        from swift_click.system import linux_native
        return linux_native.arrow_down(action)
    api = _api()
    vk, event = _held_event(action, False)
    if any(api.GetAsyncKeyState(key) & 0x8000 for key in (0x10,0x11,0x12,0x5B,0x5C,vk)):
        raise RuntimeError("Release the keyboard keys")
    if api.SendInput(1,ctypes.byref(event),ctypes.sizeof(Input)) != 1:
        raise RuntimeError("Windows did not accept the arrow key")


def arrow_up(action):
    if sys.platform == "darwin":
        from swift_click.system import mac_native
        return mac_native.hold_key(action, False)
    if sys.platform == "linux":
        from swift_click.system import linux_native
        return linux_native.arrow_up(action)
    _, event = _held_event(action, True)
    if _api().SendInput(1,ctypes.byref(event),ctypes.sizeof(Input)) != 1:
        raise RuntimeError("Windows did not release the arrow key")
