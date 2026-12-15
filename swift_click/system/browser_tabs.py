"""Isolated, cancellable browser tab control; no extension or debugging port.

Windows: UI Automation in a helper process. macOS: Apple Events (mac_browser).
"""
import json
import subprocess
import sys
import time
from pathlib import Path

# The helper's message when the browser exposes no tab strip, as in a fullscreen video.
TABS_HIDDEN = 'Browser tabs are unavailable'


class TabsHidden(RuntimeError):
    """The browser shows no tabs or address bar, so the site cannot be read."""


def supported(path):
    if sys.platform == 'darwin':
        from swift_click.system import mac_browser
        return mac_browser.supported(path)
    if sys.platform == "linux":
        return Path(path).name.casefold() in {
            "brave", "brave-browser", "chromium", "chromium-browser", "firefox",
            "google-chrome", "google-chrome-stable", "microsoft-edge", "opera",
        }
    return Path(path).name.casefold() in ('msedge.exe','chrome.exe')


def launch_supported(path):
    """Whether an explicitly selected browser executable can be opened with a URL."""
    if sys.platform == "linux":
        return Path(path).name.casefold() in {
            "brave", "brave-browser", "chromium", "chromium-browser", "firefox",
            "google-chrome", "google-chrome-stable", "microsoft-edge", "opera",
        }
    return supported(path)


def unsupported_message():
    if sys.platform == 'darwin':
        return 'Select a Safari, Chrome or Edge window'
    if sys.platform == 'linux':
        return 'Linux browser tabs are matched by visible titles; duplicate or identical titles may be ambiguous'
    return 'Select an Edge or Chrome window'


def _linux_tab_list(handle, stop=None):
    from swift_click.system import linux_native

    native = linux_native.NativeLinuxWindows()
    native.activate(handle)
    first = native.describe(handle)
    if first is None:
        raise RuntimeError("Browser window is closed")
    titles = [first.title]
    advanced = 0
    try:
        for _ in range(63):
            if stop and stop.is_set():
                raise RuntimeError("Cancelled")
            linux_native.send_shortcut({"modifiers": ["ctrl"], "key": 0x09})
            advanced += 1
            deadline = time.monotonic() + .5
            title = first.title
            while time.monotonic() < deadline:
                if stop and stop.is_set():
                    raise RuntimeError("Cancelled")
                current = native.describe(handle)
                if current is None:
                    raise RuntimeError("Browser window was closed")
                title = current.title
                if title != titles[-1]:
                    break
                time.sleep(.02)
            if title == titles[0] or title == titles[-1]:
                break
            titles.append(title)
        else:
            raise RuntimeError("Browser has too many tabs to enumerate safely")
    finally:
        for _ in range(advanced):
            linux_native.send_shortcut({"modifiers": ["ctrl", "shift"], "key": 0x09})
    return [{"title": title, "url": "", "token": {"index": index, "title": title}}
            for index, title in enumerate(titles)]


def _linux_select(handle, index, stop=None):
    from swift_click.system import linux_native

    for _ in range(index):
        if stop and stop.is_set():
            raise RuntimeError("Cancelled")
        linux_native.send_shortcut({"modifiers": ["ctrl"], "key": 0x09})


def _linux_site_matches(tabs, url):
    from swift_click.core.destinations import site_named

    return [tab for tab in tabs if site_named(tab["title"], url)]


def _linux_request(operation, handle, match="", stop=None, *, other="", token=None):
    if stop and stop.is_set():
        raise RuntimeError("Cancelled")
    if operation == "current-site":
        from swift_click.system import linux_native
        current = linux_native.NativeLinuxWindows().describe(handle)
        if current is None:
            raise RuntimeError("Browser window is closed")
        tab = {"title": current.title, "url": "", "token": {"index": 0, "title": current.title}}
        return {"matches": _linux_site_matches([tab], match)}

    tabs = _linux_tab_list(handle, stop)
    if operation == "list":
        return {"tabs": tabs}
    if operation == "select":
        found = matching_tabs(tabs, match)
        if len(found) != 1:
            raise RuntimeError("Choose a more specific browser tab title")
        _linux_select(handle, found[0]["token"]["index"], stop)
        return {"tabs": tabs}
    if operation == "switch":
        first = matching_tabs(tabs, match)
        second = matching_tabs(tabs, other)
        if len(first) != 1 or len(second) != 1 or first[0] == second[0]:
            raise RuntimeError("Choose two distinct browser tab titles")
        selected_second = tabs[0] == first[0]
        target = second[0] if selected_second else first[0]
        _linux_select(handle, target["token"]["index"], stop)
        return {"tabs": tabs, "selected_second": selected_second}
    if operation == "site":
        if token is not None:
            matches = [tab for tab in tabs if tab["title"] == token.get("title")]
            if token.get("index") < len(tabs) and tabs[token["index"]] in matches:
                selected = tabs[token["index"]]
            elif len(matches) == 1:
                selected = matches[0]
            else:
                raise RuntimeError("Website tab changed or is ambiguous; try again")
            _linux_select(handle, selected["token"]["index"], stop)
            return {"matches": [selected]}
        return {"matches": _linux_site_matches(tabs, match)}
    raise RuntimeError("Unsupported Linux browser operation")


