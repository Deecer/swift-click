"""Capture actions: settings, file names, the replay buffer, dispatch and the desktop wiring."""
import asyncio
import copy
import os
import tempfile
import threading
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication

from swift_click.core.settings import ASSIGNABLE, CAPTURE_DEFAULTS, DEFAULT, REPEATABLE, validate
from swift_click.system.screen_capture import (
    ReplayBuffer,
    capture_folder,
    compress,
    output_path,
    replay_assigned,
)

CAPTURE_ACTIONS = ("capture_screenshot", "capture_record", "capture_replay")


class CaptureSettingsTests(unittest.TestCase):
    def test_defaults_and_old_configurations_gain_capture_settings(self):
        self.assertEqual(validate(copy.deepcopy(DEFAULT))["capture"], CAPTURE_DEFAULTS)
        old = copy.deepcopy(DEFAULT)
        del old["capture"]
        self.assertEqual(validate(old)["capture"], CAPTURE_DEFAULTS)
        partial = copy.deepcopy(DEFAULT)
        partial["capture"] = {"source": "screen"}
        self.assertEqual(validate(partial)["capture"], {"folder": "", "source": "screen", "folder_confirmed": False})

    def test_invalid_capture_settings_are_refused(self):
        for bad in ({"source": "camera"}, {"folder": 3}, {"folder": "x" * 2000}, {"folder": "a\0b"},
                    {"other": True}, {"folder_confirmed": 1}, "screen"):
            config = copy.deepcopy(DEFAULT)
            config["capture"] = bad
            with self.assertRaises(ValueError, msg=bad):
                validate(config)

    def test_capture_actions_are_presses_not_holds(self):
        for action in CAPTURE_ACTIONS:
            self.assertIn(action, ASSIGNABLE)
            self.assertNotIn(action, REPEATABLE)
            config = copy.deepcopy(DEFAULT)
            config["buttons"]["a"]["long"] = action
            self.assertEqual(validate(config)["buttons"]["a"]["long"], action)
            config["buttons"]["a"]["hold"] = action
            with self.assertRaises(ValueError):
                validate(config)

    def test_folder_defaults_to_videos(self):
        config = copy.deepcopy(DEFAULT)
        self.assertEqual(capture_folder(config).name, "Swift Click")
        config["capture"]["folder"] = "D:/Rides"
        self.assertEqual(capture_folder(config), Path("D:/Rides"))

    def test_file_names_are_dated_and_never_replace_a_capture(self):
        moment = datetime(2026, 12, 6, 9, 5, 7)
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            first = output_path(folder, "screenshot", ".png", moment)
            self.assertEqual(first.name, "Swift Click Screenshot 2026-12-06 09-05-07.png")
            first.write_bytes(b"x")
            self.assertEqual(output_path(folder, "screenshot", ".png", moment).name,
                             "Swift Click Screenshot 2026-12-06 09-05-07 (2).png")
            self.assertEqual(output_path(folder, "replay", ".mp4", moment).name,
                             "Swift Click Replay 2026-12-06 09-05-07.mp4")

    def test_replay_runs_only_for_an_enabled_assigned_press(self):
        config = copy.deepcopy(DEFAULT)
        self.assertFalse(replay_assigned(config))
        config["buttons"]["b"]["double"] = "capture_replay"
        self.assertFalse(replay_assigned(config))  # Double is off by default.
        config["enabled"]["b"]["double"] = True
        self.assertTrue(replay_assigned(config))


class ReplayBufferTests(unittest.TestCase):
    def test_frame_rate_and_window(self):
        buffer = ReplayBuffer(seconds=30, fps=30)
        self.assertTrue(buffer.wants(0))
        buffer.add(0, "first")
        self.assertFalse(buffer.wants(.01))
        self.assertTrue(buffer.wants(1 / 30))
        for index in range(1, 40 * 30):
            buffer.add(index / 30, index)
        now = (40 * 30 - 1) / 30
        kept = buffer.snapshot(now)
        self.assertAlmostEqual(kept[-1][0] - kept[0][0], 30, delta=.05)
        # One extra second stays in memory so a press never gets less than 30 seconds.
        self.assertLessEqual(now - buffer.frames[0][0], 31.01)
        self.assertAlmostEqual(buffer.span(now), 30, delta=.05)
        buffer.clear()
        self.assertEqual(buffer.snapshot(now), [])

    def test_frames_are_scaled_to_720p_with_even_sizes(self):
        from PySide6.QtGui import QImage
        QApplication.instance() or QApplication([])
        image = QImage(2561, 1441, QImage.Format.Format_RGB32)
        image.fill(0x336699)
        data = compress(image)
        decoded = QImage.fromData(data, "JPG")
        self.assertLessEqual(decoded.width(), 1280)
        self.assertLessEqual(decoded.height(), 720)
        self.assertEqual((decoded.width() % 2, decoded.height() % 2), (0, 0))
        small = QImage.fromData(compress(QImage(641, 361, QImage.Format.Format_RGB32)), "JPG")
        self.assertEqual((small.width(), small.height()), (640, 360))


