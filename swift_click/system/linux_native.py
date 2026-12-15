"""Linux desktop actions for X11 and XWayland-visible windows."""
import os
import sys
import threading
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

_INPUT_LOCK = threading.Lock()


def _require_x11():
    if sys.platform != "linux":
        raise RuntimeError("Linux desktop actions are only available on Linux")
    if not os.environ.get("DISPLAY"):
        raise RuntimeError("Linux desktop actions require an X11 display, or XWayland in a Wayland session.")


@contextmanager
def _display():
    _require_x11()
    try:
        from Xlib import display
    except ImportError as exc:
        raise RuntimeError("Install Swift Click's Linux dependencies to use X11 desktop actions.") from exc
    try:
        connection = display.Display()
    except Exception as exc:
        raise RuntimeError("Could not connect to the X11 display.") from exc
    try:
        yield connection
    finally:
        connection.close()


def _atoms(connection):
    names = (
        "_NET_CLIENT_LIST", "_NET_CLIENT_LIST_STACKING", "_NET_ACTIVE_WINDOW",
        "_NET_WM_NAME", "UTF8_STRING", "_NET_WM_PID", "_NET_WM_STATE",
        "_NET_WM_STATE_HIDDEN", "_NET_CLOSE_WINDOW",
        "WM_PROTOCOLS", "WM_DELETE_WINDOW", "WM_CHANGE_STATE", "WM_NAME",
    )
    return {name: connection.intern_atom(name) for name in names}


def _property(window, atom, type_atom=0):
    try:
        return window.get_full_property(atom, type_atom)
    except Exception:
        return None


def _title(window, atoms):
    prop = _property(window, atoms["_NET_WM_NAME"], atoms["UTF8_STRING"])
    if prop is None:
        prop = _property(window, atoms["WM_NAME"])
    if prop is None:
        return ""
    value = prop.value
    if isinstance(value, bytes):
        return value.decode("utf-8", "replace").strip()
    return str(value).strip()


def _path(window, atoms):
    prop = _property(window, atoms["_NET_WM_PID"])
    if prop is None or not len(prop.value):
        return ""
    try:
        return str(Path(f"/proc/{int(prop.value[0])}/exe").resolve())
    except (OSError, ValueError, TypeError):
        return ""


def _handles(connection, atoms):
    root = connection.screen().root
    for name in ("_NET_CLIENT_LIST_STACKING", "_NET_CLIENT_LIST"):
        prop = _property(root, atoms[name])
        if prop is not None:
            return [int(handle) for handle in prop.value]
    try:
        return [child.id for child in root.query_tree().children]
    except Exception:
        return []


def _window(connection, handle):
    try:
        return connection.create_resource_object("window", int(handle))
    except (TypeError, ValueError):
        return None


def _mapped(window, X):
    try:
        return window.get_attributes().map_state == X.IsViewable
    except Exception:
        return False


def _bounds(window, root):
    geometry = window.get_geometry()
    origin = root.translate_coords(window, 0, 0)
    return origin.x, origin.y, geometry.width, geometry.height


def _send_client_message(connection, window, atom, data, mask):
    from Xlib import X, protocol

    root = connection.screen().root
    event = protocol.event.ClientMessage(
        window=window,
        client_type=atom,
        data=(32, data),
    )
    root.send_event(event, event_mask=mask, propagate=False)
    connection.flush()


def _keysym(vk):
    from Xlib import XK

    media_keysyms = {
        0xAD: 0x1008FF12, 0xAE: 0x1008FF11, 0xAF: 0x1008FF13,
        0xB0: 0x1008FF17, 0xB1: 0x1008FF16, 0xB3: 0x1008FF14,
    }
    if vk in media_keysyms:
        return media_keysyms[vk]
    special = {
        0x08: "BackSpace", 0x09: "Tab", 0x0D: "Return", 0x13: "Pause",
        0x1B: "Escape", 0x20: "space", 0x21: "Page_Up", 0x22: "Page_Down",
        0x23: "End", 0x24: "Home", 0x25: "Left", 0x26: "Up", 0x27: "Right",
        0x28: "Down", 0x2C: "Print", 0x2D: "Insert", 0x2E: "Delete",
        0x5B: "Super_L", 0x5C: "Super_R", 0xA0: "Shift_L", 0xA1: "Shift_R",
        0xA2: "Control_L", 0xA3: "Control_R", 0xA4: "Alt_L", 0xA5: "Alt_R",
        0xAD: "XF86AudioMute", 0xAE: "XF86AudioLowerVolume",
        0xAF: "XF86AudioRaiseVolume", 0xB0: "XF86AudioNext",
        0xB1: "XF86AudioPrev", 0xB3: "XF86AudioPlay",
    }
    if 0x30 <= vk <= 0x39 or 0x41 <= vk <= 0x5A:
        name = chr(vk).lower()
    elif 0x70 <= vk <= 0x87:
        name = f"F{vk - 0x6F}"
    else:
        name = special.get(vk, {
            0xBA: "semicolon", 0xBB: "equal", 0xBC: "comma",
            0xBD: "minus", 0xBE: "period", 0xBF: "slash",
            0xC0: "grave", 0xDB: "bracketleft", 0xDC: "backslash",
            0xDD: "bracketright", 0xDE: "apostrophe",
        }.get(vk, ""))
    return XK.string_to_keysym(name) if name else 0


