from __future__ import annotations
import os, sys
from pathlib import Path

APP_NAME = "Motion Print"
APP_VERSION = "1.2.0"
TAGLINE = "Smart Printing. Complete Control."
# GitHub "owner/name" that publishes the releases. CI rewrites this automatically (tools/set_version.py --repo); users can also set it in Settings.
GITHUB_REPO = "YOUR-GITHUB-USER/motion-print"
VIRTUAL_PRINTER = "Motion Print: Save as PDF file (no paper)"

# Page / sheet-side statuses. Order = compact code used by the page grid.
STATUSES = ["pending", "printing", "submitted", "unverified", "printed", "failed", "cancelled"]
STATUS_CODE = {s: i for i, s in enumerate(STATUSES)}
STATUS_LABEL = {
    "pending": "Pending", "printing": "Printing", "submitted": "Submitted",
    "unverified": "Unverified", "printed": "Printed", "failed": "Failed", "cancelled": "Cancelled",
}
STATUS_COLOR = {
    "pending": "#9aa3ad", "printing": "#2f80ed", "submitted": "#8e5bd9", "unverified": "#f2c94c",
    "printed": "#2e9e5b", "failed": "#e04646", "cancelled": "#f2994a",
}
STATUS_HELP = {
    "pending": "Not sent to the printer yet.",
    "printing": "Being rendered and sent to the Windows print spooler.",
    "submitted": "Handed to the spooler. Nothing is confirmed yet.",
    "unverified": "Printer/spooler reported the job finished (or the state is uncertain). Needs your confirmation.",
    "printed": "Confirmed printed (by you, or by auto-confirm if you enabled it).",
    "failed": "Printing failed.",
    "cancelled": "Job cancelled before the page was confirmed.",
}
ACTIVE_JOB_STATES = ("created", "rendering", "submitted", "spooled", "printing", "paused")
# job-level wording (page statuses are separate). "physically confirmed" is only ever a page/sheet status set by the user.
JOB_STATUS_LABEL = {
    "created": "Created", "rendering": "Preparing / sending", "submitted": "Submitted to printer system",
    "spooled": "Accepted by spooler", "printing": "Printing (spooler)", "paused": "Paused",
    "completed": "Completed at job level (not physically confirmed)", "failed": "Failed", "cancelled": "Cancelled",
    "interrupted": "Interrupted",
}


def resource_path(rel: str) -> Path:
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
    return base / rel


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def portable_root() -> Path | None:
    """Portable mode: a file named 'portable.flag' next to the executable (or MOTIONPRINT_PORTABLE=1) keeps all data in ./data."""
    base = Path(sys.executable).parent if is_frozen() else Path(__file__).resolve().parent.parent
    if (base / "portable.flag").exists() or os.environ.get("MOTIONPRINT_PORTABLE") == "1":
        return base / "data"
    return None


def user_data_root() -> Path:
    """Operating-system appropriate per-user data directory."""
    env = os.environ.get("MOTIONPRINT_HOME")
    if env:
        return Path(env)
    port = portable_root()
    if port:
        return port
    if os.name == "nt":
        return Path(os.environ.get("APPDATA", str(Path.home()))) / "MotionPrint"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "MotionPrint"
    return Path(os.environ.get("XDG_DATA_HOME", str(Path.home() / ".local" / "share"))) / "motionprint"


def data_dir() -> Path:
    p = user_data_root()
    legacy = Path.home() / ".motionprint"           # location used by v1.0 on Linux
    if os.name != "nt" and not p.exists() and legacy.exists() and not os.environ.get("MOTIONPRINT_HOME"):
        import shutil
        p.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(legacy, p)                  # copy (never move): the old folder stays as a safety copy
    for sub in ("", "backups", "logs", "exports"):
        (p / sub).mkdir(parents=True, exist_ok=True)
    return p