def request(operation,handle,match='',stop=None,*,other='',token=None):
    if sys.platform == 'darwin':
        from swift_click.system import mac_browser
        return mac_browser.request(operation, handle, match, stop, other=other, token=token,
                                   duration=12 if operation == 'site' else 4)
    if sys.platform == "linux":
        return _linux_request(operation, handle, match, stop, other=other, token=token)
    if sys.platform != 'win32':
        raise RuntimeError('Browser tabs require Windows or macOS')
    if stop and stop.is_set(): raise RuntimeError('Cancelled')
    # Installed: the frozen helper next to SwiftClick.exe. From source: the same module, run from the repository root.
    command=[str(Path(sys.executable).with_name('SwiftClickAccess.exe'))] if getattr(sys,'frozen',False) else [sys.executable,'-m','swift_click.system.browser_worker']
    duration = 12 if operation == 'site' else 4
    payload={'operation':operation,'handle':int(handle),'match':match,'other':other,'token':token,'expires':time.time()+duration}
    try:
        child=subprocess.Popen(command,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,
                               text=True,encoding='utf8',creationflags=0x08000000,
                               cwd=None if getattr(sys,'frozen',False) else str(Path(__file__).resolve().parents[2]))
    except OSError as exc:  # Helper missing or blocked by an antivirus.
        raise RuntimeError('Browser accessibility helper failed') from exc
    deadline=time.monotonic()+duration
    control=None
    try:
        child.stdin.write(json.dumps(payload)+'\n')
        child.stdin.flush()
        # Kept open past the request: a "cancel" line lets the helper put back the
        # tab it selected while reading addresses, instead of being killed mid-scan.
        control,child.stdin=child.stdin,None
        while True:
            if stop and stop.is_set():
                cancel_helper(child,control)
                raise RuntimeError('Cancelled')
            if time.monotonic()>deadline: raise RuntimeError('Browser did not respond in time')
            try:
                output,_=child.communicate(timeout=.05)
                break
            except subprocess.TimeoutExpired:
                continue
        if child.returncode: raise RuntimeError('Browser accessibility helper failed')
        data=json.loads(output)
        if not data.get('ok'):
            error = data.get('error','Browser command failed')
            raise (TabsHidden if error == TABS_HIDDEN else RuntimeError)(error)
        return data['result']
    except (ValueError,OSError) as exc:
        raise RuntimeError('Browser accessibility helper failed') from exc
    finally:
        if control is not None:
            try: control.close()
            except OSError: pass
        if child.poll() is None:
            child.kill()
            child.communicate()


def cancel_helper(child, control, grace=.6):
    """Ask the helper to stop and restore the previous tab; it is killed after grace."""
    try:
        control.write('cancel\n')
        control.flush()
    except (OSError, ValueError):
        return
    try:
        child.communicate(timeout=grace)
    except subprocess.TimeoutExpired:
        pass


def list_tabs(handle,stop=None): return request('list',handle,stop=stop)['tabs']
def select_tab(handle,match,stop=None): return request('select',handle,match,stop)['tabs']
def switch_tabs(handle,first,second,stop=None):
    return request('switch',handle,first,stop,other=second)['selected_second']


def matching_tabs(tabs,match):
    return [tab for tab in tabs if match.strip().casefold() in tab['title'].casefold()]


def resolve_site(handle, url, stop=None, token=None):
    return request('site', handle, url, stop, token=token)['matches']


def current_site(handle, url, stop=None):
    return request('current-site', handle, url, stop)['matches']
