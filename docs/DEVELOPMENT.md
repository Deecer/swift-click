# Developing Swift Click

Swift Click is free software under the [GNU General Public License v3.0](../LICENSE). This page is
for people who run it from source, change it or build the installers. The [README](../README.md#codebase)
maps the code; the [design notes](maintainers/design-notes.md) explain past behaviour decisions.

## Run from source

Windows, with Python 3.12, from the repository root:

    py -3.12 -m venv .venv
    .venv\Scripts\python -m pip install -r requirements\windows.lock.txt
    .venv\Scripts\python -m swift_click

macOS (Apple Silicon): create `.venv` with Python 3.12, install `requirements/macos.lock.txt`, then run
`.venv/bin/python -m swift_click`.

Linux is experimental. The Ubuntu 26.10 amd64 package can be built with
`./release/linux/build.sh` on an amd64 Linux host with Python 3.12 and `xvfb-run`.
For source runs, use Python 3.12 with BlueZ and a Bluetooth adapter. Desktop
window/input actions require an X11 display; Wayland sessions work through XWayland.
Native Wayland display capture needs Qt Multimedia, a ScreenCast portal, and PipeWire;
the desktop chooser requires user approval:

    python3.12 -m venv .venv
    .venv/bin/python -m pip install -r requirements/base.txt
    .venv/bin/python -m swift_click

Window management, keyboard/mouse input, media keys, launching saved applications,
visible-title browser-tab actions and MyWhoosh junction/ERG detection are implemented
for X11/XWayland windows. Browser tabs cannot be verified by URL, and duplicate titles
may be ambiguous. The controller connection and MyWhoosh network shifting are
platform-neutral. Window capture and MyWhoosh vision require visible X11/XWayland
content. Native Wayland windows cannot be enumerated or controlled. Screen capture
uses the Qt Multimedia/ScreenCast portal on Wayland; recording/replay additionally
requires an available MP4/H.264 encoder. The capture settings disable the recording
trial when that runtime capability is missing.

Options: `--connect` connects the controller and MyWhoosh at start, `--mouse` opens the mouse
positions page, `--panel` serves a status page on http://127.0.0.1:8765. The MyWhoosh link can also
run alone: `python -m swift_click.mywhoosh.server --help`.

Settings and logs go to the per-user folder (`%LOCALAPPDATA%\SwiftClick` on Windows). Set
`SWIFT_CLICK_DATA_DIR` to use a scratch folder instead of your own settings.

## Tests

    python -m unittest discover -s tests -t . -v

Set `QT_QPA_PLATFORM=offscreen` on a machine without a display. The tests need no controller, no
MyWhoosh and send no real input. GitHub Actions runs them on Windows and macOS on every push
(`.github/workflows/verify.yml`), together with a frozen build of each platform.

## Conventions

- **Imports** are absolute from the package: `from swift_click.core.settings import ...`. Tests patch
  full module paths, for example `patch("swift_click.ble.controller.CONFIG", ...)`.
- **Bundled files** live in `swift_click/resources` and are read with
  `swift_click.core.paths.resource(...)`; `version()` reads `VERSION`. The frozen app keeps the same
  layout, so no code depends on `__file__`. A new resource must also be listed in `DATAS` in
  `release/SwiftClick.spec` (a test checks that the payload check covers it).
- **User data** is written only under `config_dir()` / `log_dir()`, never next to the code.
- **Text** is written in English in the code; `swift_click/resources/locales/fr.json` holds the
  French strings, applied at run time by `swift_click.core.i18n`.
- **Platform code** stays in `swift_click/system`: Windows through ctypes and UI Automation,
  macOS in `mac_native.py` and `mac_browser.py`.

## Manual tools

`tools/` holds scripts that need real hardware, real windows or a screen: Bluetooth probes
(`ble_probe.py`, `release_ble.py`, `oad_session.py`), focus and window checks, and the screenshot
renderers (`render_public.py` writes the README images in `docs/images`). Run them from the
repository root, for example `python tools/render_public.py`.

## Build the installers

- **Windows:** `release\windows\build.ps1 -Installer` runs the tests, freezes the app with
  PyInstaller (`release/SwiftClick.spec`), compiles the Inno Setup installer
  (`release/windows/SwiftClick.iss`) and verifies the payload and checksums in `dist/`.
  `release\windows\install-local.cmd` builds and installs it on this PC.
- **macOS:** `./release/macos/build.sh` on a Mac with Apple Silicon builds, signs ad hoc and
  packages the `.dmg`. See [maintainers/MACOS.md](maintainers/MACOS.md).

Local builds are unsigned. Releases are built by GitHub Actions: see
[maintainers/RELEASING.md](maintainers/RELEASING.md).
