#!/usr/bin/env bash
# Build the Linux bundle and the .deb, .rpm and AppImage packages.   Usage: packaging/linux/build_linux.sh [deb] [rpm] [appimage]
# Build on the OLDEST distribution you want to support (glibc compatibility): e.g. Ubuntu 22.04 / Debian 12.
# Build deps (Debian/Ubuntu): sudo apt install python3-venv python3-dev python3-cups libcups2-dev dpkg-dev rpm file
#                  (Fedora):  sudo dnf install python3-devel python3-cups cups-devel rpm-build
set -euo pipefail
cd "$(dirname "$0")/../.."
ROOT=$PWD; VER=$(python3 -c "from motionprint.config import APP_VERSION as v; print(v)")
TARGETS=("$@"); [ ${#TARGETS[@]} -eq 0 ] && TARGETS=(deb rpm appimage)
if [ ! -d dist/MotionPrint ]; then
  # --system-site-packages so the distro's python3-cups (compiled against the system libcups) is bundled
  python3 -m venv --system-site-packages .venv-linux
  . .venv-linux/bin/activate
  pip install -q -r requirements-dev.txt
  python -m pytest tests -q -x --ignore=tests/test_scale.py
  pyinstaller --noconfirm --clean MotionPrint.spec
fi
mkdir -p dist/packages
for t in "${TARGETS[@]}"; do bash "$ROOT/packaging/linux/make_$t.sh" "$ROOT/dist/MotionPrint" "$VER" "$ROOT/dist/packages"; done
ls -la dist/packages
