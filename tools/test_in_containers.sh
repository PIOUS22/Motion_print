#!/usr/bin/env bash
# Installs the built packages inside clean distro containers and runs `motionprint --selftest` (with a CUPS daemon + PDF queue
# where the distro offers one).  Requires docker or podman.   Usage: tools/test_in_containers.sh [dist/packages]
set -uo pipefail
PK=${1:-dist/packages}; ENG=$(command -v docker || command -v podman) || { echo "docker/podman not found"; exit 2; }
V=$(python3 -c "from motionprint.config import APP_VERSION as v; print(v)")
fail=0
run() {   # image  install-cmd
  echo "=================== $1"
  if $ENG run --rm -v "$PWD/$PK:/pk:ro" -e QT_QPA_PLATFORM=offscreen "$1" sh -c "$2 && motionprint --selftest"; then echo ">>> $1: OK"; else echo ">>> $1: FAILED"; fail=1; fi
}
DEB="apt-get update -qq && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq /pk/motionprint_${V}_amd64.deb python3-cups cups >/dev/null"
for i in ubuntu:22.04 ubuntu:24.04 debian:12 debian:13; do run $i "$DEB"; done
# Linux Mint / Pop!_OS / Zorin are Ubuntu-based: covered by the ubuntu images (the .deb is identical) but should be spot-checked on real installs.
RPM_F="dnf install -y -q /pk/motionprint-${V}-1.x86_64.rpm cups python3-cups xcb-util-cursor libxkbcommon-x11 libxcb mesa-libEGL mesa-libGL fontconfig >/dev/null"
for i in fedora:40 fedora:41; do run $i "$RPM_F"; done
run opensuse/tumbleweed "zypper -n --no-gpg-checks install -y /pk/motionprint-${V}-1.x86_64.rpm cups python3-cups libxcb-cursor0 libxkbcommon-x11-0 libEGL1 libGL1 fontconfig >/dev/null"
# Arch / Manjaro: no native package here - use the AppImage
run archlinux "pacman -Syu --noconfirm cups python-pycups fuse2 libxcb xcb-util-cursor libxkbcommon-x11 mesa fontconfig >/dev/null && APPIMAGE_EXTRACT_AND_RUN=1 ln -sf /pk/MotionPrint-${V}-x86_64.AppImage /usr/local/bin/motionprint"
exit $fail
