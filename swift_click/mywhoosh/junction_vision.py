"""Find MyWhoosh junction buttons on screen and read the direction of their arrows.

MyWhoosh draws two or three centred tiles near the bottom of the view, each with a
thick white arrow. Their positions change with their number, and MyWhoosh offers no
keyboard or OpenBikeControl command for them, so Swift Click reads the arrows instead.
"""
import ctypes
import sys

# Fractions of the MyWhoosh client area where the tiles appear (measured at 1920 × 1080).
BAND = (0.22, 0.62, 0.78, 0.815)


def band_rect(left, top, width, height):
    x0, y0, x1, y1 = BAND
    return (left + int(width * x0), top + int(height * y0),
            max(1, int(width * (x1 - x0))), max(1, int(height * (y1 - y0))))


def white_mask(pixels, width, height, stride, step):
    """BGRA pixels → downsampled grid of bright, neutral pixels (the arrow glyphs)."""
    grid = []
    for y in range(0, height, step):
        row = []
        base = y * stride
        for x in range(0, width, step):
            i = base + x * 4
            b, g, r = pixels[i], pixels[i + 1], pixels[i + 2]
            row.append(r >= 225 and g >= 225 and b >= 225 and max(r, g, b) - min(r, g, b) <= 30)
        grid.append(row)
    return grid


def components(grid):
    rows, cols = len(grid), len(grid[0]) if grid else 0
    seen = [[False] * cols for _ in range(rows)]
    found = []
    for y in range(rows):
        for x in range(cols):
            if not grid[y][x] or seen[y][x]:
                continue
            stack, cells = [(x, y)], []
            seen[y][x] = True
            while stack:
                cx, cy = stack.pop()
                cells.append((cx, cy))
                for nx, ny in ((cx + 1, cy), (cx - 1, cy), (cx, cy + 1), (cx, cy - 1)):
                    if 0 <= nx < cols and 0 <= ny < rows and grid[ny][nx] and not seen[ny][nx]:
                        seen[ny][nx] = True
                        stack.append((nx, ny))
            found.append(cells)
    return found


def classify(cells):
    """Straight, left or right, from where the arrow's stem sits in its lower half."""
    xs = [x for x, _ in cells]
    ys = [y for _, y in cells]
    left, right, top, bottom = min(xs), max(xs), min(ys), max(ys)
    width = right - left + 1
    middle = (top + bottom) / 2
    lower = [x for x, y in cells if y > middle]
    upper = [x for x, y in cells if y < middle]
    if not lower or not upper:
        return None
    # Arrows have a wide head over a narrow stem; digits and letters do not.
    if max(lower) - min(lower) + 1 > .85 * (max(upper) - min(upper) + 1):
        return None
    offset = (sum(lower) / len(lower) - (left + right) / 2) / width
    if abs(offset) < .12:
        return "straight"
    # A left-turn arrow (↰) points left from a stem on the right, and the reverse.
    return "left" if offset > 0 else "right"


