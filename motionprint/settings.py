from __future__ import annotations
import json

DEFAULTS = {
    "default_printer": "", "default_paper": "A4", "default_mode": "normal", "default_book_size": "A5",
    "default_signature": 16, "default_binding": "left", "duplex_default": "none",      # none | long | short
    "book_duplex": "auto", "book_flip_edge": "short", "default_batch_size": 100,
    "autosave_seconds": 10, "backup_enabled": True, "backup_hours": 6, "backup_keep": 14,
    "theme": "light", "confirm_before_print": True, "recovery_behavior": "ask",          # ask | quiet
    "auto_confirm_on_complete": False, "render_dpi": 300, "export_dir": "",
    "linux_fit_to_page": True, "linux_swap_flip": False, "github_repo": "", "check_updates": True, "last_app_version": "", "skipped_version": "", "last_update_check": "",
}


class Settings:
    def __init__(self, db):
        self.db = db

    def get(self, key):
        r = self.db.one("SELECT value FROM settings WHERE key=?", (key,))
        return json.loads(r[0]) if r else DEFAULTS.get(key)

    def set(self, key, value):
        self.db.execute("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                        (key, json.dumps(value)))
