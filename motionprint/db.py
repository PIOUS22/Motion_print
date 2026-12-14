from __future__ import annotations
import datetime as dt
import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path

SCHEMA_VERSION = 2

# schema v2 (app 1.1): remember which print system handled a job + last spooler state seen
MIGRATIONS = {
    2: ["ALTER TABLE print_jobs ADD COLUMN backend TEXT", "ALTER TABLE print_jobs ADD COLUMN spooler_state TEXT"],
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS documents(
  id INTEGER PRIMARY KEY, uid TEXT UNIQUE NOT NULL, path TEXT NOT NULL, filename TEXT NOT NULL,
  file_size INTEGER, mtime REAL, quick_hash TEXT, page_count INTEGER NOT NULL, title TEXT, author TEXT,
  imported_at TEXT NOT NULL, last_opened TEXT, file_state TEXT NOT NULL DEFAULT 'ok', notes TEXT);

CREATE TABLE IF NOT EXISTS pdf_pages(
  doc_id INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE, page_no INTEGER NOT NULL,
  chapter TEXT, PRIMARY KEY(doc_id, page_no)) WITHOUT ROWID;

CREATE TABLE IF NOT EXISTS bookmarks(
  id INTEGER PRIMARY KEY, doc_id INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
  level INTEGER, title TEXT, page_no INTEGER, end_page INTEGER);

CREATE TABLE IF NOT EXISTS page_status(
  doc_id INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE, page_no INTEGER NOT NULL,
  status TEXT NOT NULL DEFAULT 'pending', attempts INTEGER NOT NULL DEFAULT 0,
  last_job_id INTEGER, updated_at TEXT, note TEXT, PRIMARY KEY(doc_id, page_no)) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS idx_ps_status ON page_status(doc_id, status);

CREATE TABLE IF NOT EXISTS page_history(
  id INTEGER PRIMARY KEY, doc_id INTEGER NOT NULL, page_no INTEGER NOT NULL, ts TEXT NOT NULL,
  old_status TEXT, new_status TEXT NOT NULL, source TEXT, job_id INTEGER, note TEXT);
CREATE INDEX IF NOT EXISTS idx_ph ON page_history(doc_id, page_no);

CREATE TABLE IF NOT EXISTS printers(
  id INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL, is_default INTEGER DEFAULT 0, duplex_supported INTEGER,
  last_status TEXT, last_seen TEXT, driver TEXT, port TEXT);

CREATE TABLE IF NOT EXISTS book_settings(
  id INTEGER PRIMARY KEY, doc_id INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
  name TEXT, settings_json TEXT NOT NULL, selection_spec TEXT, total_pages INTEGER, imposed_positions INTEGER,
  total_sheets INTEGER, blank_positions INTEGER, created_at TEXT NOT NULL);

CREATE TABLE IF NOT EXISTS book_signatures(
  id INTEGER PRIMARY KEY, book_id INTEGER NOT NULL REFERENCES book_settings(id) ON DELETE CASCADE,
  sig_no INTEGER NOT NULL, first_page INTEGER, last_page INTEGER, page_count INTEGER, sheet_count INTEGER,
  status TEXT NOT NULL DEFAULT 'pending', attempts INTEGER NOT NULL DEFAULT 0, UNIQUE(book_id, sig_no));

CREATE TABLE IF NOT EXISTS physical_sheets(
  id INTEGER PRIMARY KEY, book_id INTEGER NOT NULL REFERENCES book_settings(id) ON DELETE CASCADE,
  signature_id INTEGER REFERENCES book_signatures(id) ON DELETE CASCADE,
  sheet_no INTEGER NOT NULL, sig_sheet INTEGER, side TEXT NOT NULL, seq INTEGER NOT NULL,
  left_page INTEGER, right_page INTEGER, left_book INTEGER, right_book INTEGER,
  status TEXT NOT NULL DEFAULT 'pending', job_id INTEGER, updated_at TEXT);
CREATE INDEX IF NOT EXISTS idx_sheet_seq ON physical_sheets(book_id, seq);
CREATE INDEX IF NOT EXISTS idx_sheet_l ON physical_sheets(book_id, left_page);
CREATE INDEX IF NOT EXISTS idx_sheet_r ON physical_sheets(book_id, right_page);
CREATE INDEX IF NOT EXISTS idx_sheet_job ON physical_sheets(job_id);

CREATE TABLE IF NOT EXISTS print_batches(
  id INTEGER PRIMARY KEY, doc_id INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
  book_id INTEGER, mode TEXT NOT NULL, batch_no INTEGER, label TEXT, spec TEXT, sig_from INTEGER, sig_to INTEGER,
  settings_json TEXT, status TEXT NOT NULL DEFAULT 'pending', attempts INTEGER NOT NULL DEFAULT 0,
  created_at TEXT, updated_at TEXT);

CREATE TABLE IF NOT EXISTS print_jobs(
  id INTEGER PRIMARY KEY, token TEXT UNIQUE NOT NULL, doc_id INTEGER, doc_name TEXT, batch_id INTEGER, book_id INTEGER,
  printer_name TEXT, mode TEXT, label TEXT, status TEXT NOT NULL, settings_json TEXT, selection_spec TEXT,
  copies INTEGER DEFAULT 1, duplex_mode TEXT, total_pages INTEGER, total_units INTEGER, tracked INTEGER DEFAULT 1,
  force_reprint INTEGER DEFAULT 0, spooler_job_id INTEGER, attempts INTEGER DEFAULT 1, pages_printed INTEGER DEFAULT 0,
  confidence TEXT, error TEXT, created_at TEXT, started_at TEXT, submitted_at TEXT, finished_at TEXT);
CREATE INDEX IF NOT EXISTS idx_jobs_status ON print_jobs(status);

CREATE TABLE IF NOT EXISTS job_pages(
  job_id INTEGER NOT NULL, seq INTEGER NOT NULL, page_no INTEGER NOT NULL, PRIMARY KEY(job_id, seq)) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS idx_jp_page ON job_pages(page_no);

CREATE TABLE IF NOT EXISTS print_history(
  id INTEGER PRIMARY KEY, job_id INTEGER, doc_id INTEGER, filename TEXT, printer_name TEXT, print_date TEXT,
  started_at TEXT, finished_at TEXT, ranges TEXT, batch_info TEXT, signature_info TEXT, settings_json TEXT,
  attempts INTEGER, outcome TEXT, snapshot_json TEXT);

CREATE TABLE IF NOT EXISTS recovery_sessions(
  id INTEGER PRIMARY KEY, started_at TEXT, last_seen TEXT, ended_at TEXT, clean_exit INTEGER NOT NULL DEFAULT 0,
  pid INTEGER, app_version TEXT, notes TEXT);

CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT);
"""


def now() -> str:
    return dt.datetime.now().isoformat(timespec="seconds")


class Database:
    """SQLite wrapper: one connection per thread, WAL + synchronous=FULL, nested-safe transactions."""

    def __init__(self, path):
        self.path = Path(path)
        self._local = threading.local()
        c = self.conn
        ver = c.execute("PRAGMA user_version").fetchone()[0]
        has_tables = c.execute("SELECT COUNT(*) FROM sqlite_master WHERE name='documents'").fetchone()[0] > 0
        if ver > SCHEMA_VERSION:
            raise RuntimeError(f"This database was created by a newer Motion Print (schema {ver}). Update the application.")
        fresh = not has_tables
        if fresh:
            c.executescript(SCHEMA)
            ver = 1
        elif ver == 0:
            ver = 1
        if ver < SCHEMA_VERSION:
            if not fresh:
                self.backup(f"pre_migration_v{ver}_to_v{SCHEMA_VERSION}", keep=30)     # safety copy before touching an existing DB
            for v in range(ver + 1, SCHEMA_VERSION + 1):
                with self.tx():
                    for stmt in MIGRATIONS.get(v, []):
                        c.execute(stmt)
                    c.execute(f"PRAGMA user_version={v}")
        c.execute(f"PRAGMA user_version={SCHEMA_VERSION}")

    @property
    def conn(self) -> sqlite3.Connection:
        c = getattr(self._local, "c", None)
        if c is None:
            c = sqlite3.connect(str(self.path), timeout=20, isolation_level=None)
            c.row_factory = sqlite3.Row
            c.execute("PRAGMA journal_mode=WAL")
            c.execute("PRAGMA synchronous=FULL")
            c.execute("PRAGMA foreign_keys=ON")
            c.execute("PRAGMA busy_timeout=20000")
            self._local.c = c
        return c

    @contextmanager
    def tx(self):
        c = self.conn
        depth = getattr(self._local, "depth", 0)
        if depth:
            self._local.depth = depth + 1
            try:
                yield c
            finally:
                self._local.depth -= 1
            return
        c.execute("BEGIN IMMEDIATE")
        self._local.depth = 1
        try:
            yield c
            c.execute("COMMIT")
        except BaseException:
            try:
                c.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            raise
        finally:
            self._local.depth = 0

    def query(self, sql, params=()):
        return self.conn.execute(sql, params).fetchall()

    def one(self, sql, params=()):
        return self.conn.execute(sql, params).fetchone()

    def scalar(self, sql, params=(), default=None):
        r = self.conn.execute(sql, params).fetchone()
        return default if r is None or r[0] is None else r[0]

    def execute(self, sql, params=()):
        with self.tx() as c:
            return c.execute(sql, params)

    # ---- backups / integrity ----
    def integrity_ok(self) -> bool:
        try:
            return self.conn.execute("PRAGMA quick_check").fetchone()[0] == "ok"
        except sqlite3.Error:
            return False

    def backup(self, reason: str = "auto", keep: int = 14) -> Path:
        folder = self.path.parent / "backups"
        folder.mkdir(exist_ok=True)
        dest = folder / f"motionprint_{dt.datetime.now():%Y%m%d_%H%M%S}_{reason}.db"
        dst = sqlite3.connect(str(dest))
        try:
            self.conn.backup(dst)
        finally:
            dst.close()
        files = sorted(folder.glob("motionprint_*.db"))
        for old in files[:-keep] if keep > 0 else []:
            try:
                old.unlink()
            except OSError:
                pass
        return dest

    def list_backups(self):
        return sorted((self.path.parent / "backups").glob("motionprint_*.db"), reverse=True)

    @staticmethod
    def restore(backup_file, target_db):
        import shutil
        target_db = Path(target_db)
        for suffix in ("-wal", "-shm"):
            p = Path(str(target_db) + suffix)
            if p.exists():
                p.unlink()
        shutil.copy2(backup_file, target_db)
