"""Update notifications from GitHub Releases (both platforms).

* The installed app asks  https://api.github.com/repos/<owner>/<name>/releases/latest  (public repositories, no login, no telemetry).
* A newer, non-draft, non-prerelease version -> the user is notified; the matching package for THIS installation is picked
  (Windows Setup / portable zip, .deb, .rpm, AppImage). The download is verified against SHA256SUMS.txt from the release.
* Nothing is installed automatically: installing needs the user's decision (and admin rights for deb/rpm/Setup).
* User data lives outside the program folder and the database is backed up before migrations, so updating is safe.
"""
from __future__ import annotations
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

from . import config
from .config import APP_VERSION

API = "https://api.github.com/repos/{repo}/releases/latest"
REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")


class UpdateError(Exception):
    pass


@dataclass
class UpdateInfo:
    version: str
    tag: str
    notes: str
    page: str
    kind: str                          # installation kind used to choose the asset
    asset_name: str = ""
    asset_url: str = ""
    asset_size: int = 0
    sha256: str = ""
    published: str = ""
    assets: list = field(default_factory=list)


def parse_version(v: str) -> tuple:
    return tuple(int(x) for x in re.findall(r"\d+", v)[:4]) or (0,)


def is_newer(candidate: str, current: str = APP_VERSION) -> bool:
    a, b = parse_version(candidate), parse_version(current)
    n = max(len(a), len(b))
    return a + (0,) * (n - len(a)) > b + (0,) * (n - len(b))


def repo_from_settings(settings=None) -> str:
    repo = ((settings.get("github_repo") if settings else "") or config.GITHUB_REPO).strip()
    repo = re.sub(r"^https?://github\.com/", "", repo).strip("/")
    return repo if REPO_RE.match(repo) and not repo.upper().startswith("YOUR-") else ""


def install_kind() -> str:
    """windows-setup | windows-portable | deb | rpm | appimage | source"""
    if not config.is_frozen():
        return "source"
    if os.name == "nt":
        return "windows-portable" if config.portable_root() else "windows-setup"
    if os.environ.get("APPIMAGE"):
        return "appimage"
    exe = str(Path(sys.executable).resolve())
    if exe.startswith("/opt/motionprint"):
        if os.path.exists("/var/lib/dpkg/info/motionprint.list"):
            return "deb"
        if shutil.which("rpm") and subprocess.run(["rpm", "-q", "motionprint"], capture_output=True).returncode == 0:
            return "rpm"
    return "appimage"


def pick_asset(assets: list[dict], kind: str) -> dict | None:
    def find(pred):
        return next((a for a in assets if pred(a["name"])), None)
    return {
        "windows-setup": lambda: find(lambda n: n.lower().endswith("setup.exe")),
        "windows-portable": lambda: find(lambda n: "portable" in n.lower() and n.lower().endswith(".zip")),
        "deb": lambda: find(lambda n: n.endswith(".deb")),
        "rpm": lambda: find(lambda n: n.endswith(".rpm")),
        "appimage": lambda: find(lambda n: n.endswith(".AppImage")),
    }.get(kind, lambda: None)()


def install_hint(kind: str, path: str) -> str:
    return {
        "windows-setup": "Close Motion Print and run the downloaded Setup. It upgrades in place and keeps your data.",
        "windows-portable": "Close Motion Print, unzip over the old folder (keep the 'data' folder) and start it again.",
        "deb": f"Close Motion Print, then in a terminal:\n  sudo apt install '{path}'",
        "rpm": f"Close Motion Print, then in a terminal:\n  sudo dnf install '{path}'      (openSUSE: sudo zypper install '{path}')",
        "appimage": f"Close Motion Print, replace the old AppImage with this file and make it executable:\n  chmod +x '{path}'",
        "source": "Update your checkout (git pull) and reinstall requirements.",
    }.get(kind, "")


def _get(url: str, timeout: float, limit: int = 3_000_000) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": f"MotionPrint/{APP_VERSION}", "Accept": "application/vnd.github+json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read(limit)
    except urllib.error.HTTPError as e:
        if e.code == 404:
            raise UpdateError("No release found. Is the repository public and does it have a published release?")
        if e.code in (403, 429):
            raise UpdateError("GitHub rate limit reached. Try again later.")
        raise UpdateError(f"GitHub answered HTTP {e.code}")
    except (urllib.error.URLError, OSError) as e:
        raise UpdateError(f"Cannot reach GitHub ({getattr(e, 'reason', e)}). Check your internet connection.")