class CaptureDispatchTests(unittest.IsolatedAsyncioTestCase):
    async def test_button_press_runs_the_capture_action(self):
        from swift_click.ble import controller as module
        from swift_click.mywhoosh.server import Shifter
        with tempfile.TemporaryDirectory() as folder, \
                mock.patch.object(module, "CONFIG", Path(folder) / "controller.json"):
            ctrl = module.Controller(Shifter())
            self.assertFalse(await ctrl.emit("a", "short", "capture_screenshot", threading.Event()))
            self.assertIn("Swift Click window", ctrl.last_command)
            ctrl.capture = mock.Mock()
            ctrl.capture.run = mock.AsyncMock(return_value="Screenshot saved · shot.png")
            self.assertTrue(await ctrl.emit("a", "short", "capture_screenshot", threading.Event()))
            ctrl.capture.run.assert_awaited_once_with("capture_screenshot", ctrl.config)
            self.assertIn("Screenshot saved · shot.png", ctrl.events[0])
            ctrl.capture.run = mock.AsyncMock(side_effect=RuntimeError("Nothing to save yet"))
            self.assertFalse(await ctrl.emit("a", "short", "capture_replay", threading.Event()))
            self.assertEqual(ctrl.last_command, "Nothing to save yet")
            self.assertTrue(ctrl.last_command_error)


class CaptureServiceTests(unittest.IsolatedAsyncioTestCase):
    async def test_missing_mywhoosh_is_explained_and_screen_needs_no_game(self):
        from swift_click.system.screen_capture import CaptureService
        service = CaptureService(mock.Mock())
        service.find_game = lambda config: None
        service.displays = staticmethod(lambda: [{"device": "B", "left": 1920, "top": 0, "width": 1920, "height": 1080},
                                                 {"device": "A", "left": 0, "top": 0, "width": 2560, "height": 1440}])
        config = copy.deepcopy(DEFAULT)
        with self.assertRaisesRegex(RuntimeError, "MyWhoosh is not open"):
            await service.locate(config)
        config["capture"]["source"] = "screen"
        setting, game, display, _ = await service.locate(config)
        self.assertEqual((setting, game, display["device"]), ("screen", None, "A"))
        # The display that shows MyWhoosh wins over the main one.
        service.find_game = lambda config: (object(), (2000, 100, 800, 600))
        self.assertEqual((await service.locate(config))[2]["device"], "B")
        service.pool.shutdown()

    async def test_replay_keeps_frames_only_while_the_session_runs(self):
        from swift_click.system.screen_capture import CaptureService
        service = CaptureService(mock.Mock())
        config = copy.deepcopy(DEFAULT)
        config["buttons"]["a"]["short"] = "capture_replay"
        with mock.patch.object(service, "start_replay", mock.AsyncMock()) as start:
            service.maintain(config, False)
            self.assertEqual(service.replay_status, "Starts with the controller session")
            start.assert_not_called()
            service.maintain(config, True)
            await asyncio.sleep(0)
            start.assert_awaited_once()
        with self.assertRaisesRegex(RuntimeError, "kept while the controller session runs"):
            service.replay_starting = False
            await service.save_replay(config)
        service.pool.shutdown()


class CaptureDesktopTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.env = mock.patch.dict(os.environ, {"SWIFT_CLICK_DATA_DIR": self.directory.name})
        self.env.start()
        self.config = mock.patch("swift_click.ble.controller.CONFIG", Path(self.directory.name) / "controller.json")
        self.config.start()
        from swift_click.app import MainWindow
        self.window = MainWindow(auto_start=False)

    def tearDown(self):
        self.window.timer.stop()
        self.window.closing = True
        if self.window.tray:
            self.window.tray.hide()
        self.window.capture.pool.shutdown()
        self.window.deleteLater()
        self.qt.processEvents()
        self.config.stop()
        self.env.stop()
        self.directory.cleanup()

    def test_capture_category_offers_three_actions(self):
        editor = self.window.editor
        self.assertIn("Capture", editor.category_buttons)
        editor.edit_action(self.window.bindings["a", "short"])
        editor.show_group("Capture")
        shown = [action for action, cell in editor.option_cells.items() if not cell.isHidden()]
        self.assertEqual(shown, list(CAPTURE_ACTIONS))
        editor.edit_action(self.window.bindings["a", "hold"])
        editor.show_actions()
        self.assertFalse(editor.category_buttons["Capture"].isEnabled())

    def test_settings_card_saves_folder_and_source(self):
        card = self.window.capture_settings
        target = os.path.join(self.directory.name, "Rides")
        with mock.patch("swift_click.ui.capture_settings.QFileDialog.getExistingDirectory", return_value=target):
            card.choose_folder()
        self.assertEqual(self.window.controller.config["capture"]["folder"], target)
        self.assertTrue(self.window.controller.config["capture"]["folder_confirmed"])
        self.assertEqual(card.folder.text(), target)
        self.assertFalse(card.reset.isHidden())
        card.source.choose(card.source.findData("screen"))
        self.assertEqual(self.window.controller.config["capture"]["source"], "screen")
        card.default_folder()
        self.assertEqual(self.window.controller.config["capture"]["folder"], "")
        self.assertTrue(card.reset.isHidden())

    def test_first_capture_action_asks_for_the_folder_once(self):
        from PySide6.QtWidgets import QMessageBox
        w = self.window
        first = os.path.join(self.directory.name, "First")
        second = os.path.join(self.directory.name, "Second")
        shown = []

        def answer(box):
            shown.append(box.informativeText())
            # First message: choose another folder; second: OK.
            buttons = [b for b in box.buttons() if box.buttonRole(b) == QMessageBox.ButtonRole.ActionRole]
            box.clickedButton = (lambda: buttons[0]) if len(shown) == 1 else (lambda: None)
            return 0
        with mock.patch("swift_click.ui.capture_settings.QFileDialog.getExistingDirectory",
                        side_effect=[first, second]) as picker, \
                mock.patch("swift_click.ui.capture_settings.QMessageBox.exec", answer):
            w.editor.edit_action(w.bindings["a", "short"])
            w.editor.commit("capture_screenshot")
            self.assertEqual(picker.call_count, 2)
        self.assertEqual(len(shown), 2)
        self.assertIn(first, shown[0])
        self.assertIn("Settings → General", shown[0])
        capture = w.controller.config["capture"]
        self.assertEqual((capture["folder"], capture["folder_confirmed"]), (second, True))
        self.assertEqual(w.controller.config["buttons"]["a"]["short"], "capture_screenshot")
        with mock.patch("swift_click.ui.capture_settings.QFileDialog.getExistingDirectory") as picker:
            w.editor.edit_action(w.bindings["b", "short"])
            w.editor.commit("capture_record")
            picker.assert_not_called()

    def test_recording_shows_the_stop_button_and_red_tray_dot(self):
        import time
        w = self.window
        self.assertTrue(w.recording_button.isHidden())
        w.capture.recording_since = time.monotonic() - 75
        w.capture_changed()
        self.assertFalse(w.recording_button.isHidden())
        self.assertIn("01:15", w.recording_button.text())
        w.capture.recording_since = None
        w.capture_changed()
        self.assertTrue(w.recording_button.isHidden())

    def test_linux_recording_trial_is_disabled_without_multimedia_h264(self):
        from swift_click.ui.capture_settings import CaptureSettings

        with mock.patch("swift_click.ui.capture_settings.sys.platform", "linux"), \
                mock.patch("swift_click.ui.capture_settings.linux_recording_problem",
                           return_value="Linux recording/replay requires Qt Multimedia with MP4/H.264 support."):
            card = CaptureSettings(self.window)
        try:
            self.assertFalse(card.record.isEnabled())
        finally:
            card.deleteLater()


class BadgeTests(unittest.TestCase):
    def test_elapsed_text(self):
        from swift_click.ui.capture_badge import elapsed_text
        self.assertEqual(elapsed_text(0), "00:00")
        self.assertEqual(elapsed_text(75.9), "01:15")
        self.assertEqual(elapsed_text(3725), "1:02:05")

    def test_badge_appears_while_recording_and_for_messages(self):
        import time
        from PySide6.QtCore import QRect
        QApplication.instance() or QApplication([])
        from swift_click.ui.capture_badge import CaptureBadge
        badge = CaptureBadge()
        area = QRect(100, 50, 800, 600)
        badge.show_recording(area, time.monotonic())
        self.assertTrue(badge.isVisible())
        self.assertTrue(badge.text().startswith("REC"))
        self.assertEqual(badge.geometry().right(), area.right() - 18)
        badge.hide_recording()
        self.assertFalse(badge.isVisible())
        badge.flash("Screenshot saved", area)
        self.assertEqual(badge.text(), "Screenshot saved")
        badge.message_until = 0
        badge.refresh()
        self.assertFalse(badge.isVisible())
        badge.deleteLater()


if __name__ == "__main__":
    unittest.main()
