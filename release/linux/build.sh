#!/usr/bin/env bash
# Build an Ubuntu 26.10 amd64 .deb from the repository root.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$ROOT"

if [[ "$(uname -s)" != "Linux" || "$(dpkg --print-architecture)" != "amd64" ]]; then
    echo "Build this package on an amd64 Linux host." >&2
    exit 1
fi

PYTHON="${PYTHON:-$ROOT/.venv/bin/python}"
if [[ ! -x "$PYTHON" ]]; then
    echo "Create .venv with Python 3.12 before building." >&2
    exit 1
fi

VERSION="$(tr -d '[:space:]' < VERSION)"
if [[ ! "$VERSION" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
    echo "VERSION must contain three numeric components." >&2
    exit 1
fi
GLIBC_VERSION="$(getconf GNU_LIBC_VERSION | awk '{print $2}')"

"$PYTHON" -m pip install -r requirements/linux.lock.txt
if ! command -v xvfb-run >/dev/null 2>&1; then
    echo "Install Xvfb (xvfb-run) to run the desktop tests before packaging." >&2
    exit 1
fi
xvfb-run -a "$PYTHON" -m unittest discover -s tests -t . -v
mkdir -p dist
NOTICES_DIR="$(mktemp -d "$ROOT/dist/.swift-click-notices.XXXXXX")"
PACKAGE_ROOT=""
cleanup() {
    rm -rf -- "$NOTICES_DIR"
    if [[ -n "$PACKAGE_ROOT" ]]; then
        rm -rf -- "$PACKAGE_ROOT"
    fi
}
trap cleanup EXIT
"$PYTHON" release/notices.py --lock requirements/linux.lock.txt --output "$NOTICES_DIR"
"$PYTHON" -m PyInstaller --noconfirm --clean release/SwiftClick.spec

test -x dist/SwiftClick/SwiftClick
test "$(tr -d '[:space:]' < dist/SwiftClick/_internal/swift_click/resources/VERSION)" = "$VERSION"

PACKAGE_ROOT="$(mktemp -d "$ROOT/dist/.swift-click-deb.XXXXXX")"
DEB="dist/SwiftClick-$VERSION-ubuntu26.10-amd64.deb"

install -d "$PACKAGE_ROOT/DEBIAN" \
    "$PACKAGE_ROOT/opt/swift-click" \
    "$PACKAGE_ROOT/usr/bin" \
    "$PACKAGE_ROOT/usr/share/applications" \
    "$PACKAGE_ROOT/usr/share/icons/hicolor/128x128/apps" \
    "$PACKAGE_ROOT/usr/share/doc/swift-click"
install -m 0644 release/linux/control.in "$PACKAGE_ROOT/DEBIAN/control.in"
sed -e "s/@VERSION@/$VERSION/" -e "s/@ARCH@/amd64/" \
    -e "s/@GLIBC_VERSION@/$GLIBC_VERSION/" \
    "$PACKAGE_ROOT/DEBIAN/control.in" > "$PACKAGE_ROOT/DEBIAN/control"
rm "$PACKAGE_ROOT/DEBIAN/control.in"
cp -a dist/SwiftClick/. "$PACKAGE_ROOT/opt/swift-click/"
cp -a "$NOTICES_DIR" "$PACKAGE_ROOT/opt/swift-click/notices"
install -m 0755 release/linux/swift-click "$PACKAGE_ROOT/usr/bin/swift-click"
install -m 0644 release/linux/swift-click.desktop "$PACKAGE_ROOT/usr/share/applications/swift-click.desktop"
install -m 0644 swift_click/resources/assets/app-mark.png \
    "$PACKAGE_ROOT/usr/share/icons/hicolor/128x128/apps/swift-click.png"
install -m 0644 LICENSE "$PACKAGE_ROOT/usr/share/doc/swift-click/copyright"

rm -f "$DEB" "$DEB.sha256"
dpkg-deb --build --root-owner-group "$PACKAGE_ROOT" "$DEB"
dpkg-deb --info "$DEB"
sha256sum "$DEB" > "$DEB.sha256"
echo "Built $DEB"
