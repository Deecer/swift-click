import os
import subprocess
import sys
import unittest
from importlib.util import find_spec
from unittest.mock import patch

from swift_click.system import linux_native


class LinuxDesktopRequirementsTests(unittest.TestCase):
    def test_requires_an_xwayland_display_in_wayland_sessions(self):
        with patch.object(linux_native.sys, "platform", "linux"), \
                patch.dict(os.environ, {"XDG_SESSION_TYPE": "wayland"}, clear=True):
            with self.assertRaisesRegex(RuntimeError, "XWayland"):
                linux_native._require_x11()

    def test_accepts_xwayland_display_in_wayland_sessions(self):
        with patch.object(linux_native.sys, "platform", "linux"), \
                patch.dict(os.environ, {"XDG_SESSION_TYPE": "wayland", "DISPLAY": ":1"}, clear=True):
            linux_native._require_x11()

    def test_rejects_non_linux_platform(self):
        with patch.object(linux_native.sys, "platform", "darwin"):
            with self.assertRaisesRegex(RuntimeError, "only available on Linux"):
                linux_native._require_x11()

    def test_native_window_backend_is_lazy_without_a_display(self):
        with patch.object(linux_native.sys, "platform", "linux"), \
                patch.dict(os.environ, {}, clear=True):
            self.assertIsInstance(linux_native.NativeLinuxWindows(), linux_native.NativeLinuxWindows)


@unittest.skipUnless(sys.platform == "linux" and find_spec("Xlib"), "requires python-xlib on Linux")
class LinuxKeyMappingTests(unittest.TestCase):
    def test_letters_and_common_native_keys_map_to_saved_virtual_keys(self):
        from Xlib import XK

        self.assertEqual(linux_native.native_key_to_vk(XK.string_to_keysym("a")), 0x41)
        self.assertEqual(linux_native.native_key_to_vk(XK.string_to_keysym("0")), 0x30)
        self.assertEqual(linux_native.native_key_to_vk(XK.string_to_keysym("Left")), 0x25)
        self.assertEqual(linux_native.native_key_to_vk(XK.string_to_keysym("Super_L")), 0x5B)

    def test_media_keysyms_are_available(self):
        from Xlib import XK

        self.assertNotEqual(linux_native._keysym(0xAE), 0)
        self.assertEqual(linux_native.native_key_to_vk(XK.string_to_keysym("F1")), 0x70)


@unittest.skipUnless(sys.platform == "linux" and os.environ.get("DISPLAY"), "requires an X11 test display")
class LinuxX11IntegrationTests(unittest.TestCase):
    def setUp(self):
        from Xlib import X, Xatom, display

        self.connection = display.Display()
        self.root = self.connection.screen().root
        self.process = subprocess.Popen(["sleep", "30"])
        self.window = self.root.create_window(
            20, 30, 180, 120, 0, X.CopyFromParent, X.InputOutput, X.CopyFromParent,
            background_pixel=0x00ff0000,
            event_mask=X.ButtonPressMask | X.ButtonReleaseMask | X.KeyPressMask | X.KeyReleaseMask,
        )
        self.window.set_wm_name("Swift Click X11 test window")
        self.window.change_property(
            self.connection.intern_atom("_NET_WM_PID"), Xatom.CARDINAL, 32, [self.process.pid],
        )
        self.window.map()
        self.connection.sync()

    def tearDown(self):
        self.window.destroy()
        self.connection.sync()
        self.connection.close()
        self.process.terminate()
        self.process.wait(timeout=2)

    def test_discovers_windows_and_routes_keyboard_mouse_input(self):
        from Xlib import X

        windows = linux_native.NativeLinuxWindows().list()
        found = next(item for item in windows if item.handle == self.window.id)
        self.assertEqual(found.title, "Swift Click X11 test window")
        self.assertTrue(os.path.samefile(found.path, f"/proc/{self.process.pid}/exe"))
        self.assertEqual(found.identity()["title"], found.title)

        native = linux_native.NativeLinuxWindows()
        native.activate(self.window.id)
        self.assertTrue(native.exists(self.window.id))
        from swift_click.system.linux_capture import ensure_visible, grab
        ensure_visible(native, self.window.id, (20, 30, 180, 120))
        self.assertEqual(grab(30, 40, 1, 1), bytes((0, 0, 255, 255)))
        target = (30, 40)
        self.assertEqual(native.window_at(target).handle, self.window.id)
        self.assertTrue(native.point_visible(self.window.id, target))

        self.root.warp_pointer(*target)
        self.window.set_input_focus(X.RevertToParent, X.CurrentTime)
        self.connection.sync()
        linux_native.click(guard=lambda: self.assertTrue(
            native.point_visible(self.window.id, target)))
        linux_native.send_shortcut({"action": "key_shortcut", "modifiers": [], "key": 0x41})
        self.connection.sync()
        events = []
        while self.connection.pending_events():
            events.append(self.connection.next_event())
        self.assertIn(X.ButtonPress, [event.type for event in events])
        self.assertIn(X.ButtonRelease, [event.type for event in events])
        self.assertIn(X.KeyPress, [event.type for event in events])
        self.assertIn(X.KeyRelease, [event.type for event in events])

        linux_native.send_video_key("seek_back")
        self.connection.sync()
        events = []
        while self.connection.pending_events():
            events.append(self.connection.next_event())
        self.assertIn(X.KeyPress, [event.type for event in events])
        self.assertIn(X.KeyRelease, [event.type for event in events])
