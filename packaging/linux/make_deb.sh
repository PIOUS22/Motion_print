#!/usr/bin/env bash
# make_deb.sh <bundle_dir> <version> <out_dir>
set -euo pipefail
B=$1; V=$2; OUT=$3; HERE=$(cd "$(dirname "$0")" && pwd); ROOT=$HERE/../..
P=$(mktemp -d)/motionprint_${V}_amd64
install -d "$P/DEBIAN" "$P/opt/motionprint" "$P/usr/bin" "$P/usr/share/applications" "$P/usr/share/icons/hicolor/256x256/apps" "$P/usr/share/doc/motionprint"
cp -a "$B"/. "$P/opt/motionprint/"
ln -s /opt/motionprint/MotionPrint "$P/usr/bin/motionprint"
install -m644 "$HERE/motionprint.desktop" "$P/usr/share/applications/motionprint.desktop"
python3 - "$ROOT/assets/logo_icon.png" "$P/usr/share/icons/hicolor/256x256/apps/motionprint.png" <<'PY'
import sys
from PIL import Image
Image.open(sys.argv[1]).resize((256, 256)).save(sys.argv[2])
PY
cp "$ROOT"/docs/*.md "$P/usr/share/doc/motionprint/"
SIZE=$(du -sk "$P" | cut -f1)
cat > "$P/DEBIAN/control" <<CTL
Package: motionprint
Version: $V
Section: utils
Priority: optional
Architecture: amd64
Installed-Size: $SIZE
Maintainer: Motion Print <noreply@example.invalid>
Depends: libc6 (>= 2.31), cups-client, libgl1, libegl1, libfontconfig1, libdbus-1-3, libxkbcommon0, libxkbcommon-x11-0, libxcb-cursor0, libxcb-icccm4, libxcb-image0, libxcb-keysyms1, libxcb-randr0, libxcb-render-util0, libxcb-shape0, libxcb-xinerama0, libxcb-xkb1
Recommends: cups
Description: PDF print monitor and book printing manager
 Motion Print tracks every page of very large PDFs, prints booklets and
 signatures, monitors the CUPS print queue and recovers after interruptions.
 Pages are only marked printed after you confirm them.
CTL
cat > "$P/DEBIAN/postinst" <<'PI'
#!/bin/sh
set -e
command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database -q /usr/share/applications || true
command -v gtk-update-icon-cache >/dev/null 2>&1 && gtk-update-icon-cache -q -t /usr/share/icons/hicolor || true
exit 0
PI
cp "$P/DEBIAN/postinst" "$P/DEBIAN/postrm"; chmod 755 "$P/DEBIAN/postinst" "$P/DEBIAN/postrm"
mkdir -p "$OUT"; dpkg-deb --build --root-owner-group "$P" "$OUT/motionprint_${V}_amd64.deb" >/dev/null
echo "built $OUT/motionprint_${V}_amd64.deb"
