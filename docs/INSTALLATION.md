# Installing Swift Click

Swift Click 4.1 runs on Windows and on Macs with Apple Silicon. You need Bluetooth for
the controller and MyWhoosh on the same computer or on the same local network.
Supported controllers are the right-hand Zwift Click V2 (Y/A/B/Z/+) and the Zwift
Click V1 (+ and −, firmware 1.1.0 or later).

## Windows

**SwiftClick-<version>-Setup.exe** includes the app, Python and its libraries, Qt
Multimedia included for screenshots and recordings: nothing else is needed. It
installs offline on Windows 10 22H2 or Windows 11 x64 with an Intel or AMD processor.
Windows ARM is not supported.

Open Setup.exe and follow the English-language installer. The desktop shortcut is
optional. Swift Click appears in the Start menu and in Windows Settings → Apps →
Installed apps. The installer is not code-signed: if Windows SmartScreen warns,
choose **More info → Run anyway**. Compare the installer's SHA-256 with the
SHA256SUMS.txt file of the same release if you want to check it.

The installation is per user and does not require administrator rights. Its default
folder is `%LOCALAPPDATA%\Programs\Swift Click`. Settings, backups and logs are
stored separately in `%LOCALAPPDATA%\SwiftClick`. Each Windows account has its own
settings.

## Mac (Apple Silicon)

**SwiftClick-<version>-macOS-arm64.dmg** runs on Macs with M1 or later and macOS 13
or newer. Intel Macs are not supported.

1. Open the .dmg and drag Swift Click to Applications.
2. Open Swift Click. The app is not notarized by Apple, so macOS refuses the first
   launch: go to System Settings → Privacy & Security and click **Open Anyway**.
3. Allow what Swift Click asks for: Bluetooth (controller), Local Network (MyWhoosh),
   Accessibility (keys, clicks, windows) and Automation for your browser (tabs).
4. For junction and ERG intensity detection, screenshots and recordings, and window
   titles, Swift Click asks for
   **Screen Recording** the first time it needs it: turn it on in System Settings →
   Privacy & Security → Screen Recording (add Swift Click with **+** if it is not
   listed), then quit and reopen Swift Click. If the macOS firewall asks
   whether Swift Click may accept incoming connections, choose **Allow**: MyWhoosh
   connects to it.

After each update, macOS may ask for Accessibility and Screen Recording again: remove
the old Swift Click entry from the list, then allow the new one. Settings are stored
in `~/Library/Application Support/SwiftClick` and logs in `~/Library/Logs/SwiftClick`.
To uninstall, quit Swift Click and move it from Applications to the Trash.

## Linux (Ubuntu 26.10 amd64)

There is no published Linux release yet. Build the Ubuntu 26.10 amd64 package on
an amd64 Linux host with Python 3.12 and `xvfb-run`:

```sh
./release/linux/build.sh
sudo apt install "./dist/SwiftClick-$(cat VERSION)-ubuntu26.10-amd64.deb"
```

The package recommends BlueZ for Bluetooth and PipeWire for Wayland capture.
Native Wayland display capture uses the desktop ScreenCast portal; approve sharing
and select a display in the desktop prompt. Window/input actions need XWayland.

Linux source runs are also experimental and require Python 3.12, BlueZ and a
Bluetooth adapter. Install the development dependencies and run from the repository:

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements/base.txt
.venv/bin/python -m swift_click
```

Window management, keyboard/mouse input, media keys, saved-application launching,
visible-title browser-tab actions, and MyWhoosh junction/ERG detection work with
X11/XWayland windows. Browser tabs cannot be verified by URL, and duplicate titles
may be ambiguous. Controller connection and MyWhoosh network shifting are
platform-neutral. Native Wayland windows cannot be enumerated or controlled, and
window screenshots/MyWhoosh vision require visible X11/XWayland content. Wayland
display screenshots use the ScreenCast portal and PipeWire; recording/replay also require Qt
Multimedia with MP4/H.264 support. The recording trial is disabled when these
capabilities are unavailable.

## First steps

1. A new installation asks for English or French. You can change it later under
   **Settings → General**.
2. In **Connections**, choose your controller (*Auto-detect*, *Zwift Click V1* or
   *Zwift Click V2 · right side*), wake it and choose **Connect**.
3. Choose **Connect** for MyWhoosh, then in MyWhoosh click the **OpenBikeControl**
   handlebar icon and accept with **YES**. If MyWhoosh reports *Dircon Service
   Unavailable*, accept the service installation, restart MyWhoosh and connect again.
4. Assign your buttons under **Settings → Buttons**.

The left-hand Click V2 is not supported: it stays locked until the Zwift app has it
unlocked by Zwift's servers, about once a day. Zwift Play and Zwift Ride are not
supported either.

## Upgrading from 3.5 or a beta

Close Swift Click, then run the new Windows installer. It reuses the existing folder
and asks a running Swift Click to disconnect and close normally; if it does not close,
the installation stops rather than forcing it. On a Mac, replace the app in
Applications with the new one.

Everything is kept: button assignments, gestures, mouse positions, applications and
websites, routines, timings, language and appearance. The first start of 4.0 converts
3.5 settings to the new format and saves the previous file as
`controller.pre-v6.json` in the settings folder. The controller choice starts on
*Auto-detect*, which finds your Click as before. Upgrading from an earlier beta
(3.5.1 to 4.0.0 beta) changes nothing in your settings.

Upgrading from 4.0 to 4.1 keeps everything too. The new capture settings start with
their defaults; the first time you assign a Capture action, Swift Click asks where to
save screenshots and recordings.

Before upgrading, you can also export your settings under **Settings → General →
Settings backup**.

## Going back to an earlier version

Keep the previous installer. Version 3.5.0 cannot read 4.0 settings: opened as they
are, it starts with empty assignments. To go back:

1. Close Swift Click and copy the whole settings folder somewhere safe.
2. In the settings folder, copy `controller.pre-v6.json` over `controller.json`.
3. Install 3.5.0 again and start it.

Changes made after the upgrade are not in `controller.pre-v6.json`. Keep the copy
from step 1 if you plan to return to 4.0 later.

Going back from 4.1 to 4.0 keeps your settings, except that 4.0 does not know the
Capture actions: if a gesture uses one, 4.0 reports that the settings could not be read
and starts with the defaults. Set those gestures to another action (or **None**) in 4.1
first, then install 4.0 again.

## Removal

Uninstalling on Windows removes the installed files and shortcuts. Settings, backups
and logs remain in `%LOCALAPPDATA%\SwiftClick` for a later reinstallation; delete
that folder with Swift Click closed to remove them. Screenshots and recordings stay in
the folder you chose for them. If an old unpacked Swift Click
browser extension is still present, remove it from the browser's Extensions page:
Swift Click no longer uses one.

## Silent deployment on Windows

Run as the intended Windows user, without elevation.

```powershell
.\SwiftClick-<version>-Setup.exe /VERYSILENT /SUPPRESSMSGBOXES /NORESTART /LOG="installation.log"
```

Add `/TASKS="desktopicon"` for a desktop shortcut, or `/TASKS=""` to omit it. Silent
installation does not launch the app. Exit code 0 indicates success. Treat a
nonzero code as a failure and inspect the log. No automatic restart is requested.
See [DEPLOYMENT.md](DEPLOYMENT.md) for managed rollouts.