def keysym_to_vk(keysym):
    from Xlib import XK

    media = {
        0x1008FF12: 0xAD, 0x1008FF11: 0xAE, 0x1008FF13: 0xAF,
        0x1008FF17: 0xB0, 0x1008FF16: 0xB1, 0x1008FF14: 0xB3,
    }
    if keysym in media:
        return media[keysym]
    modifiers = {
        XK.XK_Shift_L: 0xA0, XK.XK_Shift_R: 0xA1,
        XK.XK_Control_L: 0xA2, XK.XK_Control_R: 0xA3,
        XK.XK_Alt_L: 0xA4, XK.XK_Alt_R: 0xA5,
        XK.XK_Super_L: 0x5B, XK.XK_Super_R: 0x5C,
        XK.XK_Meta_L: 0x5B, XK.XK_Meta_R: 0x5C,
    }
    if keysym in modifiers:
        return modifiers[keysym]
    if XK.XK_F1 <= keysym <= XK.XK_F24:
        return 0x70 + keysym - XK.XK_F1
    names = {
        XK.XK_BackSpace: 0x08, XK.XK_Tab: 0x09, XK.XK_Return: 0x0D,
        XK.XK_Pause: 0x13, XK.XK_Escape: 0x1B, XK.XK_space: 0x20,
        XK.XK_Page_Up: 0x21, XK.XK_Page_Down: 0x22, XK.XK_End: 0x23,
        XK.XK_Home: 0x24, XK.XK_Left: 0x25, XK.XK_Up: 0x26,
        XK.XK_Right: 0x27, XK.XK_Down: 0x28, XK.XK_Print: 0x2C,
        XK.XK_Insert: 0x2D, XK.XK_Delete: 0x2E,
    }
    if keysym in names:
        return names[keysym]
    text = XK.keysym_to_string(keysym)
    if text and len(text) == 1:
        char = text.upper()
        if "0" <= char <= "9" or "A" <= char <= "Z":
            return ord(char)
        return {
            ";": 0xBA, "=": 0xBB, ",": 0xBC, "-": 0xBD, ".": 0xBE,
            "/": 0xBF, "`": 0xC0, "[": 0xDB, "\\": 0xDC,
            "]": 0xDD, "'": 0xDE,
        }.get(char, 0)
    return 0


def native_key_to_vk(keysym):
    try:
        return keysym_to_vk(keysym)
    except (ImportError, AttributeError):
        return 0


def _keycode(connection, vk):
    code = connection.keysym_to_keycode(_keysym(vk))
    if not code:
        raise RuntimeError(f"Key {vk:#04x} is unavailable on this X11 keyboard.")
    return code


def _fake_key(connection, keycode, pressed):
    from Xlib import X
    from Xlib.ext import xtest

    xtest.fake_input(connection, X.KeyPress if pressed else X.KeyRelease, keycode)


