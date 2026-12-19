#!/bin/sh
# Builds Irisflow.app for macOS on Apple silicon (arm64), on Linux.
#
#   tools/macos/build_macos.sh [build-dir]
#
# The app bundles a relocatable CPython (python-build-standalone, the builds uv uses), the macOS wheels
# of every dependency pinned to the locally tested versions, and the app with its built screen. Its
# executable is a small script that starts the server in the background (it stops by itself 10 minutes
# after the last Irisflow page is closed) and opens the browser. The result is a zip in dist/.
# Not signed or notarized: see tools/macos/README_macos.txt for the first start. R is not included.
set -eu

ROOT=$(cd "$(dirname "$0")/../.." && pwd)
BUILD=${1:-$ROOT/build/macos}
PBS_TAG=${PBS_TAG:-20261201}
PBS_FILE=${PBS_FILE:-cpython-3.12.16+20261201-aarch64-apple-darwin-install_only.tar.gz}
VERSION=$(sed -n 's/^__version__ = "\(.*\)"/\1/p' "$ROOT/backend/cytowb/__init__.py")
PIP="$ROOT/.venv/bin/python -m pip"
[ -f "$ROOT/backend/cytowb/static/index.html" ] || { echo "build the screen first: cd frontend && npm run build" >&2; exit 1; }

echo "Irisflow $VERSION (macOS arm64) -> $BUILD"
mkdir -p "$BUILD/downloads/wheels" "$BUILD/pure" "$ROOT/dist"
APP="$BUILD/Irisflow.app"
rm -rf -- "$APP"
RES="$APP/Contents/Resources"
mkdir -p "$APP/Contents/MacOS" "$RES/app"

# 1. Python, checked against the SHA256SUMS of the release
TGZ="$BUILD/downloads/$PBS_FILE"
URL="https://github.com/astral-sh/python-build-standalone/releases/download/$PBS_TAG"
[ -f "$TGZ" ] || curl -sSfL -o "$TGZ" "$URL/$(printf %s "$PBS_FILE" | sed 's/+/%2B/')"
[ -f "$BUILD/downloads/SHA256SUMS-$PBS_TAG" ] || curl -sSfL -o "$BUILD/downloads/SHA256SUMS-$PBS_TAG" "$URL/SHA256SUMS"
(cd "$BUILD/downloads" && grep " $PBS_FILE\$" "SHA256SUMS-$PBS_TAG" | sha256sum -c -)
tar -xzf "$TGZ" -C "$RES"          # -> Resources/python/bin/python3 ...
SITE="$RES/python/lib/python3.12/site-packages"

# 2. macOS wheels (arm64), pinned to the versions tested on Linux
"$ROOT/.venv/bin/python" -m pip freeze --exclude-editable | grep -viE '^(pytest|httpx|httpcore|iniconfig|pluggy|certifi|sniffio|pygments|uvloop|httptools|watchfiles|websockets)==' > "$BUILD/constraints.txt"
REQ="$BUILD/requirements.txt"
# pacmap is left out on macOS: its faiss-cpu wheel needs macOS 15, which would raise the oldest macOS of the whole app
# (the oldest macOS is taken from the wheels below). PaCMAP then answers "library not installed" there.
cat "$ROOT/backend/requirements.txt" "$ROOT/backend/requirements-advanced.txt" | grep -vE '^(pytest|httpx|pacmap|faiss-cpu)==' > "$REQ"
PLAT="--platform macosx_11_0_arm64 --platform macosx_12_0_arm64 --platform macosx_13_0_arm64 --platform macosx_14_0_arm64 --platform macosx_10_9_universal2 --platform macosx_10_13_universal2 --platform macosx_11_0_universal2"
# FlowIO publishes no wheel, only its source; it is pure Python, so a wheel for every platform is made here
FLOWIO=$(grep -i '^FlowIO==' "$REQ")
ls "$BUILD"/pure/flowio-*-py3-none-any.whl >/dev/null 2>&1 || $PIP wheel -q --no-deps "$FLOWIO" -w "$BUILD/pure"
ls "$BUILD"/pure/flowio-*-py3-none-any.whl >/dev/null   # fails if the wheel is not pure Python any more
# shellcheck disable=SC2086
$PIP download -q --only-binary=:all: $PLAT --python-version 3.12 --implementation cp --abi cp312 --abi abi3 --abi none \
    --find-links "$BUILD/pure" -r "$REQ" -c "$BUILD/constraints.txt" -d "$BUILD/downloads/wheels"
"$ROOT/.venv/bin/python" "$ROOT/tools/check_wheels.py" macos "$BUILD/downloads/wheels" "$BUILD/pure"
# shellcheck disable=SC2086
$PIP install -q --no-index --find-links "$BUILD/downloads/wheels" --find-links "$BUILD/pure" --only-binary=:all: $PLAT --python-version 3.12 --implementation cp \
    --abi cp312 --abi abi3 --abi none --upgrade --target "$SITE" -r "$REQ" -c "$BUILD/constraints.txt"
rm -rf -- "$SITE/bin"
find "$SITE" -mindepth 2 -type d -name tests -prune -exec rm -rf -- {} +   # the libraries' test suites (not needed)
# the oldest macOS every wheel supports
MINOS=$(ls "$BUILD/downloads/wheels" | sed -n 's/.*macosx_\([0-9]*\)_\([0-9]*\)_\(arm64\|universal2\).*/\1.\2/p' | sort -t. -k1,1n -k2,2n | tail -1)
MINOS=${MINOS:-11.0}

# 3. The app (with the built screen), the read-me, the launcher, the icon and Info.plist
cp -r "$ROOT/backend/cytowb" "$RES/app/cytowb"
find "$RES/app" -name __pycache__ -type d -prune -exec rm -rf -- {} +
cp "$ROOT/README.md" "$RES/README.md"
(cd "$ROOT" && git rev-parse --short HEAD 2>/dev/null || echo unknown) > "$RES/app/BUILD"
cp "$ROOT/tools/macos/Irisflow.sh" "$APP/Contents/MacOS/Irisflow"
chmod 755 "$APP/Contents/MacOS/Irisflow"
"$ROOT/.venv/bin/python" -c "
from PIL import Image
im = Image.open('$ROOT/frontend/public/logo.png').convert('RGBA').resize((1024, 1024), Image.LANCZOS)
im.save('$RES/irisflow.icns')
"
sed -e "s/@VERSION@/$VERSION/g" -e "s/@MINOS@/$MINOS/g" "$ROOT/tools/macos/Info.plist" > "$APP/Contents/Info.plist"

# 4. Zip (keeps the symbolic links and the executable bits of the bundle)
OUT="$ROOT/dist/Irisflow-$VERSION-macos-arm64.zip"
rm -f -- "$OUT"
cp "$ROOT/tools/macos/README_macos.txt" "$BUILD/README_macos.txt"
(cd "$BUILD" && zip -q -r -y -9 "$OUT" Irisflow.app README_macos.txt)
echo "minimum macOS: $MINOS"
ls -la "$OUT"
sha256sum "$OUT"
