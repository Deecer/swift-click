"""Read-only Windows media/session discovery; ambiguous windows stay suggestions."""
import asyncio
import ctypes as c
import uuid
from ctypes import wintypes as w
from dataclasses import replace
from pathlib import Path


class GUID(c.Structure):
    _fields_ = [("data",c.c_ubyte*16)]
    @classmethod
    def value(cls, text):
        return cls((c.c_ubyte*16).from_buffer_copy(uuid.UUID(text).bytes_le))


def window_app_id(handle):
    """PKEY_AppUserModel_ID from IPropertyStore, with explicit COM lifetime (Windows only)."""
    import sys
    if sys.platform != "win32":
        return ""
    ole = c.WinDLL("ole32")
    ole.CoInitializeEx.argtypes = [c.c_void_p,w.DWORD]
    ole.CoInitializeEx.restype = c.c_long
    initialized = ole.CoInitializeEx(None,0) >= 0
    store = c.c_void_p()
    class Key(c.Structure):
        _fields_ = [("fmtid",GUID),("pid",w.DWORD)]
    class Variant(c.Structure):
        _fields_ = [("vt",c.c_ushort),("reserved",c.c_ushort*3),("data",c.c_void_p*2)]
    value = Variant()
    try:
        shell = c.WinDLL("shell32")
        shell.SHGetPropertyStoreForWindow.argtypes = [w.HWND,c.POINTER(GUID),c.POINTER(c.c_void_p)]
        shell.SHGetPropertyStoreForWindow.restype = c.c_long
        iid = GUID.value("886d8eeb-8cf2-4446-8d02-cdba1dbdcf99")
        if shell.SHGetPropertyStoreForWindow(handle,c.byref(iid),c.byref(store)) < 0:
            return ""
        table = c.cast(store,c.POINTER(c.POINTER(c.c_void_p))).contents
        get = c.WINFUNCTYPE(c.c_long,c.c_void_p,c.POINTER(Key),c.POINTER(Variant))(table[5])
        key = Key(GUID.value("9f4c2855-9f79-4b39-a8d0-e1d42de1d5f3"),5)
        if get(store,c.byref(key),c.byref(value)) >= 0 and value.vt in (8,31) and value.data[0]:
            return c.wstring_at(value.data[0])
        return ""
    except OSError:
        return ""
    finally:
        ole.PropVariantClear.argtypes = [c.POINTER(Variant)]
        ole.PropVariantClear(c.byref(value))
        if store:
            table = c.cast(store,c.POINTER(c.POINTER(c.c_void_p))).contents
            c.WINFUNCTYPE(w.ULONG,c.c_void_p)(table[2])(store)
        if initialized:
            ole.CoUninitialize()


async def media_sources():
    from winrt.windows.media.control import (
        GlobalSystemMediaTransportControlsSessionManager as Manager,
    )
    manager = await Manager.request_async()
    current = manager.get_current_session()
    current_id = current.source_app_user_model_id if current else ""
    sources = []
    for session in manager.get_sessions():
        title = ""
        try:
            properties = await asyncio.wait_for(session.try_get_media_properties_async(),1.)
            title = properties.title
        except (OSError,TimeoutError):
            pass
        source = session.source_app_user_model_id
        sources.append({"app_id":source,"title":title,"current":source == current_id})
    return sources


def _read_media():
    import winrt.runtime
    winrt.runtime.init_apartment(winrt.runtime.ApartmentType.MULTI_THREADED)
    try:
        return asyncio.run(asyncio.wait_for(media_sources(),4.))
    finally:
        winrt.runtime.uninit_apartment()


def match_media(windows, sources):
    """Exact app IDs first; known app names are only a matching fallback."""
    known = {"msedge":"msedge.exe","microsoftedge":"msedge.exe","chrome":"chrome.exe",
             "firefox":"firefox.exe","spotify":"spotify.exe","vlc":"vlc.exe"}
    matches = []
    for source in sources:
        source_id = source["app_id"].casefold()
        exact = [win for win in windows if win.app_id and win.app_id.casefold() == source_id]
        candidates = exact
        if not candidates:
            stems = {exe for key,exe in known.items() if source_id == key or source_id.startswith(key+".") or source_id.startswith(key+"_") or source_id == exe}
            candidates = [win for win in windows if Path(win.path).name.casefold() in stems]
        title = source.get("title","").strip().casefold()
        titled = [win for win in candidates if len(title) >= 4 and title in win.title.casefold()]
        chosen = titled or candidates
        for win in chosen:
            if win.handle not in matches:
                matches.append(win.handle)
    return matches


# macOS has no public list of playing media sessions: suggest media players by
# application, and browser windows that have a tab on a known streaming site.
MAC_MEDIA_APPS = {"spotify", "music", "tv", "vlc", "iina", "quicktime player", "deezer", "podcasts", "infuse 7"}
LINUX_MEDIA_APPS = {"spotify", "vlc", "mpv", "rhythmbox", "audacious", "firefox",
                    "chrome", "chromium", "brave", "opera"}


def mac_media(windows):
    import time

    from swift_click.core.destinations import SITES
    from swift_click.system.mac_browser import media_windows
    players = [win.handle for win in windows if Path(win.path).stem.casefold() in MAC_MEDIA_APPS]
    browsers, warning = media_windows(windows, list(SITES.values()), time.monotonic() + 4)
    return players + [handle for handle in browsers if handle not in players], warning


def linux_media(windows):
    return [win.handle for win in windows if Path(win.path).stem.casefold() in LINUX_MEDIA_APPS]


async def discover(native):
    import sys
    if sys.platform == "darwin":
        windows = await asyncio.to_thread(native.list)
        media, warning = await asyncio.to_thread(mac_media, windows)
        return {"windows":windows,
                "mywhoosh":[win.handle for win in windows if "mywhoosh" in Path(win.path).stem.casefold()],
                "media":media,"warning":warning}
    if sys.platform == "linux":
        windows = await asyncio.to_thread(native.list)
        media = await asyncio.to_thread(linux_media, windows)
        return {"windows":windows,
                "mywhoosh":[win.handle for win in windows if "mywhoosh" in Path(win.path).stem.casefold()],
                "media":media,"warning":""}
    def read_windows():
        return [replace(win,app_id=window_app_id(win.handle)) for win in native.list()]
    windows = await asyncio.to_thread(read_windows)
    warning = ""
    try:
        sources = await asyncio.to_thread(_read_media)
    except (OSError,TimeoutError,ImportError,RuntimeError):
        sources = []
        warning = "Media detection unavailable"
    return {"windows":windows,
            "mywhoosh":[win.handle for win in windows if "mywhoosh" in Path(win.path).stem.casefold()],
            "media":match_media(windows,sources),"warning":warning}
