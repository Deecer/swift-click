"""Visible X11/XWayland pixels for Linux screenshots and MyWhoosh vision."""
import os
import sys


def wayland_session():
    session = os.environ.get("XDG_SESSION_TYPE", "").casefold()
    return session == "wayland" or (not session and bool(os.environ.get("WAYLAND_DISPLAY")))


def _require_x11_capture():
    if sys.platform != "linux" or not os.environ.get("DISPLAY"):
        raise RuntimeError("Linux window capture requires an X11 display, or XWayland in a Wayland session.")


def _uncovered(handle, rect, windows):
    left, top, width, height = rect
    target_index = next((index for index, (ident, _) in enumerate(windows) if ident == handle), None)
    if target_index is None:
        return False
    for _, (wx, wy, ww, wh) in windows[target_index + 1:]:
        if (left < wx + ww and wx < left + width
                and top < wy + wh and wy < top + height):
            return False
    return True


def ensure_visible(native, handle, rect):
    """Reject minimized, off-screen or covered X11 windows before reading/clicking pixels."""
    _require_x11_capture()
    if native.minimized(handle):
        raise RuntimeError("MyWhoosh is minimized: show it before using on-screen controls")
    left, top, width, height = rect
    if width <= 0 or height <= 0:
        raise RuntimeError("MyWhoosh window unavailable")
    from Xlib import X
    from swift_click.system.linux_native import _atoms, _bounds, _display, _handles, _mapped, _window

    with _display() as connection:
        atoms = _atoms(connection)
        root = connection.screen().root
        windows = []
        for ident in _handles(connection, atoms):
            window = _window(connection, ident)
            if window is None or not _mapped(window, X):
                continue
            try:
                bounds = _bounds(window, root)
            except Exception:
                continue
            windows.append((ident, bounds))
        if not any(ident == handle for ident, _ in windows):
            raise RuntimeError("MyWhoosh is minimized: show it before using on-screen controls")
        # Check the whole client area, not just the button position; a partial
        # occlusion makes both image matching and subsequent clicks unsafe.
        if not _uncovered(handle, rect, windows):
            raise RuntimeError("MyWhoosh is covered; bring it fully into view before using on-screen controls")


def grab(left, top, width, height):
    """Return a root-window crop as tightly packed BGRA, without hidden-window pixels."""
    _require_x11_capture()
    if width <= 0 or height <= 0:
        raise RuntimeError("Screen capture unavailable")
    from Xlib import X
    from swift_click.system.linux_native import _display

    with _display() as connection:
        root = connection.screen().root
        try:
            image = root.get_image(left, top, width, height, X.ZPixmap, 0xFFFFFFFF)
            raw = image.data
            info = connection.display.info
            visual = next(
                item for depth in info.roots[0].allowed_depths
                for item in depth.visuals if item.visual_id == connection.screen().root_visual
            )
            depth = connection.screen().root_depth
            fmt = next(item for item in info.pixmap_formats if item.depth == depth)
            bytes_per_pixel = fmt.bits_per_pixel // 8
            stride = ((width * fmt.bits_per_pixel + fmt.scanline_pad - 1)
                      // fmt.scanline_pad) * (fmt.scanline_pad // 8)
            byteorder = "little" if info.image_byte_order == X.LSBFirst else "big"
            out = bytearray(width * height * 4)
            for y in range(height):
                for x in range(width):
                    start = y * stride + x * bytes_per_pixel
                    pixel = int.from_bytes(raw[start:start + bytes_per_pixel], byteorder)
                    for offset, mask in ((0, visual.blue_mask), (1, visual.green_mask),
                                         (2, visual.red_mask)):
                        shift = (mask & -mask).bit_length() - 1
                        maximum = mask >> shift
                        out[(y * width + x) * 4 + offset] = ((pixel & mask) >> shift) * 255 // maximum
                    out[(y * width + x) * 4 + 3] = 255
            return bytes(out)
        except Exception as exc:
            if isinstance(exc, RuntimeError):
                raise
            raise RuntimeError("X11 screen pixels are unavailable") from exc
