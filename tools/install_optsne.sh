#!/bin/sh
# opt-SNE (Belkina et al. 2019): the authors' program, built from source. It is not on PyPI.
#   usage: tools/install_optsne.sh /path/to/python      (needs git, cmake and g++)
# The source is taken at a fixed commit. One line of its setup.py is changed so that current CMake accepts the
# command line (it passed a bare "--"); the C++ program and the Python wrapper are used as they are.
set -e
PY="${1:?python to install into}"
COMMIT=c6d15e3d4c0372ea8e7f652014819c98354a3325
DIR="$(mktemp -d)"
git clone -q https://github.com/omiq-ai/Multicore-opt-SNE "$DIR/repo"
git -C "$DIR/repo" checkout -q "$COMMIT"
sed -i 's/                         self.cmake_args or "--",/                         *([self.cmake_args] if self.cmake_args else []),/' "$DIR/repo/setup.py"
grep -q 'if self.cmake_args else \[\]' "$DIR/repo/setup.py"
# CMake 4 refuses the old minimum version this source declares; this tells it to configure anyway (older CMake ignores it).
CMAKE_POLICY_VERSION_MINIMUM=3.5 "$PY" -m pip install "$DIR/repo"
"$PY" -c "from MulticoreTSNE import MulticoreTSNE; MulticoreTSNE(); print('opt-SNE: installed')"
