"""Find and open MyWhoosh and saved applications on supported desktop platforms."""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path


def discover():
    if sys.platform == "darwin":
        from swift_click.system import mac_native
        return mac_native.find_application("MyWhoosh")
    if sys.platform == "linux":
        from configparser import ConfigParser
        data_home = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local/share")
        data_dirs = os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share"
        roots = [Path(data_home)]
        roots.extend(Path(root) for root in data_dirs.split(":") if root)
        for root in roots:
            applications = root / "applications"
            if not applications.is_dir():
                continue
            matches = []
            for entry in applications.rglob("*.desktop"):
                parser = ConfigParser(interpolation=None, strict=False)
                try:
                    parser.read(entry, encoding="utf-8")
                    name = parser.get("Desktop Entry", "Name", fallback="").strip().casefold()
                    kind = parser.get("Desktop Entry", "Type", fallback="Application")
                    hidden = parser.getboolean("Desktop Entry", "Hidden", fallback=False)
                    no_display = parser.getboolean("Desktop Entry", "NoDisplay", fallback=False)
                except (OSError, ValueError):
                    continue
                if kind == "Application" and not hidden and not no_display and name in ("mywhoosh", "mywhoosh hd"):
                    matches.append(entry)
            if matches:
                if len(matches) != 1:
                    raise RuntimeError("MyWhoosh could not be found uniquely in the Linux application menu.")
                return str(matches[0])
        raise RuntimeError("MyWhoosh could not be found in the Linux application menu.")
    if sys.platform != "win32":
        raise RuntimeError("Opening MyWhoosh is available on Windows in this version.")
    script = ("[Console]::OutputEncoding=[Text.UTF8Encoding]::new(); "
              "@(Get-StartApps | Where-Object {$_.Name -match '^MyWhoosh(?: HD)?$'} | "
              "Select-Object Name,AppID) | ConvertTo-Json -Compress")
    powershell = Path(os.environ.get("SystemRoot",r"C:\Windows"))/"System32/WindowsPowerShell/v1.0/powershell.exe"
    result = subprocess.run([str(powershell),"-NoProfile","-NonInteractive","-Command",script],
                            capture_output=True,encoding="utf-8",timeout=12,creationflags=0x08000000)
    if result.returncode:
        raise RuntimeError("MyWhoosh could not be found in the Start menu.")
    try:
        apps = json.loads(result.stdout.strip() or "[]")
    except ValueError as exc:
        raise RuntimeError("MyWhoosh could not be found in the Start menu.") from exc
    if isinstance(apps,dict):
        apps = [apps]
    if not isinstance(apps,list) or any(not isinstance(app,dict) for app in apps):
        raise RuntimeError("MyWhoosh could not be found in the Start menu.")
    exact = [app for app in apps if app.get("Name","").casefold() == "mywhoosh"]
    candidates = exact or apps
    if len(candidates) != 1 or not isinstance(candidates[0].get("AppID"),str) or not candidates[0]["AppID"]:
        raise RuntimeError("MyWhoosh could not be found in the Start menu.")
    return candidates[0]["AppID"]


def launch():
    identity = discover()
    if sys.platform == "darwin":
        from swift_click.system import mac_native
        return mac_native.open_application(identity)
    if sys.platform == "linux":
        launcher = shutil.which("gio")
        if launcher:
            subprocess.Popen([launcher, "launch", identity])
            return
        launcher = shutil.which("gtk-launch")
        if launcher:
            path = Path(identity)
            applications = next((parent for parent in path.parents if parent.name == "applications"), None)
            app_id = (path.relative_to(applications).as_posix().replace("/", "-").removesuffix(".desktop")
                      if applications else path.name.removesuffix(".desktop"))
            subprocess.Popen([launcher, app_id])
            return
        raise RuntimeError("MyWhoosh was found, but neither gtk-launch nor gio can open Linux applications.")
    explorer = Path(os.environ.get("SystemRoot",r"C:\Windows"))/"explorer.exe"
    subprocess.Popen([str(explorer),"shell:AppsFolder\\"+identity],creationflags=0x08000000)


def launch_target(target):
    if sys.platform == "darwin":
        return _launch_mac(target)
    if sys.platform == "linux":
        from swift_click.core.destinations import website_url
        path = Path(target.get("path", ""))
        if target.get("kind") == "website":
            browsers = {"brave", "brave-browser", "chromium", "chromium-browser",
                        "firefox", "google-chrome", "google-chrome-stable", "microsoft-edge",
                        "opera"}
            if (path.name.casefold() not in browsers or not path.is_absolute()
                    or not path.is_file() or not os.access(path, os.X_OK)):
                raise RuntimeError("Select an installed Linux browser window to open this website.")
            subprocess.Popen([str(path), website_url(target["url"])], cwd=str(path.parent))
            return
        if "mywhoosh" in path.name.casefold():
            launch()
            return
        if not path.is_absolute() or not path.is_file() or not os.access(path, os.X_OK):
            raise RuntimeError("Application cannot be opened. Select its window again.")
        subprocess.Popen([str(path)], cwd=str(path.parent))
        return
    app_id = target.get("app_id","")
    if "!" in app_id:
        explorer = Path(os.environ.get("SystemRoot",r"C:\Windows"))/"explorer.exe"
        subprocess.Popen([str(explorer),"shell:AppsFolder\\"+app_id],creationflags=0x08000000)
        return
    path = Path(target["path"])
    if "mywhoosh" in path.name.casefold():
        launch()
        return
    if not path.is_absolute() or not path.is_file() or path.suffix.casefold() != ".exe" or path.name.casefold() in ("applicationframehost.exe","runtimebroker.exe"):
        raise RuntimeError("Application cannot be opened. Select its window again.")
    if target.get('kind') == 'website':
        from swift_click.system.browser_tabs import supported
        from swift_click.core.destinations import website_url
        if not supported(str(path)):
            from swift_click.system.browser_tabs import unsupported_message
            raise RuntimeError(unsupported_message())
        subprocess.Popen([str(path), '--new-tab', website_url(target['url'])], cwd=str(path.parent))
    else:
        subprocess.Popen([str(path)],cwd=str(path.parent))


def _launch_mac(target):
    from swift_click.system import mac_native
    path = Path(target["path"])
    if "mywhoosh" in path.name.casefold():
        launch()
        return
    if not path.is_absolute() or path.suffix != ".app" or not path.is_dir():
        raise RuntimeError("Application cannot be opened. Select its window again.")
    if target.get("kind") == "website":
        from swift_click.system.browser_tabs import supported, unsupported_message
        from swift_click.core.destinations import website_url
        if not supported(str(path)):
            raise RuntimeError(unsupported_message())
        mac_native.open_application(str(path), website_url(target["url"]))
        return
    mac_native.open_application(str(path))
