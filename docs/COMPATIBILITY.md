# Swift Click 4.1.0 compatibility

4.1.0 is the stable release for Windows, with an unsigned installer, and for macOS on Apple
Silicon, with a disk image that is not notarized. It follows 4.0.0 and adds screenshots and
recordings. The
following separates implemented features, completed checks and hardware qualification still in
progress.

| Component | Scope |
| --- | --- |
| Operating system | Windows 10 22H2 or Windows 11, x64, Intel or AMD; macOS 13 or newer on Apple Silicon |
| Linux (experimental) | Ubuntu 26.10 amd64 `.deb` can be built locally; no published release. On X11 or Wayland with XWayland, window management, input, launching saved executables/MyWhoosh desktop entries, and visible-title browser-tab actions work for X11/XWayland windows. Website URLs can be opened in a selected supported browser; tab addresses are not available, and duplicate titles may be ambiguous. Native Wayland windows cannot be enumerated or controlled; MyWhoosh junction/ERG vision and window screenshots require an unobscured X11/XWayland window. Native Wayland display screenshots and recordings/replay use Qt Multimedia's ScreenCast portal with PipeWire; the desktop chooser requires approval and selects the display. Recording/replay additionally require MP4/H.264 support. |
| Controller | Zwift Click V2 right, Y/A/B/Z/+, tested firmware 1.2.0 |
| Click V1 | + and −, firmware 1.1.0 or later; keep-awake and idle reconnection not used |
| Controller choice | Auto-detect, Click V1 or Click V2 right; Forget clears the saved controller |
| Other controllers | Left Click V2 (needs Zwift's daily server-signed unlock), Play and Ride are not supported |
| Keyboard shortcuts | Ctrl / Alt / Shift / Win plus one key, sent to the window in front (SendInput on Windows; Win is Command and Alt is Option on a Mac) |
| MyWhoosh gears | OpenBikeControl network connection; independent of foreground focus |
| Media | System volume, mute/unmute, play/pause and previous/next track, on Windows and macOS |
| Video | Complete left/right key presses to the selected Media window; player needs keyboard focus |
| Applications and media | Named applications and websites (YouTube, Netflix, Spotify or custom); MyWhoosh is never minimized or moved |
| Websites | Existing Edge and Chrome tabs (Safari, Chrome, Edge and Brave on a Mac) identified by their address, not the video title; several matches ask for a choice. On Linux, website URLs open in the selected browser; existing tabs can be selected by visible title, but not verified by URL. |
| Routines | Simple actions plus ordered open, activate, minimize, normal close, switch, click, seek and wait steps; routines cannot close or minimize MyWhoosh |
| MyWhoosh moves | OpenBikeControl Steer Left/Right when MyWhoosh announces them, otherwise A / D keys with MyWhoosh in front |
| MyWhoosh junctions | Reads the on-screen direction tiles at press time and clicks the matching arrow inside MyWhoosh; tested with MyWhoosh 5.7.0; found at any Windows display scale. Linux support requires an unobscured X11/XWayland window; native Wayland is unavailable. |
| MyWhoosh ERG intensity | Finds the Intensity bar at press time and clicks − or + inside MyWhoosh, 1 to 10 clicks per press; checked in live MyWhoosh 5.7.0 ERG workouts. Linux support requires an unobscured X11/XWayland window; native Wayland is unavailable. |
| Screenshots and recordings | Qt Multimedia, bundled; no Xbox Game Bar needed. PNG screenshots, H.264 MP4 up to 30 fps at native resolution without sound (hardware encoding through Windows Media Foundation when available), last 30 seconds kept in memory at 720p. Windows/macOS can capture a MyWhoosh window or the entire screen; Linux window screenshots require visible X11/XWayland content. Native Wayland display capture uses the desktop ScreenCast portal and requires user approval; Linux recording/replay also requires Qt Multimedia with MP4/H.264 support. A minimized MyWhoosh or one on another virtual desktop cannot be captured on Windows. Simple, Double and Long only. The REC badge is excluded from captures on supported Windows versions. On macOS it needs the Screen Recording permission. |
| Mouse | Named physical coordinates, local previews and associated windows; targeted routine clicks verify the window |
| MyWhoosh link port | TCP 8080, or a free port announced over mDNS when 8080 is taken |
| macOS | Apple Silicon (M1 and later, macOS 13 or newer); built and tested automatically on every change. Mouse positions are saved in display points, browser tabs use Apple Events |
| Windows ARM | Not available or qualified |
| Browser extension | Not used |

Five editable timing controls were added in 1.4.0. Existing configurations receive the previous defaults without resetting assignments; active presses retain their snapshots.

## Completed checks

- More than 340 automated tests, run on Windows and macOS for every change, cover gesture boundaries/exclusivity, mute assignment,
  multimedia key pairs, migration, saved references, routine editing/reordering,
  cancellation, activation denial, covered clicks and held-key release. Version 3.0
  also covers backup/recovery, catalogue filtering, routine duplication, system
  appearance, translated update notices, local HTTP origins and service cleanup.
- English/French layouts checked at minimum and default sizes, including 100%,
  125%, 150% and 200% simulated scaling across every page and the action, window,
  position and routine editors in Light and Dark. Supplementary checks cover
  scrolled backup/update controls, offline status, recovery and confirmation dialogs.
- The right controller transmitted all five buttons in a read-only physical check.
  Earlier real media commands and MyWhoosh shifting worked on the development PC.
- A named click reached a local test button exactly once on each of two displays
  at 120/96 DPI, with pointer restoration. Simulated tests cover negative origins,
  changed displays and physical movement taking priority over cursor restoration.
- The Routine Test button completed six alternating selections in Edge tabs and
  six between Edge and MyWhoosh. The same twelve checks passed with Chrome using
  local test pages. Swift Click was brought forward again before each click.
  These checks exercised switching, not media playback or physical controller input.
- Installer checks include x64 payload, resources, Per-Monitor V2/asInvoker
  manifest, isolated startup/migration/running-app upgrade/uninstall, and user-data
  preservation. The 2.0.0 → 3.0.0 upgrade was checked on the development PC;
  configuration and interface-preference hashes remained unchanged.
- Capture: automated tests cover the settings and their validation, dated file names that
  never replace a file, the first-time folder question, actions limited to Simple, Double
  and Long, the 30-second memory buffer running only for an enabled assigned press during
  a session, and the recording badge, header stop button and red tray dot.
- The 3.5.0 → 4.0.0 settings conversion was checked on a real 3.5.0 configuration
  and on a fresh 3.5.0 default: every assignment, position, window and routine was
  kept and `controller.pre-v6.json` was saved. Version 3.5.0 cannot read the
  converted file; restoring `controller.pre-v6.json` is the documented way back.

## Remaining qualification

Swift Click has been checked by the maintainer on real Macs with Apple Silicon (controller, MyWhoosh
link, permissions, junctions, ERG intensity, screenshots and recordings) and in live ERG workouts.
Long recordings during a ride, an independent clean-PC installation, two 90-minute rides including 30 minutes
without input, controller-driven foreground routines during a ride, real
YouTube/Netflix mouse targets, MyWhoosh lane/junction semantics, and physical
negative-coordinate/disconnected-monitor scenarios remain to be qualified.
Simulated checks do not establish compatibility with every Windows PC.

The optional keep-awake method is experimental. It is restricted to the tested
right controller firmware 1.2.0 and explicit consent. It uses the firmware-update
mechanism and can erase the secondary firmware slot. Long-term effects are not
qualified. Normal shutdown attempts to exit that mode before closing.

Report the app/Windows versions and steps to reproduce. Remove personal details,
Bluetooth addresses and private paths from public screenshots and logs.
