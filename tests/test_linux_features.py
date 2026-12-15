import asyncio
import builtins
import copy
import os
import tempfile
import unittest
from pathlib import Path
import threading
from configparser import ConfigParser
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from swift_click.system import app_launcher, browser_tabs, linux_capture


class LinuxApplicationTests(unittest.TestCase):
    def test_mywhoosh_discovery_uses_the_xdg_desktop_entry(self):
        class Entry(ConfigParser):
            def read(self, *_args, **_kwargs):
                self.add_section("Desktop Entry")
                self.set("Desktop Entry", "Name", "MyWhoosh")
                self.set("Desktop Entry", "Type", "Application")

        user_apps = Path("/home/user/.local/share/applications")

        def entries(directory, _pattern):
            return [user_apps / "mywhoosh.desktop"] if directory == user_apps else []

        with patch.object(app_launcher.sys, "platform", "linux"), \
                patch.dict(os.environ, {
                    "XDG_DATA_HOME": "/home/user/.local/share",
                    "XDG_DATA_DIRS": "/usr/local/share:/usr/share",
                }), \
                patch("configparser.ConfigParser", Entry), \
                patch.object(Path, "is_dir", return_value=True), \
                patch.object(Path, "rglob", entries):
            self.assertEqual(app_launcher.discover(), str(user_apps / "mywhoosh.desktop"))

    @patch("swift_click.system.app_launcher.subprocess.Popen")
    @patch("swift_click.system.app_launcher.shutil.which", return_value="/usr/bin/gio")
    @patch("swift_click.system.app_launcher.discover", return_value="/home/user/.local/share/applications/mywhoosh.desktop")
    def test_mywhoosh_uses_the_desktop_application_launcher(self, _discover, _which, popen):
        with patch.object(app_launcher.sys, "platform", "linux"):
            app_launcher.launch()
        popen.assert_called_once_with([
            "/usr/bin/gio", "launch", "/home/user/.local/share/applications/mywhoosh.desktop",
        ])

    @patch("swift_click.system.app_launcher.subprocess.Popen")
    def test_saved_linux_application_launches_its_selected_executable(self, popen):
        with patch.object(app_launcher.sys, "platform", "linux"), \
                patch.object(Path, "is_file", return_value=True), \
                patch("swift_click.system.app_launcher.os.access", return_value=True):
            app_launcher.launch_target({"path": "/usr/bin/vlc", "kind": "application"})
        popen.assert_called_once_with(["/usr/bin/vlc"], cwd="/usr/bin")

    def test_linux_website_launch_uses_selected_browser_and_validated_url(self):
        with patch.object(app_launcher.sys, "platform", "linux"), \
                patch.object(Path, "is_file", return_value=True), \
                patch("swift_click.system.app_launcher.os.access", return_value=True), \
                patch("swift_click.system.app_launcher.subprocess.Popen") as popen:
            app_launcher.launch_target({
                "path": "/usr/bin/firefox", "kind": "website", "url": "https://example.com/watch",
            })
        popen.assert_called_once_with(
            ["/usr/bin/firefox", "https://example.com/watch"], cwd="/usr/bin",
        )


