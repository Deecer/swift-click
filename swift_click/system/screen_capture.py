"""Screenshots, screen recordings and a replay of the last 30 seconds, without the Game Bar.

Qt Multimedia captures displays on Linux and Windows/macOS. On native Wayland, the
desktop ScreenCast portal supplies permission-gated display capture. QWindowCapture
follows the MyWhoosh window on Windows/macOS; QMediaRecorder writes H.264 MP4 with
the system's hardware encoder when there is one.
The replay keeps recent frames as JPEG in memory and encodes them only when asked.
Everything runs on the Qt thread (the asyncio loop), except JPEG work, done by a worker.
"""
import asyncio
import collections
import logging
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from swift_click.core.settings import action_id, role_ref

LOG = logging.getLogger("swift_click.capture")
REPLAY_SECONDS = 30
REPLAY_FPS = 30
# The replay is kept at 720p: about 120 MB of memory for 30 seconds.
REPLAY_SIZE = (1280, 720)
REPLAY_QUALITY = 82
RECORD_FPS = 30
KINDS = {"screenshot": "Screenshot", "recording": "Recording", "replay": "Replay"}
KEEPING = "Keeping the last 30 seconds"
NOT_STARTED = "Starts with the controller session"


def default_folder():
    from platformdirs import user_videos_path
    return user_videos_path() / "Swift Click"


def capture_folder(config):
    folder = config.get("capture", {}).get("folder", "")
    return Path(folder) if folder else default_folder()


def ready_folder(config):
    folder = capture_folder(config)
    try:
        folder.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise RuntimeError("Capture folder unavailable: choose another one in Settings → General") from exc
    return folder


def output_path(folder, kind, suffix, now=None):
    """A new file name: a capture never replaces an earlier one."""
    stamp = (now or datetime.now()).strftime("%Y-%m-%d %H-%M-%S")
    path = folder / f"Swift Click {KINDS[kind]} {stamp}{suffix}"
    index = 2
    while path.exists():
        path = folder / f"Swift Click {KINDS[kind]} {stamp} ({index}){suffix}"
        index += 1
    return path


def replay_assigned(config):
    """True when an enabled press saves the last 30 seconds: only then are frames kept."""
    enabled = config.get("enabled", {})
    return any(action_id(binding) == "capture_replay" and enabled.get(key, {}).get(kind, kind == "short")
               for key, gestures in config.get("buttons", {}).items() for kind, binding in gestures.items())


def linux_recording_problem():
    if sys.platform != "linux":
        return ""
    try:
        from PySide6.QtMultimedia import QMediaFormat
    except (ImportError, OSError):
        return "Linux recording/replay requires the Qt Multimedia runtime."
    try:
        media_format = QMediaFormat(QMediaFormat.FileFormat.MPEG4)
        formats = media_format.supportedFileFormats(QMediaFormat.ConversionMode.Encode)
        codecs = media_format.supportedVideoCodecs(QMediaFormat.ConversionMode.Encode)
    except (AttributeError, OSError, RuntimeError):
        return "Linux MP4/H.264 recording capability could not be queried."
    if (QMediaFormat.FileFormat.MPEG4 not in formats
            or QMediaFormat.VideoCodec.H264 not in codecs):
        return "Linux recording/replay requires Qt Multimedia with MP4/H.264 support."
    return ""


class ReplayBuffer:
    """Timestamped frames of the last seconds; each holds a future that yields JPEG bytes."""

    def __init__(self, seconds=REPLAY_SECONDS, fps=REPLAY_FPS):
        self.seconds = seconds
        self.interval = 1 / fps
        self.frames = collections.deque()

    def wants(self, now):
        # A little slack: a capture at exactly the frame rate must not drop every other frame.
        return not self.frames or now - self.frames[-1][0] >= self.interval * .8

    def add(self, now, frame):
        self.frames.append((now, frame))
        while self.frames and now - self.frames[0][0] > self.seconds + 1:
            self.frames.popleft()

    def snapshot(self, now):
        return [(at, frame) for at, frame in self.frames if now - at <= self.seconds]

    def span(self, now):
        kept = self.snapshot(now)
        return kept[-1][0] - kept[0][0] if len(kept) > 1 else 0.

    def clear(self):
        self.frames.clear()


