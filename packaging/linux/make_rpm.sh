#!/usr/bin/env bash
# make_rpm.sh <bundle_dir> <version> <out_dir>      (needs rpmbuild)
set -euo pipefail
B=$(realpath "$1"); V=$2; OUT=$3; HERE=$(cd "$(dirname "$0")" && pwd); ROOT=$HERE/../..
T=$(mktemp -d); mkdir -p "$T"/{BUILD,RPMS,SOURCES,SPECS,SRPMS}
python3 - "$ROOT/assets/logo_icon.png" "$T/motionprint.png" <<'PY'
import sys
from PIL import Image
Image.open(sys.argv[1]).resize((256, 256)).save(sys.argv[2])
PY
cat > "$T/SPECS/motionprint.spec" <<SPEC
Name:           motionprint
Version:        $V
Release:        1
Summary:        PDF print monitor and book printing manager
License:        Proprietary
BuildArch:      x86_64
AutoReqProv:    no
# cups client tools for the fallback backend; Qt xcb helper libs are named differently per distro, so they are documented in INSTALL.md
Requires:       cups-client
Recommends:     cups
%global debug_package %{nil}
%global __os_install_post %{nil}
%global _build_id_links none
%description
Motion Print tracks every page of very large PDFs, prints booklets and signatures, monitors the CUPS print queue
and recovers after interruptions. Pages are only marked printed after you confirm them.
%install
mkdir -p %{buildroot}/opt/motionprint %{buildroot}/usr/bin %{buildroot}/usr/share/applications %{buildroot}/usr/share/icons/hicolor/256x256/apps
cp -a "$B"/. %{buildroot}/opt/motionprint/
ln -s /opt/motionprint/MotionPrint %{buildroot}/usr/bin/motionprint
install -m644 "$HERE/motionprint.desktop" %{buildroot}/usr/share/applications/motionprint.desktop
install -m644 "$T/motionprint.png" %{buildroot}/usr/share/icons/hicolor/256x256/apps/motionprint.png
%files
/opt/motionprint
/usr/bin/motionprint
/usr/share/applications/motionprint.desktop
/usr/share/icons/hicolor/256x256/apps/motionprint.png
%post
command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database -q /usr/share/applications || :
command -v gtk-update-icon-cache >/dev/null 2>&1 && gtk-update-icon-cache -q -t /usr/share/icons/hicolor || :
SPEC
rpmbuild --quiet --define "_topdir $T" -bb "$T/SPECS/motionprint.spec"
mkdir -p "$OUT"; cp "$T"/RPMS/x86_64/*.rpm "$OUT/"; ls "$OUT"/*.rpm