class LinuxBrowserTabTests(unittest.TestCase):
    def test_tab_enumeration_cycles_and_restores_the_original_selection(self):
        titles = ["Current", "Second", "Third"]
        current = [0]
        native = Mock()
        native.describe.side_effect = lambda _handle: SimpleNamespace(title=titles[current[0]])

        def move(binding):
            current[0] = (current[0] + (-1 if "shift" in binding["modifiers"] else 1)) % len(titles)

        with patch.object(browser_tabs.sys, "platform", "linux"), \
                patch("swift_click.system.linux_native.NativeLinuxWindows", return_value=native), \
                patch("swift_click.system.linux_native.send_shortcut", side_effect=move), \
                patch("swift_click.system.browser_tabs.time.sleep"):
            tabs = browser_tabs.request("list", 10)["tabs"]
        self.assertEqual([tab["title"] for tab in tabs], titles)
        self.assertEqual(current[0], 0)

    def test_xwayland_tabs_are_listed_and_selected_by_visible_title(self):
        tabs = [
            {"title": "Ride video - YouTube", "url": "", "token": {"index": 0, "title": "Ride video - YouTube"}},
            {"title": "Training playlist - YouTube", "url": "", "token": {"index": 1, "title": "Training playlist - YouTube"}},
        ]
        with patch.object(browser_tabs.sys, "platform", "linux"), \
                patch.object(browser_tabs, "_linux_tab_list", return_value=tabs), \
                patch.object(browser_tabs, "_linux_select") as select:
            self.assertEqual(browser_tabs.request("list", 10)["tabs"], tabs)
            self.assertEqual(browser_tabs.request("select", 10, "Training playlist")["tabs"], tabs)
        select.assert_called_once_with(10, 1, None)

    def test_linux_website_configuration_allows_opening_but_not_tab_control(self):
        from swift_click.core.settings import DEFAULT, validate

        config = copy.deepcopy(DEFAULT)
        config["windows"]["video"] = {
            "path": "/usr/bin/firefox", "title": "Browser", "name": "Website",
            "kind": "website", "url": "https://example.com/",
        }
        with patch.object(browser_tabs.sys, "platform", "linux"), \
                patch.object(browser_tabs, "_linux_tab_list", return_value=[
                    {"title": "Example page", "url": "", "token": {"index": 0, "title": "Example page"}},
                ]):
            self.assertEqual(validate(config)["windows"]["video"]["url"], "https://example.com/")
            self.assertEqual(browser_tabs.request("list", 10)["tabs"][0]["title"], "Example page")

    def test_linux_site_lookup_and_cached_token_selection_use_titles(self):
        tab = {"title": "Watch - YouTube", "url": "", "token": {"index": 0, "title": "Watch - YouTube"}}
        with patch.object(browser_tabs.sys, "platform", "linux"), \
                patch.object(browser_tabs, "_linux_tab_list", return_value=[tab]), \
                patch("swift_click.core.destinations.site_named", return_value=True), \
                patch.object(browser_tabs, "_linux_select") as select:
            self.assertEqual(browser_tabs.request("site", 10, "https://youtube.com")["matches"], [tab])
            self.assertEqual(browser_tabs.request("site", 10, "https://youtube.com", token=tab["token"])["matches"], [tab])
        select.assert_called_once_with(10, 0, None)

    def test_open_website_uses_the_named_browser_without_claiming_tab_verification(self):
        from swift_click.system.window_actions import Window, WindowActions

        native = Mock()
        window = Window(42, "/usr/bin/firefox", "Firefox")
        native.list.return_value = [window]
        service = WindowActions(native)
        config = {"windows": {"video": {
            "path": window.path, "title": window.title, "kind": "website",
            "url": "https://example.com/",
        }}}
        with patch("swift_click.system.window_actions.sys.platform", "linux"), \
                patch("swift_click.system.app_launcher.launch_target") as launch:
            opened = service.open_target("video", config, threading.Event())
        self.assertEqual(opened, window)
        launch.assert_called_once_with(config["windows"]["video"])


class LinuxVisiblePixelTests(unittest.TestCase):
    def test_xwayland_window_pixels_are_available_in_wayland_sessions(self):
        with patch.object(linux_capture.sys, "platform", "linux"), \
                patch.dict(os.environ, {"DISPLAY": ":1", "XDG_SESSION_TYPE": "wayland"}):
            linux_capture._require_x11_capture()

    def test_native_wayland_without_xwayland_cannot_supply_window_pixels(self):
        with patch.object(linux_capture.sys, "platform", "linux"), \
                patch.dict(os.environ, {"XDG_SESSION_TYPE": "wayland"}, clear=True):
            with self.assertRaisesRegex(RuntimeError, "XWayland"):
                linux_capture._require_x11_capture()

    def test_wayland_is_detected_even_without_the_session_type_variable(self):
        with patch.dict(os.environ, {"WAYLAND_DISPLAY": "wayland-0"}, clear=True):
            self.assertTrue(linux_capture.wayland_session())

    def test_window_pixel_reads_require_the_whole_game_area_to_be_uncovered(self):
        windows = [(42, (0, 0, 100, 100))]
        self.assertTrue(linux_capture._uncovered(42, (0, 0, 100, 100), windows))
        windows.append((7, (1, 1, 1, 1)))
        self.assertFalse(linux_capture._uncovered(42, (0, 0, 100, 100), windows))
        self.assertFalse(linux_capture._uncovered(42, (0, 0, 100, 100), []))

    def test_minimized_windows_are_rejected_before_pixel_reads(self):
        window = Mock()
        window.minimized.return_value = True
        with patch("swift_click.system.linux_capture._require_x11_capture"):
            with self.assertRaisesRegex(RuntimeError, "minimized"):
                linux_capture.ensure_visible(window, 42, (0, 0, 100, 100))
        window.minimized.assert_called_once_with(42)


