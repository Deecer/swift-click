"""Mouse backend: physical pixels on Windows, display points on macOS.

Position selection never sends input.
"""
import ctypes as c
import sys
import threading
import time
from ctypes import wintypes as w

from swift_click.system.media_controls import Input, MouseInput, _api

_LOCK = threading.Lock()


def configure_dpi():
    import sys
    if sys.platform == "win32":
        api = c.WinDLL("user32", use_last_error=True)
        api.SetProcessDpiAwarenessContext.argtypes = [c.c_void_p]
        api.SetProcessDpiAwarenessContext(c.c_void_p(-4))


class Point(c.Structure):
    _fields_ = [("x",c.c_int32),("y",c.c_int32)]


class Rect(c.Structure):
    _fields_ = [(k,c.c_int32) for k in ("left","top","right","bottom")]


class MonitorInfo(c.Structure):
    _fields_ = [("size",w.DWORD),("rect",Rect),("work",Rect),("flags",w.DWORD),("device",w.WCHAR*32)]


class DisplayDevice(c.Structure):
    _fields_ = [("size",w.DWORD),("name",w.WCHAR*32),("description",w.WCHAR*128),
                ("flags",w.DWORD),("identity",w.WCHAR*128),("key",w.WCHAR*128)]


def user_api():
    import sys
    if sys.platform != "win32":
        raise RuntimeError("Mouse clicks are available on Windows in this version.")
    api = _api()
    api.GetCursorPos.argtypes = [c.POINTER(Point)]
    api.GetCursorPos.restype = w.BOOL
    api.GetMonitorInfoW.argtypes = [w.HMONITOR,c.POINTER(MonitorInfo)]
    api.EnumDisplayDevicesW.argtypes = [w.LPCWSTR,w.DWORD,c.POINTER(DisplayDevice),w.DWORD]
    return api


def position():
    if sys.platform == "darwin":
        from swift_click.system import mac_native
        return mac_native.position()
    if sys.platform == "linux":
        from swift_click.system import linux_native
        return linux_native.position()
    point = Point()
    if not user_api().GetCursorPos(c.byref(point)):
        raise c.WinError(c.get_last_error())
    return point.x,point.y


def screens():
    if sys.platform == "darwin":
        from swift_click.system import mac_native
        return mac_native.screens()
    if sys.platform == "linux":
        from swift_click.system import linux_native
        return linux_native.screens()
    api = user_api()
    shcore = c.WinDLL("shcore")
    shcore.GetDpiForMonitor.argtypes = [w.HMONITOR,c.c_int,c.POINTER(w.UINT),c.POINTER(w.UINT)]
    found = []
    callback_type = c.WINFUNCTYPE(w.BOOL,w.HMONITOR,w.HDC,c.POINTER(Rect),w.LPARAM)
    def each(handle,hdc,rect,data):
        info = MonitorInfo(size=c.sizeof(MonitorInfo))
        if not api.GetMonitorInfoW(handle,c.byref(info)):
            return False
        device = DisplayDevice(size=c.sizeof(DisplayDevice))
        api.EnumDisplayDevicesW(info.device,0,c.byref(device),0)
        dx,dy = w.UINT(96),w.UINT(96)
        shcore.GetDpiForMonitor(handle,0,c.byref(dx),c.byref(dy))
        r = info.rect
        found.append({"device":info.device,"identity":device.identity or info.device,
                      "width":r.right-r.left,"height":r.bottom-r.top,
                      "dpi_x":dx.value,"dpi_y":dy.value,"left":r.left,"top":r.top})
        return True
    callback = callback_type(each)
    api.EnumDisplayMonitors.argtypes = [w.HDC,c.POINTER(Rect),callback_type,w.LPARAM]
    if not api.EnumDisplayMonitors(None,None,callback,0):
        raise c.WinError(c.get_last_error())
    return found


def capture(name):
    x,y = position()
    for screen in screens():
        left,top = screen["left"],screen["top"]
        if left <= x < left+screen["width"] and top <= y < top+screen["height"]:
            return {"name":name.strip(),"screen":{k:v for k,v in screen.items() if k not in ("left","top")},
                    "x":x-left,"y":y-top}
    raise RuntimeError("The pointer is outside the available displays")


def resolve(point):
    expected = point["screen"]
    for screen in screens():
        if all(screen.get(k) == v for k,v in expected.items()):
            return screen["left"]+point["x"],screen["top"]+point["y"]
    raise RuntimeError("Position needs updating")


def is_valid(point):
    try:
        resolve(point)
        return True
    except (OSError,RuntimeError):
        return False


