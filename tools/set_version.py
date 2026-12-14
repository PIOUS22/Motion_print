#!/usr/bin/env python3
"""Stamp a release version (and the GitHub repo) into the source.  Used by tools/release.sh and by CI.
   python tools/set_version.py 1.2.0 [--repo owner/name]"""
import pathlib, re, sys

root = pathlib.Path(__file__).resolve().parent.parent
args = sys.argv[1:]
if not args or not re.match(r"^\d+\.\d+\.\d+$", args[0]):
    sys.exit("usage: set_version.py X.Y.Z [--repo owner/name]")
ver = args[0]
cfg = root / "motionprint" / "config.py"
s = cfg.read_text()
s = re.sub(r'APP_VERSION = "[^"]*"', f'APP_VERSION = "{ver}"', s)
if "--repo" in args:
    repo = args[args.index("--repo") + 1]
    s = re.sub(r'GITHUB_REPO = "[^"]*"', f'GITHUB_REPO = "{repo}"', s)
cfg.write_text(s)
print("version set to", ver)
