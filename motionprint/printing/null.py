from __future__ import annotations
import sys
from .base import PrintBackend


class NullBackend(PrintBackend):
    """No spooler access. On Windows printing still works through Qt (without monitoring); elsewhere only PDF output."""
    name = "none"

    def __init__(self, reason="No print system detected", platform=None):
        self._reason = reason
        self.platform = platform or sys.platform

    @property
    def unavailable_reason(self):
        return self._reason

    @property
    def can_print(self):
        return self.platform.startswith("win")

    @property
    def limitations(self):
        return self._reason + " Without spooler feedback every sent page stays Submitted/Unverified until you confirm it."