class PhysicalMouse:
    """A message-pump thread distinguishes real movement from injected movement.

    The hook lives for one click only: a permanent low-level hook would run
    Python on every mouse movement of the whole session. Always call close()."""
    def __init__(self):
        self.moves = 0
        self.ready = threading.Event()
        self.error = None
        self.thread_id = None
        self.thread = threading.Thread(target=self.run,daemon=True,name="mouse-movement")
        self.thread.start()
        if not self.ready.wait(2) or self.error:
            self.close()
            raise RuntimeError("Pointer monitoring unavailable")

    def close(self):
        if self.thread_id and self.thread.is_alive():
            api = user_api()
            api.PostThreadMessageW.argtypes = [w.DWORD,w.UINT,w.WPARAM,w.LPARAM]
            api.PostThreadMessageW(self.thread_id,0x0012,0,0)  # WM_QUIT ends the message loop.
        self.thread.join(1)

    def run(self):
        api = user_api()
        class Event(c.Structure):
            _fields_ = [("point",Point),("data",w.DWORD),("flags",w.DWORD),
                        ("time",w.DWORD),("extra",c.c_size_t)]
        proc_type = c.WINFUNCTYPE(c.c_ssize_t,c.c_int,w.WPARAM,w.LPARAM)
        api.SetWindowsHookExW.argtypes = [c.c_int,proc_type,w.HINSTANCE,w.DWORD]
        api.SetWindowsHookExW.restype = w.HHOOK
        api.CallNextHookEx.argtypes = [w.HHOOK,c.c_int,w.WPARAM,w.LPARAM]
        api.CallNextHookEx.restype = c.c_ssize_t
        api.UnhookWindowsHookEx.argtypes = [w.HHOOK]
        def callback(code,message,data):
            if code >= 0 and message == 0x200:
                event = c.cast(data,c.POINTER(Event)).contents
                if not event.flags & 1:
                    self.moves += 1
            return api.CallNextHookEx(None,code,message,data)
        proc = proc_type(callback)
        handle = api.SetWindowsHookExW(14,proc,None,0)
        if not handle:
            self.error = c.get_last_error()
            self.ready.set()
            return
        msg = w.MSG()
        # Create this thread's message queue before close() can post to it.
        api.PeekMessageW(c.byref(msg),None,0,0,0)
        self.thread_id = c.WinDLL("kernel32").GetCurrentThreadId()
        self.ready.set()
        try:
            while api.GetMessageW(c.byref(msg),None,0,0) > 0:
                api.TranslateMessage(c.byref(msg))
                api.DispatchMessageW(c.byref(msg))
        finally:
            api.UnhookWindowsHookEx(handle)


def send_mouse(flags, x=0, y=0):
    event = Input(type=0)
    event.mi = MouseInput(x,y,0,flags,0,0)
    if _api().SendInput(1,c.byref(event),c.sizeof(Input)) != 1:
        raise RuntimeError("Windows did not accept the click")


def absolute_axis(value, origin, extent):
    # Aim at the centre of the physical pixel, not a normalized boundary.
    pixel = min(extent - 1, max(0, value - origin))
    return min(65535, max(1, int((pixel + .5) * 65536 / extent)))


def move_to(target):
    api = user_api()
    left,top = api.GetSystemMetrics(76),api.GetSystemMetrics(77)
    width,height = api.GetSystemMetrics(78),api.GetSystemMetrics(79)
    if width <= 1 or height <= 1:
        raise RuntimeError("Display configuration unavailable")
    x = absolute_axis(target[0], left, width)
    y = absolute_axis(target[1], top, height)
    send_mouse(0x8000 | 0x4000 | 0x0001,x,y)


def click(point=None, stop=None, *, guard=None):
    if sys.platform == "darwin":
        from swift_click.system import mac_native
        with _LOCK:
            return mac_native.click(resolve(point) if point else None, stop, guard)
    if sys.platform == "linux":
        from swift_click.system import linux_native
        with _LOCK:
            return linux_native.click(resolve(point) if point else None, stop, guard=guard)
    with _LOCK:
        api = user_api()
        if stop and stop.is_set():
            return
        if api.GetAsyncKeyState(1) & 0x8000:
            raise RuntimeError("Release the mouse button")
        target = resolve(point) if point else None
        original = position()
        watcher = PhysicalMouse() if target is not None else None
        try:
            if target is not None:
                count = watcher.moves
                if stop and stop.is_set():
                    return
                move_to(target)
            try:
                if not stop or not stop.is_set():
                    if guard:
                        guard()
                    send_mouse(0x0002)
                    try:
                        time.sleep(.03)
                        send_mouse(0x0004)
                    except Exception:
                        send_mouse(0x0004)
                        raise
            finally:
                if target is not None:
                    # Let the hook observe physical movement during the short operation.
                    time.sleep(.06)
                    if watcher.moves == count and position() == target:
                        move_to(original)
        finally:
            if watcher is not None:
                watcher.close()