@dataclass
class Source:
    """What to capture: a window (QCapturableWindow) or a display (QScreen), and where it is.

    rect is in the units of mouse_controls.screens(): physical pixels on Windows, points on macOS."""
    rect: tuple
    window: object = None
    screen: object = None
    key: tuple = ()


def logical_rect(rect, displays, screens):
    """Qt (logical) geometry of a physical rectangle, for the on-screen badge."""
    from PySide6.QtCore import QRect
    from PySide6.QtGui import QGuiApplication
    left, top, width, height = rect
    centre = (left + width // 2, top + height // 2)
    display = next((d for d in displays if d["left"] <= centre[0] < d["left"] + d["width"]
                    and d["top"] <= centre[1] < d["top"] + d["height"]), None)
    if sys.platform != "win32" or display is None:
        return QRect(left, top, width, height)
    screen = next((s for s in screens if s.name() == display["device"]), None) or QGuiApplication.primaryScreen()
    # Qt keeps each display's origin in physical pixels and scales sizes within it.
    ratio = screen.devicePixelRatio() or 1
    origin = screen.geometry().topLeft()
    return QRect(origin.x() + round((left - display["left"]) / ratio), origin.y() + round((top - display["top"]) / ratio),
                 round(width / ratio), round(height / ratio))


def frame_image(frame):
    """A CPU copy of a captured frame as a QImage (fast path for packed RGB formats)."""
    from PySide6.QtGui import QImage
    from PySide6.QtMultimedia import QVideoFrame, QVideoFrameFormat
    formats = {QVideoFrameFormat.PixelFormat.Format_BGRA8888: QImage.Format.Format_ARGB32,
               QVideoFrameFormat.PixelFormat.Format_BGRX8888: QImage.Format.Format_RGB32,
               QVideoFrameFormat.PixelFormat.Format_RGBA8888: QImage.Format.Format_RGBA8888,
               QVideoFrameFormat.PixelFormat.Format_RGBX8888: QImage.Format.Format_RGBX8888}
    target = formats.get(frame.pixelFormat())
    if target is not None:
        mapped = QVideoFrame(frame)
        if mapped.map(QVideoFrame.MapMode.ReadOnly):
            try:
                return QImage(mapped.bits(0), mapped.width(), mapped.height(), mapped.bytesPerLine(0), target).copy()
            finally:
                mapped.unmap()
    return frame.toImage()


def compress(image, size=REPLAY_SIZE, quality=REPLAY_QUALITY):
    """Scale into size, keep even dimensions for H.264, and encode as JPEG bytes."""
    from PySide6.QtCore import QBuffer, QIODevice, Qt
    if image.width() > size[0] or image.height() > size[1]:
        image = image.scaled(size[0], size[1], Qt.AspectRatioMode.KeepAspectRatio,
                             Qt.TransformationMode.SmoothTransformation)
    if image.width() % 2 or image.height() % 2:
        image = image.copy(0, 0, image.width() & ~1, image.height() & ~1)
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    if not image.save(buffer, "JPG", quality):
        raise RuntimeError("Replay frame could not be kept")
    return bytes(buffer.data())


def configure(recorder, path, fps):
    from PySide6.QtCore import QUrl
    try:
        from PySide6.QtMultimedia import QMediaFormat, QMediaRecorder
    except (ImportError, OSError) as exc:
        if sys.platform != "linux":
            raise
        raise RuntimeError("Qt Multimedia recording is unavailable; install the Linux Qt Multimedia runtime.") from exc
    if sys.platform == "linux":
        problem = linux_recording_problem()
        if problem:
            raise RuntimeError(problem)
    media = QMediaFormat(QMediaFormat.FileFormat.MPEG4)
    media.setVideoCodec(QMediaFormat.VideoCodec.H264)
    recorder.setMediaFormat(media)
    recorder.setQuality(QMediaRecorder.Quality.HighQuality)
    recorder.setVideoFrameRate(fps)
    recorder.setOutputLocation(QUrl.fromLocalFile(str(path)))


def watch_recorder(recorder, target_state, timeout):
    """Future resolved when the recorder reaches target_state, or failed on its first error."""
    loop = asyncio.get_running_loop()
    done = loop.create_future()

    def state(value):
        if value == target_state and not done.done():
            done.set_result(True)

    def failed(_error, text):
        if not done.done():
            done.set_exception(RuntimeError(text or "Recording failed"))

    recorder.recorderStateChanged.connect(state)
    recorder.errorOccurred.connect(failed)

    async def wait():
        try:
            return await asyncio.wait_for(asyncio.shield(done), timeout)
        finally:
            for signal, slot in ((recorder.recorderStateChanged, state), (recorder.errorOccurred, failed)):
                try:
                    signal.disconnect(slot)
                except (RuntimeError, TypeError):
                    pass
    return wait()


class Pipeline:
    """One capture session; the recording and the replay share it when both run."""

    def __init__(self, source, on_error):
        try:
            from PySide6.QtMultimedia import QMediaCaptureSession, QScreenCapture, QWindowCapture
        except (ImportError, OSError) as exc:
            if sys.platform != "linux":
                raise
            raise RuntimeError(
                "Linux screen capture requires the Qt Multimedia runtime; native Wayland also requires its ScreenCast portal."
            ) from exc
        self.source = source
        self.session = QMediaCaptureSession()
        if source.window is not None:
            self.capture = QWindowCapture()
            self.capture.setWindow(source.window)
            self.session.setWindowCapture(self.capture)
        else:
            self.capture = QScreenCapture()
            self.capture.setScreen(source.screen)
            self.session.setScreenCapture(self.capture)
        if hasattr(self.capture, "setMaximumFrameRate"):
            self.capture.setMaximumFrameRate(RECORD_FPS)
        self.capture.errorOccurred.connect(lambda _error, text: on_error(self, text))
        self.sink = None
        self.recorder = None
        self.capture.start()

    def idle(self):
        return self.sink is None and self.recorder is None

    def close(self):
        self.capture.stop()
        self.session.setVideoSink(None)
        self.session.setRecorder(None)


class ReplayEncoder:
    """Encode kept JPEG frames to MP4 through QVideoFrameInput, faster than real time."""

    def __init__(self, frames, path):
        try:
            from PySide6.QtMultimedia import QMediaCaptureSession, QMediaRecorder, QVideoFrameInput
        except (ImportError, OSError) as exc:
            if sys.platform != "linux":
                raise
            raise RuntimeError("Qt Multimedia replay encoding is unavailable in this Linux installation.") from exc
        self.frames = frames
        self.index = 0
        self.input = QVideoFrameInput()
        self.session = QMediaCaptureSession()
        self.session.setVideoFrameInput(self.input)
        self.recorder = QMediaRecorder()
        self.session.setRecorder(self.recorder)
        configure(self.recorder, path, REPLAY_FPS)
        self.stopping = False
        self.input.readyToSendVideoFrame.connect(self.feed)

    def feed(self):
        from PySide6.QtCore import QTimer
        from PySide6.QtGui import QImage
        from PySide6.QtMultimedia import QMediaRecorder, QVideoFrame
        if self.stopping or self.recorder.recorderState() != QMediaRecorder.RecorderState.RecordingState:
            return
        base = self.frames[0][0]
        # A few frames per turn keep the event loop (and the controller) responsive.
        for _ in range(4):
            if self.index >= len(self.frames):
                self.stopping = True
                self.recorder.stop()
                return
            at, data = self.frames[self.index]
            following = self.frames[self.index + 1][0] if self.index + 1 < len(self.frames) else at + 1 / REPLAY_FPS
            frame = QVideoFrame(QImage.fromData(data, "JPG"))
            frame.setStartTime(round((at - base) * 1e6))
            frame.setEndTime(round((following - base) * 1e6))
            if not self.input.sendVideoFrame(frame):
                return  # readyToSendVideoFrame calls feed again.
            self.index += 1
        QTimer.singleShot(0, self.feed)

    async def run(self):
        from PySide6.QtMultimedia import QMediaRecorder
        from PySide6.QtCore import QTimer
        started = watch_recorder(self.recorder, QMediaRecorder.RecorderState.RecordingState, 10)
        self.recorder.record()
        await started
        stopped = watch_recorder(self.recorder, QMediaRecorder.RecorderState.StoppedState, 120)
        QTimer.singleShot(0, self.feed)
        await stopped
        self.session.setRecorder(None)


class CaptureService:
    """Screenshot, start / stop recording and save the last 30 seconds, for controller buttons."""

    def __init__(self, windows, badge=None, on_change=None):
        self.windows = windows
        self.badge = badge
        self.on_change = on_change or (lambda: None)
        self.lock = asyncio.Lock()
        self.pipeline = None
        self.recorder = None
        self.recording_path = None
        self.recording_since = None
        self.recording_badge = None
        self.replay = ReplayBuffer()
        self.replay_wanted = False
        self.replay_starting = False
        self.replay_retry_at = 0.
        self.replay_status = ""
        self.source_setting = None
        self.latest = None
        self.capture_problem = ""
        self.capture_failure_waiter = None
        self.pool = ThreadPoolExecutor(1, thread_name_prefix="capture")

    # Where -----------------------------------------------------------------------

    def find_game(self, config):
        """(window, rect) of MyWhoosh, or None. Runs on a worker thread."""
        from swift_click.core.destinations import protected_game
        native = self.windows.native
        try:
            window = self.windows.target(role_ref(config, "mywhoosh"), config)
        except Exception:
            window = next((found for found in native.list() if protected_game({"path": found.path})), None)
        if window is None:
            return None
        try:
            rect = native.client_rect(window.handle)
        except RuntimeError:
            return None
        if rect[2] <= 0 or rect[3] <= 0:
            raise RuntimeError("MyWhoosh is minimized: show it to capture it")
        return window, tuple(rect)

    @staticmethod
    def displays():
        from swift_click.system import mouse_controls
        return mouse_controls.screens()

    def display_rect(self, displays, rect=None):
        """The display that shows rect (MyWhoosh), else the main display."""
        if rect is not None:
            x, y = rect[0] + rect[2] // 2, rect[1] + rect[3] // 2
            for display in displays:
                if display["left"] <= x < display["left"] + display["width"] and display["top"] <= y < display["top"] + display["height"]:
                    return display
        main = [d for d in displays if d["left"] == 0 and d["top"] == 0]
        if not (main or displays):
            raise RuntimeError("No display available")
        return (main or displays)[0]

    async def locate(self, config):
        """(setting, game, display, displays): what the capture settings point at now."""
        setting = config.get("capture", {}).get("source", "mywhoosh")
        game = await asyncio.to_thread(self.find_game, config)
        if setting == "mywhoosh" and game is None:
            raise RuntimeError("MyWhoosh is not open. Start it, or capture the entire screen (Settings → General).")
        displays = await asyncio.to_thread(self.displays)
        display = self.display_rect(displays, game[1] if game else None)
        return setting, game, display, displays

    async def resolve(self, config):
        from PySide6.QtGui import QGuiApplication
        from PySide6.QtCore import QPoint
        setting, game, display, displays = await self.locate(config)
        if sys.platform == "linux":
            if setting == "mywhoosh":
                raise RuntimeError("Linux recording captures displays, not individual windows. Choose Entire screen in Settings → General.")
            rect = (display["left"], display["top"], display["width"], display["height"])
            screens = QGuiApplication.screens()
            screen = (next((s for s in screens if s.name() == display["device"]), None)
                      or QGuiApplication.screenAt(QPoint(rect[0] + rect[2] // 2, rect[1] + rect[3] // 2))
                      or QGuiApplication.primaryScreen())
            return Source(rect, screen=screen, key=("screen", screen.name())), displays
        from PySide6.QtMultimedia import QWindowCapture
        if setting == "mywhoosh":
            window, rect = game
            # Qt names capturable windows by their title only: an exact title is required,
            # so a browser tab that mentions MyWhoosh is never recorded instead.
            matches = [found for found in QWindowCapture.capturableWindows() if found.description() == window.title]
            if matches:
                return Source(rect, window=matches[0], key=("window", window.handle)), displays
        rect = (display["left"], display["top"], display["width"], display["height"])
        screens = QGuiApplication.screens()
        screen = (next((s for s in screens if s.name() == display["device"]), None)
                  or QGuiApplication.screenAt(QPoint(rect[0] + rect[2] // 2, rect[1] + rect[3] // 2))
                  or QGuiApplication.primaryScreen())
        return Source(rect, screen=screen, key=("screen", screen.name())), displays

    def badge_rect(self, rect, displays):
        from PySide6.QtGui import QGuiApplication
        return logical_rect(rect, displays, QGuiApplication.screens())

    # Pipeline --------------------------------------------------------------------

    def use_pipeline(self, source):
        if self.pipeline is not None and self.pipeline.source.key != source.key:
            if self.pipeline.recorder is not None:
                return self.pipeline
            self.detach_replay()
            self.close_pipeline()
        if self.pipeline is None:
            try:
                pipeline = Pipeline(source, self.capture_failed)
            except RuntimeError:
                raise
            except Exception as exc:
                if sys.platform != "linux":
                    raise
                raise RuntimeError("Qt Multimedia could not initialize Linux display capture.") from exc
            self.capture_problem = ""
            if not pipeline.capture.isActive():
                if sys.platform == "linux":
                    from swift_click.system.linux_capture import wayland_session
                    if wayland_session():
                        self.pipeline = pipeline
                        return pipeline
                # Windows refuses at once to capture a minimized window or one on another desktop.
                problem = pipeline.capture.errorString()
                pipeline.close()
                if source.window is not None and "cloaked" in problem.casefold():
                    raise RuntimeError("MyWhoosh is hidden (minimized or on another desktop): show it to capture it")
                raise RuntimeError("Capture unavailable" + (" · " + problem if problem else ""))
            self.pipeline = pipeline
        return self.pipeline

    async def portal_screen_image(self, source):
        """Capture a Wayland display through Qt's permission-gated ScreenCast portal."""
        pipeline = self.use_pipeline(source)
        temporary_sink = pipeline.sink is None
        if temporary_sink:
            self.attach_replay(pipeline)
        try:
            frame = await self.first_frame(pipeline)
            image = frame_image(frame)
            if image.isNull():
                raise RuntimeError("The desktop screen-sharing portal returned an empty frame.")
            return image
        finally:
            if temporary_sink:
                self.detach_replay()
                self.release()

    async def first_frame(self, pipeline, timeout=30):
        sink = pipeline.sink
        if sink is None:
            raise RuntimeError("The desktop screen-sharing capture has no video sink.")
        if self.latest is not None and self.latest.isValid():
            return self.latest
        if self.capture_problem:
            raise self.screen_capture_error(self.capture_problem)
        loop = asyncio.get_running_loop()
        received, failed = loop.create_future(), loop.create_future()
        self.capture_failure_waiter = failed

        def capture_frame(frame):
            if frame.isValid() and not received.done():
                received.set_result(frame)

        sink.videoFrameChanged.connect(capture_frame)
        try:
            if self.capture_problem:
                raise self.screen_capture_error(self.capture_problem)
            done, _ = await asyncio.wait(
                (received, failed), timeout=timeout, return_when=asyncio.FIRST_COMPLETED,
            )
            if received in done:
                return received.result()
            if failed in done:
                raise self.screen_capture_error(failed.result())
            from swift_click.system.linux_capture import wayland_session
            if wayland_session():
                raise RuntimeError(
                    "Screen capture was not authorized or returned no frames. Approve Swift Click in the desktop screen-sharing prompt."
                )
            raise RuntimeError("The display did not provide a video frame.")
        finally:
            self.capture_failure_waiter = None
            for pending in (received, failed):
                if not pending.done():
                    pending.cancel()
            sink.videoFrameChanged.disconnect(capture_frame)

    @staticmethod
    def screen_capture_error(text):
        from swift_click.system.linux_capture import wayland_session
        if wayland_session():
            return RuntimeError(
                "The desktop screen-sharing request failed or was denied. Approve Swift Click in the screen-sharing prompt."
                + (f" ({text})" if text else "")
            )
        return RuntimeError("Display capture failed" + (f": {text}" if text else ""))

    def close_pipeline(self):
        if self.pipeline is not None:
            self.pipeline.close()
            self.pipeline = None

    def release(self):
        if self.pipeline is not None and self.pipeline.idle():
            self.close_pipeline()

    def capture_failed(self, pipeline, text):
        if pipeline is not self.pipeline:
            return
        LOG.warning("Capture stopped: %s", text)
        self.capture_problem = text or "Screen capture stopped"
        if self.capture_failure_waiter is not None and not self.capture_failure_waiter.done():
            self.capture_failure_waiter.set_result(self.capture_problem)
        self.detach_replay()
        if self.recorder is not None:
            asyncio.ensure_future(self.stop_recording(reason="Capture interrupted"))
        else:
            self.close_pipeline()
        self.replay_retry_at = time.monotonic() + 5

    # Screenshot ------------------------------------------------------------------

    async def screenshot(self, config):
        from PySide6.QtGui import QImage
        folder = ready_folder(config)
        setting, game, display, displays = await self.locate(config)
        rect = game[1] if setting == "mywhoosh" else (display["left"], display["top"], display["width"], display["height"])
        path = output_path(folder, "screenshot", ".png")
        live = self.latest if (self.pipeline is not None and self.pipeline.sink is not None
                               and self.pipeline.source.window is not None and setting == "mywhoosh") else None
        image = frame_image(live) if live is not None and live.isValid() else None
        if sys.platform == "linux" and setting == "screen" and image is None:
            from swift_click.system.linux_capture import wayland_session
            if wayland_session():
                source, _ = await self.resolve(config)
                image = await self.portal_screen_image(source)
            else:
                from PySide6.QtGui import QGuiApplication
                screen = next((s for s in QGuiApplication.screens()
                               if s.name() == display["device"]), None)
                if screen is None:
                    raise RuntimeError("The selected display is unavailable")
                image = screen.grabWindow(0).toImage()
                if image.isNull():
                    raise RuntimeError("Linux could not capture the display")

        def shoot():
            picture = image
            if picture is None:
                if sys.platform == "linux":
                    from swift_click.system.linux_capture import ensure_visible
                    ensure_visible(self.windows.native, game[0].handle, rect)
                from swift_click.mywhoosh.junction_vision import grab
                left, top, width, height = rect
                data = grab(left, top, width, height)
                picture = QImage(data, width, height, width * 4, QImage.Format.Format_RGB32).copy()
            if not picture.save(str(path), "PNG"):
                raise RuntimeError("The screenshot could not be saved")
        await asyncio.to_thread(shoot)
        self.flash("Screenshot saved", rect, displays)
        return "Screenshot saved · " + path.name

    # Recording -------------------------------------------------------------------

    async def toggle_recording(self, config):
        if self.recorder is not None:
            return await self.stop_recording()
        if sys.platform == "linux":
            problem = linux_recording_problem()
            if problem:
                raise RuntimeError(problem)
        try:
            from PySide6.QtMultimedia import QMediaRecorder
        except (ImportError, OSError) as exc:
            if sys.platform != "linux":
                raise
            raise RuntimeError("Qt Multimedia recording is unavailable; install the Linux Qt Multimedia runtime.") from exc
        folder = ready_folder(config)
        source, displays = await self.resolve(config)
        path = output_path(folder, "recording", ".mp4")
        recorder = QMediaRecorder()
        configure(recorder, path, RECORD_FPS)
        pipeline = self.use_pipeline(source)
        if sys.platform == "linux":
            from swift_click.system.linux_capture import wayland_session
            if wayland_session():
                temporary_sink = pipeline.sink is None
                if temporary_sink:
                    self.attach_replay(pipeline)
                try:
                    await self.first_frame(pipeline)
                except Exception:
                    if temporary_sink and not self.replay_wanted:
                        self.detach_replay()
                        self.release()
                    raise
                if temporary_sink and not self.replay_wanted:
                    self.detach_replay()
        pipeline.session.setRecorder(recorder)
        pipeline.recorder = recorder
        self.recorder, self.recording_path = recorder, path
        recorder.errorOccurred.connect(lambda _error, text: self.recording_failed(recorder, text))
        started = watch_recorder(recorder, QMediaRecorder.RecorderState.RecordingState, 10)
        recorder.record()
        try:
            await started
        except Exception:
            self.detach_recorder()
            raise
        self.recording_since = time.monotonic()
        self.recording_badge = self.badge_rect(pipeline.source.rect, displays)
        if self.badge is not None:
            self.badge.show_recording(self.recording_badge, self.recording_since)
        self.on_change()
        return "Recording started · entire display" if sys.platform == "linux" else "Recording started"

    def recording_failed(self, recorder, text):
        if recorder is self.recorder and self.recording_since is not None:
            LOG.warning("Recording failed: %s", text)
            asyncio.ensure_future(self.stop_recording(reason=text or "Recording failed"))

    def detach_recorder(self):
        if self.pipeline is not None and self.pipeline.recorder is not None:
            self.pipeline.session.setRecorder(None)
            self.pipeline.recorder = None
        self.recorder, self.recording_since = None, None
        if self.badge is not None:
            self.badge.hide_recording()
        self.release()
        self.on_change()

    async def stop_recording(self, reason=None):
        from PySide6.QtMultimedia import QMediaRecorder
        recorder, path = self.recorder, self.recording_path
        if recorder is None:
            return "Not recording"
        self.recording_since = None
        if recorder.recorderState() != QMediaRecorder.RecorderState.StoppedState:
            stopped = watch_recorder(recorder, QMediaRecorder.RecorderState.StoppedState, 20)
            recorder.stop()
            try:
                # The file is only complete once the recorder has stopped.
                await asyncio.shield(stopped)
            except Exception as exc:
                LOG.warning("Recording did not stop cleanly: %s", exc)
        self.detach_recorder()
        saved = path is not None and path.exists() and path.stat().st_size > 0
        message = ("Recording saved · " + path.name) if saved else "Recording could not be saved"
        if reason:
            message = reason + " · " + message
        if saved and self.badge is not None:
            self.badge.flash("Recording saved", self.recording_badge)
        return message

    def recording_seconds(self):
        return 0 if self.recording_since is None else time.monotonic() - self.recording_since

    # Replay ----------------------------------------------------------------------

    def maintain(self, config, session_running):
        """Keep frames only while a press can save them and the controller session runs."""
        wanted = bool(session_running) and replay_assigned(config)
        setting = config.get("capture", {}).get("source", "mywhoosh")
        if setting != self.source_setting:
            self.source_setting = setting
            if self.pipeline is not None and self.pipeline.sink is not None:
                self.detach_replay()
                self.release()
        self.replay_wanted = wanted
        if not wanted:
            if self.pipeline is not None and self.pipeline.sink is not None:
                self.detach_replay()
                self.release()
            self.replay_status = "" if not replay_assigned(config) else NOT_STARTED
            return
        if self.replay_status == NOT_STARTED:
            self.replay_status = ""
        if (self.pipeline is None or self.pipeline.sink is None) and not self.replay_starting \
                and time.monotonic() >= self.replay_retry_at:
            self.replay_starting = True
            asyncio.ensure_future(self.start_replay(config))

    async def start_replay(self, config):
        try:
            if sys.platform == "linux":
                problem = linux_recording_problem()
                if problem:
                    raise RuntimeError(problem)
            source, _ = await self.resolve(config)
            if not self.replay_wanted:
                return
            if self.pipeline is not None and self.pipeline.recorder is not None and self.pipeline.source.key != source.key:
                source = self.pipeline.source
            self.attach_replay(self.use_pipeline(source))
            self.replay_status = KEEPING
        except Exception as exc:
            self.replay_status = str(exc)
            self.replay_retry_at = time.monotonic() + 5
        finally:
            self.replay_starting = False
            self.on_change()

    def attach_replay(self, pipeline):
        from PySide6.QtMultimedia import QVideoSink
        if pipeline.sink is not None:
            return
        self.replay.clear()
        sink = QVideoSink()
        sink.videoFrameChanged.connect(self.frame)
        pipeline.session.setVideoSink(sink)
        pipeline.sink = sink

    def detach_replay(self):
        pipeline = self.pipeline
        if pipeline is not None and pipeline.sink is not None:
            pipeline.sink.videoFrameChanged.disconnect(self.frame)
            pipeline.session.setVideoSink(None)
            pipeline.sink = None
        self.replay.clear()
        self.latest = None

    def frame(self, frame):
        now = time.monotonic()
        self.latest = frame
        if not self.replay.wants(now) or not frame.isValid():
            return
        try:
            image = frame_image(frame)
        except Exception:
            return
        self.replay.add(now, self.pool.submit(compress, image))

    async def save_replay(self, config):
        if self.replay_starting or self.pipeline is None or self.pipeline.sink is None:
            # The reason it is not running (MyWhoosh closed, say) is the most useful answer.
            problem = self.replay_wanted and self.replay_status not in ("", KEEPING)
            raise RuntimeError(self.replay_status if problem
                               else "The last 30 seconds are kept while the controller session runs")
        now = time.monotonic()
        kept = self.replay.snapshot(now)
        if len(kept) < 2:
            raise RuntimeError("Nothing to save yet")
        folder = ready_folder(config)
        path = output_path(folder, "replay", ".mp4")
        rect = self.pipeline.source.rect
        frames = await asyncio.to_thread(lambda: [(at, future.result()) for at, future in kept])
        await ReplayEncoder(frames, path).run()
        if not path.exists():
            raise RuntimeError("The replay could not be saved")
        self.flash("Last 30 seconds saved", rect, self.displays())
        return "Replay saved · " + path.name

    # Actions ---------------------------------------------------------------------

    async def run(self, action, config):
        async with self.lock:
            if action == "capture_screenshot":
                return await self.screenshot(config)
            if action == "capture_record":
                return await self.toggle_recording(config)
            if action == "capture_replay":
                return await self.save_replay(config)
        raise ValueError("Unknown capture action")

    def flash(self, text, rect=None, displays=None):
        if self.badge is not None:
            self.badge.flash(text, self.badge_rect(rect, displays) if rect is not None and displays else None)

    async def shutdown(self):
        """Finish the open recording so its file is playable, then release everything."""
        if self.recorder is not None:
            await self.stop_recording()
        self.replay_wanted = False
        self.detach_replay()
        self.close_pipeline()
        self.pool.shutdown(wait=False, cancel_futures=True)
