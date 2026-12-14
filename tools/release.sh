#!/usr/bin/env bash
# One command to publish a new version for ALL platforms:   tools/release.sh 1.2.0 "short release notes"
# It tests, stamps the version, commits, tags and pushes. GitHub Actions then builds Windows + Linux packages,
# runs the distro tests and publishes the GitHub Release. Installed copies are notified at their next check.
set -euo pipefail
cd "$(dirname "$0")/.."
VER=${1:?usage: tools/release.sh X.Y.Z "notes"}; NOTES=${2:-"Release $VER"}
[[ $VER =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || { echo "version must look like 1.2.0"; exit 1; }
git diff --quiet && git diff --cached --quiet || { echo "Commit or stash your changes first (or they are released with this tag)."; }
QT_QPA_PLATFORM=offscreen python3 -m pytest tests -q -x --ignore=tests/test_scale.py
python3 tools/set_version.py "$VER"
git add -A && git commit -m "Release $VER" && git tag -a "v$VER" -m "$NOTES" && git push && git push origin "v$VER"
echo "Pushed v$VER. Watch the build: GitHub -> Actions -> release. The Release page appears when it finishes."
