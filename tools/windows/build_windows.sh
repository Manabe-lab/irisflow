#!/bin/sh
# Builds the Windows versions of IrisFlow on Linux: an installer (IrisFlow-<version>-setup.exe) and a
# portable zip.
#
#   tools/windows/build_windows.sh [build-dir]
#
# No Windows machine is needed: the official Windows "embeddable" Python and the Windows wheels of every
# dependency (the versions of the local .venv) are downloaded and put next to the app; NSIS (makensis)
# turns the folder into a per-user installer that needs no administrator rights. Results go to dist/.
# R is not included: the standalone version runs without it.
#
# Needs: the project's .venv (for pip), the built screen (backend/cytowb/static: cd frontend && npm run build),
# curl, zip, unzip, and makensis. makensis can be unpacked without root:
#   apt-get download nsis nsis-common && for d in nsis*.deb; do dpkg-deb -x "$d" <dir>; done
# then set MAKENSIS=<dir>/usr/bin/makensis NSISDIR=<dir>/usr/share/nsis.
set -eu

ROOT=$(cd "$(dirname "$0")/../.." && pwd)
BUILD=${1:-$ROOT/build/windows}
PYVER=${PYVER:-3.12.10}                     # last 3.12 release with Windows binaries
PYZIP_SHA256=4acbed6dd1c744b0376e3b1cf57ce906f9dc9e95e68824584c8099a63025a3c3
MAKENSIS=${MAKENSIS:-makensis}
VERSION=$(sed -n 's/^__version__ = "\(.*\)"/\1/p' "$ROOT/backend/cytowb/__init__.py")
PIP="$ROOT/.venv/bin/python -m pip"
[ -f "$ROOT/backend/cytowb/static/index.html" ] || { echo "build the screen first: cd frontend && npm run build" >&2; exit 1; }

echo "IrisFlow $VERSION (Windows) -> $BUILD"
mkdir -p "$BUILD/downloads/python" "$BUILD/downloads/wheels" "$BUILD/pure" "$ROOT/dist"
STAGE="$BUILD/IrisFlow"
rm -rf -- "$STAGE"
mkdir -p "$STAGE/python" "$STAGE/app"

# 1. Python (embeddable package from python.org), checked against its known SHA-256
ZIP="$BUILD/downloads/python/python-$PYVER-embed-amd64.zip"
[ -f "$ZIP" ] || curl -sSfL -o "$ZIP" "https://www.python.org/ftp/python/$PYVER/python-$PYVER-embed-amd64.zip"
if [ "$PYVER" = 3.12.10 ]; then
    echo "$PYZIP_SHA256  $ZIP" | sha256sum -c -
fi
unzip -q "$ZIP" -d "$STAGE/python"
PTH=$(ls "$STAGE"/python/python3*._pth)
ZIPNAME=$(basename "$PTH" ._pth).zip
# where the embedded Python looks for modules: its own library, the packages, and the app
printf '%s\r\n' "$ZIPNAME" "." "Lib\\site-packages" "..\\app" "import site" > "$PTH"

# 2. Windows wheels of every dependency, pinned to the versions tested on Linux.
#    Test tools and the Linux-only extras of the local environment are left out of the pins.
"$ROOT/.venv/bin/python" -m pip freeze --exclude-editable | grep -viE '^(pytest|httpx|httpcore|iniconfig|pluggy|certifi|sniffio|pygments|uvloop|httptools|watchfiles|websockets)==' > "$BUILD/constraints.txt"
REQ="$BUILD/requirements.txt"
cat "$ROOT/backend/requirements.txt" "$ROOT/backend/requirements-advanced.txt" | grep -vE '^(pytest|httpx)==' > "$REQ"
# needed on Windows only (pip evaluates such conditions on this Linux computer and would leave them out;
# tools/check_wheels.py below finds any that are missing)
printf 'colorama\nwin32-setctime\n' >> "$REQ"
# FlowIO publishes no wheel, only its source; it is pure Python, so a wheel for every platform is made here
FLOWIO=$(grep -i '^FlowIO==' "$REQ")
ls "$BUILD"/pure/flowio-*-py3-none-any.whl >/dev/null 2>&1 || $PIP wheel -q --no-deps "$FLOWIO" -w "$BUILD/pure"
ls "$BUILD"/pure/flowio-*-py3-none-any.whl >/dev/null   # fails if the wheel is not pure Python any more
$PIP download -q --only-binary=:all: --platform win_amd64 --python-version 3.12 --implementation cp \
    --abi cp312 --abi abi3 --abi none --find-links "$BUILD/pure" -r "$REQ" -c "$BUILD/constraints.txt" -d "$BUILD/downloads/wheels"
"$ROOT/.venv/bin/python" "$ROOT/tools/check_wheels.py" windows "$BUILD/downloads/wheels" "$BUILD/pure"
$PIP install -q --no-index --find-links "$BUILD/downloads/wheels" --find-links "$BUILD/pure" --only-binary=:all: --platform win_amd64 --python-version 3.12 \
    --implementation cp --abi cp312 --abi abi3 --abi none --upgrade --target "$STAGE/python/Lib/site-packages" -r "$REQ" -c "$BUILD/constraints.txt"
rm -rf -- "$STAGE/python/Lib/site-packages/bin"
# the libraries' own test suites are not needed to run IrisFlow; removing them saves space and keeps
# paths well below Windows' 260-character limit
find "$STAGE/python/Lib/site-packages" -mindepth 2 -type d -name tests -prune -exec rm -rf -- {} +

# 3. The app (with the built screen), the read-me, the launcher and the icon
cp -r "$ROOT/backend/cytowb" "$STAGE/app/cytowb"
find "$STAGE/app" -name __pycache__ -type d -prune -exec rm -rf -- {} +
cp "$ROOT/README.md" "$STAGE/README.md"
(cd "$ROOT" && git rev-parse --short HEAD 2>/dev/null || echo unknown) > "$STAGE/app/BUILD"
sed 's/$/\r/' "$ROOT/tools/windows/IrisFlow.bat" > "$STAGE/IrisFlow.bat"   # Windows line endings
"$ROOT/.venv/bin/python" -c "
from PIL import Image
im = Image.open('$ROOT/frontend/public/logo.png').convert('RGBA')
im.save('$STAGE/irisflow.ico', sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
"

# 4. The installer
OUT="$ROOT/dist/IrisFlow-$VERSION-setup.exe"
"$MAKENSIS" -V2 -DVERSION="$VERSION" -DSTAGE="$STAGE" -DOUTFILE="$OUT" "$ROOT/tools/windows/irisflow.nsi"

# 5. The portable version: the same folder as a zip, plus a short how-to
sed 's/$/\r/' "$ROOT/tools/windows/README_portable.txt" > "$STAGE/README_portable.txt"
ZIPOUT="$ROOT/dist/IrisFlow-$VERSION-portable.zip"
rm -f -- "$ZIPOUT"
(cd "$BUILD" && zip -q -r -9 "$ZIPOUT" IrisFlow)
rm -f -- "$STAGE/README_portable.txt"

ls -la "$OUT" "$ZIPOUT"
sha256sum "$OUT" "$ZIPOUT"
