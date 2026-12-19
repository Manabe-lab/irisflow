"""Checks the wheels downloaded for another platform (used by the Windows / macOS build scripts).

    python tools/check_wheels.py windows|macos <wheel-dir> [<wheel-dir> ...]

`pip download --platform` evaluates the environment markers of the dependencies on the computer that
runs it (Linux), so a package that is needed only on Windows or only on macOS is silently left out.
This reads the metadata of every wheel, evaluates the markers for the target platform, and fails
when a required package is missing or a wheel is built for another platform.
"""
from __future__ import annotations

import re
import sys
import zipfile
from pathlib import Path

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

TARGETS = {
    "windows": ({"sys_platform": "win32", "platform_system": "Windows", "os_name": "nt", "platform_machine": "AMD64"}, r"(win_amd64|none-any)\.whl$"),
    "macos": ({"sys_platform": "darwin", "platform_system": "Darwin", "os_name": "posix", "platform_machine": "arm64"}, r"(macosx_\d+_\d+_(arm64|universal2)|none-any)\.whl$"),
}


def main() -> int:
    env, binary = TARGETS[sys.argv[1]]
    env = {"python_version": "3.12", "python_full_version": "3.12.10", "implementation_name": "cpython",
           "platform_python_implementation": "CPython", "platform_release": "", "platform_version": "", "extra": "", **env}
    wheels = [w for d in sys.argv[2:] for w in sorted(Path(d).glob("*.whl"))]
    names = {canonicalize_name(w.name.split("-")[0]) for w in wheels}
    missing, foreign = set(), [w.name for w in wheels if not re.search(binary, w.name)]
    for w in wheels:
        with zipfile.ZipFile(w) as z:
            meta = next(n for n in z.namelist() if n.endswith(".dist-info/METADATA"))
            for line in z.read(meta).decode("utf-8", "replace").splitlines():
                if line.startswith("Requires-Dist:"):
                    r = Requirement(line.split(":", 1)[1].strip())
                    if (r.marker is None or r.marker.evaluate(env)) and canonicalize_name(r.name) not in names:
                        missing.add(f"{r.name} (needed by {w.name.split('-')[0]})")
    for m in sorted(missing):
        print("missing:", m)
    for f in foreign:
        print("built for another platform:", f)
    print(f"{len(wheels)} wheels checked for {sys.argv[1]}: {'ok' if not missing and not foreign else 'NOT ok'}")
    return 1 if missing or foreign else 0


if __name__ == "__main__":
    raise SystemExit(main())