def _key_is_down(connection, vk):
    code = connection.keysym_to_keycode(_keysym(vk))
    if not code:
        return False
    keymap = connection.query_keymap()
    return bool(keymap[code // 8] & (1 << (code % 8)))


def _check_keys_released(connection, vk):
    modifiers = (0xA0, 0xA1, 0xA2, 0xA3, 0xA4, 0xA5, 0x5B, 0x5C)
    if any(_key_is_down(connection, key) for key in (*modifiers, vk)):
        raise RuntimeError("Release the keyboard keys")


def _tap_vks(vks):
    from Xlib.ext import xtest

    with _display() as connection:
        pressed = []
        try:
            for vk in vks:
                code = _keycode(connection, vk)
                _fake_key(connection, code, True)
                pressed.append(code)
            for code in reversed(pressed):
                _fake_key(connection, code, False)
            pressed.clear()
            connection.sync()
        finally:
            for code in reversed(pressed):
                _fake_key(connection, code, False)
            if pressed:
                connection.sync()


def send_shortcut(binding):
    from swift_click.system.keyboard_shortcuts import MODIFIER_VK, ordered

    codes = [MODIFIER_VK[name] for name in ordered(binding["modifiers"])]
    if binding["key"] is not None:
        codes.append(binding["key"])
    with _INPUT_LOCK:
        _tap_vks(codes)


def send_media_key(action):
    mapping = {
        "volume_down": 0xAE, "volume_up": 0xAF, "volume_mute": 0xAD,
        "media_previous": 0xB1, "media_next": 0xB0, "media_play_pause": 0xB3,
    }
    try:
        vk = mapping[action]
    except KeyError:
        raise ValueError("Unknown media command") from None
    with _INPUT_LOCK:
        _tap_vks([vk])


def _held_vk(action):
    return {"seek_back": 0x25, "seek_forward": 0x27,
            "steer_left": 0x41, "steer_right": 0x44}[action]


def arrow_down(action):
    with _INPUT_LOCK, _display() as connection:
        code = _keycode(connection, _held_vk(action))
        _check_keys_released(connection, _held_vk(action))
        _fake_key(connection, code, True)
        connection.sync()


def arrow_up(action):
    with _INPUT_LOCK, _display() as connection:
        _fake_key(connection, _keycode(connection, _held_vk(action)), False)
        connection.sync()


def send_video_key(action, stop=None):
    if stop and stop.is_set():
        return
    vk = {"seek_back": 0x25, "seek_forward": 0x27}[action]
    with _INPUT_LOCK, _display() as connection:
        _check_keys_released(connection, vk)
        _tap_vks([vk])


def position():
    with _display() as connection:
        pointer = connection.screen().root.query_pointer()
        return pointer.root_x, pointer.root_y


def screens():
    from PySide6.QtGui import QGuiApplication

    app = QGuiApplication.instance()
    if app is None:
        raise RuntimeError("Display information is unavailable")
    found = []
    for index, screen in enumerate(app.screens()):
        geometry = screen.geometry()
        identity = "|".join((screen.manufacturer(), screen.model(), screen.serialNumber())).strip("|")
        found.append({
            "device": screen.name() or f"screen-{index}",
            "identity": identity or f"{screen.name()}-{index}",
            "width": geometry.width(), "height": geometry.height(),
            "dpi_x": max(1, round(screen.logicalDotsPerInchX())),
            "dpi_y": max(1, round(screen.logicalDotsPerInchY())),
            "left": geometry.x(), "top": geometry.y(),
        })
    return found


def send_mouse(button, pressed):
    from Xlib import X
    from Xlib.ext import xtest

    with _display() as connection:
        xtest.fake_input(connection, X.ButtonPress if pressed else X.ButtonRelease, button)
        connection.sync()


def click(point=None, stop=None, *, guard=None):
    if stop and stop.is_set():
        return
    with _INPUT_LOCK, _display() as connection:
        from Xlib import X
        from Xlib.ext import xtest

        root = connection.screen().root
        pointer = root.query_pointer()
        original = (pointer.root_x, pointer.root_y)
        if pointer.mask & X.Button1Mask:
            raise RuntimeError("Release the mouse button")
        target = point
        if target is not None:
            if stop and stop.is_set():
                return
            root.warp_pointer(target[0], target[1])
            connection.sync()
        try:
            if stop and stop.is_set():
                return
            if guard:
                guard()
            xtest.fake_input(connection, X.ButtonPress, 1)
            connection.sync()
            try:
                xtest.fake_input(connection, X.ButtonRelease, 1)
                connection.sync()
            except Exception:
                xtest.fake_input(connection, X.ButtonRelease, 1)
                connection.sync()
                raise
        finally:
            if target is not None:
                current = root.query_pointer()
                if (current.root_x, current.root_y) == target:
                    root.warp_pointer(original[0], original[1])
                    connection.sync()


@dataclass(frozen=True)
class WindowInfo:
    handle: int
    path: str
    title: str
    bounds: tuple
    app_id: str = ""

    def identity(self):
        return {"path": self.path, "title": self.title}


class NativeLinuxWindows:
    def _describe(self, connection, atoms, handle):
        window = _window(connection, handle)
        if window is None:
            return None
        try:
            window.get_attributes()
        except Exception:
            return None
        title = _title(window, atoms)
        path = _path(window, atoms)
        if not title or not path:
            return None
        try:
            bounds = _bounds(window, connection.screen().root)
        except Exception:
            return None
        return WindowInfo(int(handle), path, title, bounds)

    def describe(self, handle):
        with _display() as connection:
            atoms = _atoms(connection)
            return self._describe(connection, atoms, handle)

    def list(self):
        with _display() as connection:
            atoms = _atoms(connection)
            found = []
            seen = set()
            for handle in _handles(connection, atoms):
                if handle in seen:
                    continue
                seen.add(handle)
                item = self._describe(connection, atoms, handle)
                if item and item.path != str(Path(sys.executable).resolve()):
                    found.append(item)
            return found

    def foreground(self):
        with _display() as connection:
            atoms = _atoms(connection)
            prop = _property(connection.screen().root, atoms["_NET_ACTIVE_WINDOW"])
            return int(prop.value[0]) if prop is not None and len(prop.value) else 0

    def activate(self, handle):
        from Xlib import X

        with _display() as connection:
            atoms = _atoms(connection)
            window = _window(connection, handle)
            if window is None:
                raise RuntimeError("Target window is closed")
            try:
                window.get_attributes()
            except Exception as exc:
                raise RuntimeError("Target window is closed") from exc
            window.map()
            window.configure(stack_mode=X.Above)
            _send_client_message(connection, window, atoms["_NET_ACTIVE_WINDOW"],
                                 [2, X.CurrentTime, 0, 0, 0],
                                 X.SubstructureRedirectMask | X.SubstructureNotifyMask)
            connection.sync()

    def browser_focus(self, handle):
        self.activate(handle)

    def root_owner(self, handle):
        return int(handle)

    def window_at(self, point):
        from Xlib import X

        with _display() as connection:
            atoms = _atoms(connection)
            root = connection.screen().root
            for handle in reversed(_handles(connection, atoms)):
                window = _window(connection, handle)
                if window is None or not _mapped(window, X):
                    continue
                try:
                    left, top, width, height = _bounds(window, root)
                except Exception:
                    continue
                if left <= point[0] < left + width and top <= point[1] < top + height:
                    return self._describe(connection, atoms, handle)
            return None

    def client_rect(self, handle):
        item = self.describe(handle)
        if item is None:
            raise RuntimeError("Target window is unavailable")
        return item.bounds

    def point_visible(self, handle, point):
        item = self.window_at(point)
        return item is not None and item.handle == handle

    def minimize(self, handle):
        from Xlib import X, protocol

        with _display() as connection:
            atoms = _atoms(connection)
            window = _window(connection, handle)
            if window is None:
                raise RuntimeError("Target window is closed")
            root = connection.screen().root
            event = protocol.event.ClientMessage(
                window=window, client_type=atoms["WM_CHANGE_STATE"],
                data=(32, [3, 0, 0, 0, 0]),
            )
            root.send_event(event, event_mask=X.SubstructureRedirectMask | X.SubstructureNotifyMask,
                            propagate=False)
            connection.flush()

    def minimized(self, handle):
        from Xlib import X

        with _display() as connection:
            atoms = _atoms(connection)
            window = _window(connection, handle)
            if window is None:
                return True
            if not _mapped(window, X):
                return True
            prop = _property(window, atoms["_NET_WM_STATE"], Xatom_atom(connection))
            return prop is not None and atoms["_NET_WM_STATE_HIDDEN"] in prop.value

    def close_window(self, handle):
        from Xlib import X

        with _display() as connection:
            atoms = _atoms(connection)
            window = _window(connection, handle)
            if window is None:
                raise RuntimeError("Target window is closed")
            _send_client_message(connection, window, atoms["_NET_CLOSE_WINDOW"],
                                 [X.CurrentTime, 2, 0, 0, 0],
                                 X.SubstructureRedirectMask | X.SubstructureNotifyMask)

    def exists(self, handle):
        with _display() as connection:
            try:
                connection.create_resource_object("window", int(handle)).get_attributes()
                connection.sync()
                return True
            except Exception:
                return False


def Xatom_atom(connection):
    from Xlib import Xatom
    return Xatom.ATOM