def parse_checksums(text: str) -> dict[str, str]:
    out = {}
    for line in text.splitlines():
        m = re.match(r"^([0-9a-fA-F]{64})\s+\*?(.+?)\s*$", line)
        if m:
            out[m.group(2)] = m.group(1).lower()
    return out


def check_for_updates(repo: str, current: str = APP_VERSION, kind: str | None = None, timeout: float = 10.0) -> UpdateInfo | None:
    """-> UpdateInfo when a newer release exists, None when up to date. Raises UpdateError with a readable message."""
    if not REPO_RE.match(repo or ""):
        raise UpdateError("GitHub repository is not configured (Settings -> Updates, format owner/name).")
    try:
        rel = json.loads(_get(API.format(repo=repo), timeout).decode("utf-8"))
    except ValueError:
        raise UpdateError("GitHub returned an unexpected answer.")
    if rel.get("draft") or rel.get("prerelease"):
        return None
    tag = str(rel.get("tag_name", ""))
    ver = tag.lstrip("vV")
    if not re.match(r"^\d+(\.\d+)*", ver) or not is_newer(ver, current):
        return None
    kind = kind or install_kind()
    assets = [{"name": a["name"], "url": a["browser_download_url"], "size": a.get("size", 0)} for a in rel.get("assets", [])]
    info = UpdateInfo(ver, tag, rel.get("body") or "", rel.get("html_url", ""), kind, published=rel.get("published_at", ""), assets=assets)
    a = pick_asset(assets, kind)
    if a:
        info.asset_name, info.asset_url, info.asset_size = a["name"], a["url"], a["size"]
        sums = next((x for x in assets if x["name"].upper().startswith("SHA256SUMS")), None)
        if sums:
            try:
                info.sha256 = parse_checksums(_get(sums["url"], timeout, 200_000).decode("utf-8", "replace")).get(a["name"], "")
            except UpdateError:
                pass
    return info


def download_asset(info: UpdateInfo, dest_dir: str, progress=None, cancelled=lambda: False) -> str:
    """Download to dest_dir and verify SHA-256. Raises UpdateError on any problem (a corrupt file is deleted)."""
    if not info.asset_url:
        raise UpdateError("This release has no package for your type of installation. Open the release page.")
    if not info.asset_url.startswith("https://"):
        raise UpdateError("Refusing a non-HTTPS download.")
    dest = Path(dest_dir); dest.mkdir(parents=True, exist_ok=True)
    path = dest / re.sub(r"[^A-Za-z0-9._-]", "_", info.asset_name)
    h = hashlib.sha256()
    req = urllib.request.Request(info.asset_url, headers={"User-Agent": f"MotionPrint/{APP_VERSION}"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r, open(path, "wb") as f:
            total = int(r.headers.get("Content-Length") or info.asset_size or 0)
            done = 0
            while True:
                chunk = r.read(1 << 20)
                if not chunk:
                    break
                if cancelled():
                    f.close(); path.unlink(missing_ok=True)
                    raise UpdateError("Download cancelled.")
                f.write(chunk); h.update(chunk); done += len(chunk)
                if progress:
                    progress(done, total)
    except (urllib.error.URLError, OSError) as e:
        path.unlink(missing_ok=True)
        raise UpdateError(f"Download failed: {getattr(e, 'reason', e)}")
    if info.sha256 and h.hexdigest() != info.sha256:
        path.unlink(missing_ok=True)
        raise UpdateError("The downloaded file does not match the published checksum and was deleted. Try again.")
    return str(path)


def note_startup_version(ctx) -> str | None:
    """Record the running version. Returns the previous version when the app was upgraded/downgraded since the last start
    (a database backup is taken in that case so the user can always go back)."""
    last = ctx.settings.get("last_app_version")
    ctx.settings.set("last_app_version", APP_VERSION)
    if last and last != APP_VERSION:
        ctx.db.backup(f"upgrade_from_{last}", keep=30)
        return last
    return None