def on_tile(pixels, width, height, stride, step, x0, y0, x1, y1):
    """An arrow sits on a flat tile: the margin just around it is even and not white."""
    pad_x, pad_y = max(2, (x1 - x0) // 3), max(2, (y1 - y0) // 3)
    values = []
    for gy in range(y0 - pad_y, y1 + pad_y + 1, 2):
        for gx in range(x0 - pad_x, x1 + pad_x + 1, 2):
            if x0 - 1 <= gx <= x1 + 1 and y0 - 1 <= gy <= y1 + 1:
                continue
            x, y = gx * step, gy * step
            if not (0 <= x < width and 0 <= y < height):
                return False
            i = y * stride + x * 4
            values.append(.114 * pixels[i] + .587 * pixels[i + 1] + .299 * pixels[i + 2])
    if not values:
        return False
    mean = sum(values) / len(values)
    spread = (sum((v - mean) ** 2 for v in values) / len(values)) ** .5
    return spread < 28 and mean < 200


def find_arrows(pixels, width, height, stride, view_height):
    """Return [(x, y, direction)] in band coordinates, sorted left to right."""
    step = 2 if view_height >= 900 else 1
    grid = white_mask(pixels, width, height, stride, step)
    # About 4 % of the view at 100 %: MyWhoosh enlarges its interface with the Windows
    # display scale, so allow larger arrows (their shape and tile still decide).
    smallest, largest = view_height * .025 / step, view_height * .15 / step
    arrows = []
    for cells in components(grid):
        xs = [x for x, _ in cells]
        ys = [y for _, y in cells]
        w, h = max(xs) - min(xs) + 1, max(ys) - min(ys) + 1
        if not smallest <= max(w, h) <= largest or min(w, h) < smallest * .35:
            continue
        fill = len(cells) / (w * h)
        if not .1 <= fill <= .4:
            continue
        if not on_tile(pixels, width, height, stride, step, min(xs), min(ys), max(xs), max(ys)):
            continue
        direction = classify(cells)
        if direction:
            cx = (min(xs) + max(xs) + 1) / 2 * step
            cy = (min(ys) + max(ys) + 1) / 2 * step
            arrows.append((cx, cy, direction))
    return sorted(arrows)


def grab(left, top, width, height):
    """Copy a screen rectangle as top-down BGRA bytes."""
    if sys.platform == "darwin":
        from swift_click.system import mac_native
        return mac_native.grab(left, top, width, height)
    if sys.platform == "linux":
        from swift_click.system.linux_capture import grab as linux_grab
        return linux_grab(left, top, width, height)
    if sys.platform != "win32":
        raise RuntimeError("Junction detection is unavailable on this platform")
    # Handles are pointer-sized: declare them, or ctypes passes them as 32-bit integers.
    user, gdi = ctypes.WinDLL("user32"), ctypes.WinDLL("gdi32")
    handle, number = ctypes.c_void_p, ctypes.c_int
    user.GetDC.argtypes, user.GetDC.restype = [handle], handle
    user.ReleaseDC.argtypes = [handle, handle]
    gdi.CreateCompatibleDC.argtypes, gdi.CreateCompatibleDC.restype = [handle], handle
    gdi.CreateCompatibleBitmap.argtypes, gdi.CreateCompatibleBitmap.restype = [handle, number, number], handle
    gdi.SelectObject.argtypes, gdi.SelectObject.restype = [handle, handle], handle
    gdi.BitBlt.argtypes = [handle, number, number, number, number, handle, number, number, ctypes.c_uint32]
    gdi.GetDIBits.argtypes = [handle, handle, ctypes.c_uint, ctypes.c_uint, ctypes.c_void_p,
                              ctypes.c_void_p, ctypes.c_uint]
    gdi.DeleteObject.argtypes = gdi.DeleteDC.argtypes = [handle]
    screen = user.GetDC(None)
    memory = gdi.CreateCompatibleDC(screen)
    bitmap = gdi.CreateCompatibleBitmap(screen, width, height)
    try:
        if not screen or not memory or not bitmap:
            raise RuntimeError("Screen capture unavailable")
        old = gdi.SelectObject(memory, bitmap)
        copied = gdi.BitBlt(memory, 0, 0, width, height, screen, left, top, 0x00CC0020)
        # Deselect before any error: a bitmap still selected cannot be deleted.
        gdi.SelectObject(memory, old)
        if not copied:
            raise RuntimeError("Screen capture unavailable")

        class Header(ctypes.Structure):
            _fields_ = [("size", ctypes.c_uint32), ("width", ctypes.c_int32), ("height", ctypes.c_int32),
                        ("planes", ctypes.c_uint16), ("bits", ctypes.c_uint16), ("compression", ctypes.c_uint32),
                        ("image", ctypes.c_uint32), ("xppm", ctypes.c_int32), ("yppm", ctypes.c_int32),
                        ("used", ctypes.c_uint32), ("important", ctypes.c_uint32)]
        header = Header(ctypes.sizeof(Header), width, -height, 1, 32, 0, 0, 0, 0, 0, 0)
        buffer = ctypes.create_string_buffer(width * height * 4)
        if gdi.GetDIBits(memory, bitmap, 0, height, buffer, ctypes.byref(header), 0) != height:
            raise RuntimeError("Screen capture unavailable")
        return buffer.raw
    finally:
        if bitmap:
            gdi.DeleteObject(bitmap)
        if memory:
            gdi.DeleteDC(memory)
        if screen:
            user.ReleaseDC(None, screen)


def screen_point(name, x, y):
    """Clickable point (with its display) and physical pixel for a screen coordinate."""
    from swift_click.system import mouse_controls
    for screen in mouse_controls.screens():
        left, top = screen["left"], screen["top"]
        if left <= x < left + screen["width"] and top <= y < top + screen["height"]:
            point = {"name": name, "x": x - left, "y": y - top,
                     "screen": {k: v for k, v in screen.items() if k not in ("left", "top")}}
            return point, (x, y)
    raise RuntimeError("MyWhoosh is outside the available displays")


def target_point(direction, client):
    """Clickable point (with its display) and physical pixel for a junction direction."""
    x, y = locate(direction, client)
    return screen_point("Junction " + direction, x, y)


def locate(direction, client):
    """Screen point of the junction button for a direction, or a clear error."""
    left, top, width, height = client
    x, y, w, h = band_rect(left, top, width, height)
    arrows = find_arrows(grab(x, y, w, h), w, h, w * 4, height)
    if not arrows:
        raise RuntimeError("No junction buttons on screen")
    for ax, ay, found in arrows:
        if found == direction:
            return int(x + ax), int(y + ay)
    raise RuntimeError({"left": "No left turn at this junction", "straight": "No straight option at this junction",
                        "right": "No right turn at this junction"}[direction])
