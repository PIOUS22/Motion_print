from __future__ import annotations
import sys

from .null import NullBackend


def make_backend(force: str | None = None):
    """Detect the operating system and initialise the matching printing backend.
    force (for tests/diagnostics): 'windows' | 'cups' | 'cups-cli' | 'none'."""
    plat = sys.platform
    if force == "none":
        return NullBackend("Backend disabled")
    if force == "windows" or (force is None and plat.startswith("win")):
        try:
            from .windows import WindowsPrintBackend
            return WindowsPrintBackend()
        except ImportError:
            return NullBackend("pywin32 is not installed: printing works but the Windows spooler cannot be monitored.", "win32")
    if force in ("cups", "cups-cli") or (force is None and (plat.startswith("linux") or plat == "darwin")):
        from . import linux
        if force != "cups-cli":
            try:
                return linux.CupsBackend()
            except ImportError:
                pass
        try:
            return linux.CupsCliBackend()
        except ImportError:
            return NullBackend("CUPS is not installed. Install it (e.g. 'sudo apt install cups cups-client python3-cups', "
                               "'sudo dnf install cups python3-cups', 'sudo pacman -S cups python-pycups', "
                               "'sudo zypper install cups python3-pycups'). PDF-file output still works.", "linux")
    return NullBackend("No supported print system on this platform", plat)