class LinuxCaptureCapabilityTests(unittest.IsolatedAsyncioTestCase):
    async def test_missing_h264_gates_recording_and_replay(self):
        from swift_click.system.screen_capture import CaptureService

        service = CaptureService(Mock())
        service.replay_wanted = True
        service.resolve = AsyncMock()
        problem = "Linux recording/replay requires Qt Multimedia with MP4/H.264 support."
        try:
            with patch("swift_click.system.screen_capture.sys.platform", "linux"), \
                    patch("swift_click.system.screen_capture.linux_recording_problem", return_value=problem):
                with self.assertRaisesRegex(RuntimeError, "MP4/H.264"):
                    await service.toggle_recording({})
                await service.start_replay({})
            service.resolve.assert_not_awaited()
            self.assertEqual(service.replay_status, problem)
        finally:
            service.pool.shutdown()

    async def test_portal_screen_capture_waits_for_a_frame_then_releases_temporary_sink(self):
        from swift_click.system.screen_capture import CaptureService, Source

        service = CaptureService(Mock())
        pipeline = Mock(sink=None, recorder=None)
        frame = Mock()
        image = Mock()
        image.isNull.return_value = False
        service.use_pipeline = Mock(return_value=pipeline)
        service.attach_replay = Mock()
        service.first_frame = AsyncMock(return_value=frame)
        service.detach_replay = Mock()
        service.release = Mock()
        try:
            with patch("swift_click.system.screen_capture.frame_image", return_value=image):
                result = await service.portal_screen_image(Source((0, 0, 20, 20)))
            self.assertIs(result, image)
            service.attach_replay.assert_called_once_with(pipeline)
            service.first_frame.assert_awaited_once_with(pipeline)
            service.detach_replay.assert_called_once()
            service.release.assert_called_once()
        finally:
            service.pool.shutdown()

    async def test_native_wayland_screenshot_uses_the_portal_capture_pipeline(self):
        from PySide6.QtGui import QImage
        from swift_click.system.screen_capture import CaptureService, Source

        with tempfile.TemporaryDirectory() as folder:
            display = {"device": "wayland-screen", "left": 0, "top": 0, "width": 20, "height": 20}
            config = {"capture": {"source": "screen", "folder": folder}}
            service = CaptureService(Mock())
            service.locate = AsyncMock(return_value=("screen", None, display, [display]))
            service.resolve = AsyncMock(return_value=(Source((0, 0, 20, 20)), [display]))
            service.portal_screen_image = AsyncMock(return_value=QImage(2, 2, QImage.Format.Format_RGB32))
            service.flash = Mock()
            try:
                with patch("swift_click.system.screen_capture.sys.platform", "linux"), \
                        patch("swift_click.system.linux_capture.wayland_session", return_value=True):
                    result = await service.screenshot(config)
                service.portal_screen_image.assert_awaited_once()
                self.assertIn("Screenshot saved", result)
            finally:
                service.pool.shutdown()

    async def test_wayland_portal_permission_timeout_is_explained(self):
        from swift_click.system.screen_capture import CaptureService

        service = CaptureService(Mock())
        pipeline = Mock()
        pipeline.sink.videoFrameChanged.connect = Mock()
        pipeline.sink.videoFrameChanged.disconnect = Mock()
        try:
            with patch("swift_click.system.linux_capture.wayland_session", return_value=True), \
                    patch("asyncio.wait", return_value=(set(), set())):
                with self.assertRaisesRegex(RuntimeError, "Approve Swift Click"):
                    await service.first_frame(pipeline)
            pipeline.sink.videoFrameChanged.connect.assert_called_once()
            pipeline.sink.videoFrameChanged.disconnect.assert_called_once()
        finally:
            service.pool.shutdown()

    async def test_missing_qt_multimedia_runtime_is_reported_as_a_capture_error(self):
        from swift_click.system.screen_capture import configure, linux_recording_problem

        original_import = builtins.__import__

        def missing_multimedia(name, *args, **kwargs):
            if name == "PySide6.QtMultimedia":
                raise OSError("Qt multimedia backend missing")
            return original_import(name, *args, **kwargs)

        with patch("swift_click.system.screen_capture.sys.platform", "linux"), \
                patch("builtins.__import__", side_effect=missing_multimedia):
            with self.assertRaisesRegex(RuntimeError, "Qt Multimedia recording is unavailable"):
                configure(Mock(), Path("capture.mp4"), 30)
            self.assertIn("requires the Qt Multimedia runtime", linux_recording_problem())

    async def test_window_recording_is_not_silently_reported_as_window_only_capture(self):
        from swift_click.system.screen_capture import CaptureService

        service = CaptureService(Mock())
        service.locate = AsyncMock(return_value=("mywhoosh", (None, (0, 0, 100, 100)), {}, []))
        try:
            with patch("swift_click.system.screen_capture.sys.platform", "linux"):
                with self.assertRaisesRegex(RuntimeError, "captures displays, not individual windows"):
                    await service.resolve({"capture": {"source": "mywhoosh"}})
        finally:
            service.pool.shutdown()
