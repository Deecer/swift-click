"""Settings → General: where screenshots and recordings go, and what they show."""
import copy
import sys

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QFileDialog, QFrame, QHBoxLayout, QMessageBox, QVBoxLayout

from swift_click.core.i18n import tr
from swift_click.system.screen_capture import (
    capture_folder,
    linux_recording_problem,
    ready_folder,
    replay_assigned,
)


def save_capture(owner, **changes):
    config = copy.deepcopy(owner.controller.config)
    config["capture"] = dict(config.get("capture", {}), **changes)
    owner.controller.save(config)
    card = getattr(owner, "capture_settings", None)
    if card is not None:
        card.load()


def pick_folder(parent, config):
    return QFileDialog.getExistingDirectory(parent, tr("Choose where to save screenshots and recordings"),
                                            str(capture_folder(config)))


def confirm_capture_folder(owner):
    """The first time a Capture action is assigned: ask where files go, then say where
    to change it, with a button to choose another folder at once."""
    config = owner.controller.config
    if config.get("capture", {}).get("folder_confirmed"):
        return
    chosen = pick_folder(owner, config)
    while True:
        changes = {"folder_confirmed": True}
        if chosen:
            changes["folder"] = chosen
        try:
            save_capture(owner, **changes)
        except (OSError, ValueError) as exc:
            owner.show_error(str(exc))
            return
        from swift_click.ui.controls import message_box
        folder = str(capture_folder(owner.controller.config))
        box = message_box(owner, "Screenshots and recordings",
                          tr("They will be saved in:") + "\n" + folder + "\n\n"
                          + tr("You can change this folder at any time in Settings → General → "
                               "Screenshots and recordings."))
        again = box.addButton(tr("Choose another folder"), QMessageBox.ButtonRole.ActionRole)
        box.exec()
        if box.clickedButton() is not again:
            return
        chosen = pick_folder(owner, owner.controller.config)
        if not chosen:
            return


class CaptureSettings(QFrame):
    def __init__(self, owner):
        from swift_click.ui.controls import ChoiceGroup
        from swift_click.ui.desktop import label, push
        super().__init__()
        self.owner = owner
        self.setObjectName("card")
        box = QVBoxLayout(self)
        box.setContentsMargins(26, 20, 26, 20)
        box.setSpacing(10)
        box.addWidget(label("Screenshots and recordings", size=18))
        box.addWidget(label("Assign Screenshot, Start / stop recording or Save last 30 seconds "
                            "to a button, in the Capture actions.", "muted"))
        box.addWidget(label("Save to", size=16))
        self.folder = label("", None)
        self.folder.setProperty("i18nUserText", True)
        self.folder.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        box.addWidget(self.folder)
        row = QHBoxLayout()
        row.setSpacing(10)
        row.addWidget(push("Change folder", self.choose_folder))
        row.addWidget(push("Open folder", self.open_folder))
        self.reset = push("Default folder", self.default_folder)
        row.addWidget(self.reset)
        row.addStretch()
        box.addLayout(row)
        box.addWidget(label("What to capture", size=16))
        self.source = ChoiceGroup(translate=True)
        self.source.setAccessibleName("What to capture")
        self.source.addItem("MyWhoosh window", "mywhoosh")
        self.source.addItem("Entire screen", "screen")
        self.source.currentIndexChanged.connect(self.choose_source)
        box.addWidget(self.source)
        if sys.platform == "linux":
            capture_help = ("Linux window screenshots and MyWhoosh vision require an unobscured X11/XWayland window. "
                            "Recording and replay capture the selected display, not an individual window; "
                            "choose Entire screen. Native Wayland display capture uses the desktop ScreenCast "
                            "portal and PipeWire; approve sharing and select a display in the desktop chooser. "
                            "Native Wayland windows cannot be controlled.")
            self.recording_problem = linux_recording_problem()
            if self.recording_problem:
                capture_help += "\nRecording and replay are unavailable: " + self.recording_problem
        else:
            capture_help = ("The MyWhoosh window is recorded even behind other windows. "
                            "A red REC badge shows while recording; it does not appear in the video.")
        box.addWidget(label(capture_help, "muted"))
        self.replay = label("", "muted")
        self.replay_source = None
        box.addWidget(self.replay)
        # Try the settings without a controller: same actions as the buttons.
        trials = QHBoxLayout()
        trials.setSpacing(10)
        self.shot = push("Take a screenshot", lambda: owner.launch(self.trial("capture_screenshot")))
        self.record = push("Start recording", lambda: owner.launch(self.trial("capture_record")))
        if sys.platform == "linux":
            self.record.setEnabled(not self.recording_problem)
        trials.addWidget(self.shot)
        trials.addWidget(self.record)
        trials.addStretch()
        box.addLayout(trials)
        self.result = label("", "muted")
        self.result.hide()
        box.addWidget(self.result)
        self.load()

    def settings(self):
        return self.owner.controller.config.get("capture", {})

    def load(self):
        config = self.owner.controller.config
        self.folder.setText(str(capture_folder(config)))
        self.reset.setVisible(bool(self.settings().get("folder")))
        blocked = self.source.blockSignals(True)
        self.source.setCurrentIndex(max(0, self.source.findData(self.settings().get("source", "mywhoosh"))))
        self.source.blockSignals(blocked)
        self.refresh()

    async def trial(self, action):
        text = await self.owner.capture.run(action, self.owner.controller.config)
        self.result.setText(text)
        self.result.show()
        self.owner.message(text)

    def refresh(self):
        config = self.owner.controller.config
        capture = getattr(self.owner, "capture", None)
        recording = capture is not None and capture.recording_since is not None
        wanted = "Stop recording" if recording else "Start recording"
        if self.record.property("i18nSource_text") != wanted:
            self.record.setText(wanted)
        if not replay_assigned(config):
            text = "Last 30 seconds: assign Save last 30 seconds to a button to keep them, at 720p (about 120 MB of memory)."
        elif capture is not None and capture.replay_status:
            text = "Last 30 seconds: " + capture.replay_status
        else:
            text = "Last 30 seconds: kept while the controller session runs."
        # English source text; the window translates it on its next refresh.
        if text != self.replay_source:
            self.replay_source = text
            self.replay.setText(tr(text))

    def save(self, **changes):
        try:
            save_capture(self.owner, **changes)
        except (OSError, ValueError) as exc:
            self.owner.show_error(str(exc))
        self.load()

    def choose_folder(self):
        chosen = pick_folder(self.window(), self.owner.controller.config)
        if chosen:
            self.save(folder=chosen, folder_confirmed=True)

    def default_folder(self):
        self.save(folder="")

    def open_folder(self):
        try:
            folder = ready_folder(self.owner.controller.config)
        except RuntimeError as exc:
            self.owner.show_error(str(exc))
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    def choose_source(self, index):
        value = self.source.itemData(index) if index >= 0 else None
        if value and value != self.settings().get("source"):
            self.save(source=value)
