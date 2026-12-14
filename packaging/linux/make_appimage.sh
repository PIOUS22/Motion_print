#!/usr/bin/env bash
# make_appimage.sh <bundle_dir> <version> <out_dir>   (downloads appimagetool if it is not on PATH)
set -euo pipefail
B=$(realpath "$1"); V=$2; OUT=$3; HERE=$(cd "$(dirname "$0")" && pwd); ROOT=$HERE/../..
A=$(mktemp -d)/MotionPrint.AppDir; mkdir -p "$A/usr/lib" "$A/usr/share/applications" "$OUT"
cp -a "$B" "$A/usr/lib/motionprint"
cat > "$A/AppRun" <<'RUN'
#!/bin/sh
HERE="$(dirname "$(readlink -f "$0")")"
exec "$HERE/usr/lib/motionprint/MotionPrint" "$@"
RUN
chmod +x "$A/AppRun"
cp "$HERE/motionprint.desktop" "$A/motionprint.desktop"; cp "$HERE/motionprint.desktop" "$A/usr/share/applications/"
sed -i 's/^Exec=.*/Exec=MotionPrint %U/' "$A/motionprint.desktop"
python3 -c "
from PIL import Image; Image.open('$ROOT/assets/logo_icon.png').resize((256,256)).save('$A/motionprint.png')"
cp "$A/motionprint.png" "$A/.DirIcon"
TOOL=$(command -v appimagetool || true)
if [ -z "$TOOL" ]; then
  TOOL=/tmp/appimagetool-x86_64.AppImage
  [ -x "$TOOL" ] || { curl -fsSL -o "$TOOL" https://github.com/AppImage/appimagetool/releases/download/continuous/appimagetool-x86_64.AppImage; chmod +x "$TOOL"; }
fi
ARCH=x86_64 APPIMAGE_EXTRACT_AND_RUN=1 "$TOOL" --no-appstream "$A" "$OUT/MotionPrint-${V}-x86_64.AppImage"
echo "built $OUT/MotionPrint-${V}-x86_64.AppImage"
