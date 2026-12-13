"""Inventory a dependency lock and collect the license notices shipped by its wheels.

Windows: python release/notices.py (requirements/windows.lock.txt)
macOS:   python release/notices.py --lock requirements/macos.lock.txt
Linux:   python release/notices.py --lock requirements/linux.lock.txt
"""
import argparse
import shutil
import sys
from importlib.metadata import distribution
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def locked(path):
    """(name, version) pairs of a lock file; comments and blank lines are skipped."""
    for line in path.read_text().splitlines():
        line = line.split("#", 1)[0].strip()
        if line:
            name, version = line.split("==")
            yield name.strip(), version.strip()


def collect(lock, out, title):
    out.mkdir(parents=True, exist_ok=True)
    index = [f"# {title}", ""]
    for name, version in locked(lock):
        dist = distribution(name)
        if dist.version != version:
            raise SystemExit(f"{name}: {dist.version} != {version}")
        expression = dist.metadata.get("License-Expression") or dist.metadata.get("License") or "See the included notice"
        index.append(f"- {name} {version} — {expression.splitlines()[0] if expression.strip() else 'See the included notice'}")
        for file in dist.files or []:
            if ".dist-info/" in file.as_posix() and any(
                part.lower().startswith(("license","copying","notice")) for part in file.parts[1:]
            ):
                target = out.joinpath(name, *file.parts[1:])
                origin = Path(dist.locate_file(file))
                if origin.is_file():
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(origin,target)
    (out / "DEPENDANCES.md").write_text("\n".join(index) + "\n", encoding="utf8")
    # Swift Click itself is GPL-3.0: ship its license with the binaries.
    shutil.copyfile(ROOT / "LICENSE", out / "SwiftClick-LICENSE.txt")
    for candidate in (Path(sys.base_prefix) / "LICENSE.txt", Path(sys.base_prefix) / "LICENSE",
                      Path(sys.base_prefix) / "lib" / f"python{sys.version_info[0]}.{sys.version_info[1]}" / "LICENSE.txt"):
        if candidate.exists():
            shutil.copyfile(candidate, out / "Python-LICENSE.txt")
            break


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--lock", default="requirements/windows.lock.txt")
    parser.add_argument("--output", type=Path, default=ROOT / "dist" / "notices")
    options = parser.parse_args()
    lock = ROOT / options.lock
    title = next((name for marker, name in (
        ("macos", "macOS dependencies and build tools"),
        ("linux", "Linux dependencies and build tools"),
    ) if marker in lock.name), "Windows dependencies and build tools")
    collect(lock, options.output, title)
