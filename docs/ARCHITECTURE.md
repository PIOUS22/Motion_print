# Motion Print - Architecture, Schema and Roadmap

## Modules (all under `motionprint/`)
| Module | File | Responsibility |
|---|---|---|
| Database Manager | `db.py` | SQLite (WAL, synchronous=FULL), per-thread connections, nested transactions, backups, integrity check |
| PDF Manager | `pdfmgr.py` | Import (no page loaded into RAM), bookmarks/chapters, moved/modified file detection, previews |
| Page Tracking Engine | `tracker.py` | Per-page status, history, "confirmed pages are never overwritten by automatic sources" |
| Booklet Imposition Engine | `imposition.py`, `layout.py` | Pure-Python imposition + verification; PyMuPDF renders imposed sides (same code for preview, printing, export) |
| Signature / book plans | `bookplan.py` | Plans, signatures, physical sheet sides and the page<->sheet mapping in SQLite |
| Batch Manager | `batches.py` | Page batches and signature batches with derived status |
| Print Engine | `engine.py`, `controller.py` | Background worker renders sides and prints via QPrinter; controller owns the status state machine |
| Printing interface | `printing/base.py` | Platform-independent `PrintBackend` (printers, status, jobs, control, file submit) with normalised job states |
| WindowsPrintBackend | `printing/windows.py` | Print Spooler via pywin32; printing through Qt/GDI |
| LinuxPrintBackend | `printing/linux.py` | CUPS via pycups (cups-client CLI fallback); hands CUPS the imposed vector PDF |
| Backend factory | `printing/factory.py` | Detects the OS and initialises the right backend; NullBackend explains what is missing |
| Printer Monitor | `monitor.py` | Backend-independent watcher: spooled / printing / paused / error / completed / deleted / aborted |
| Updates | `updater.py`, `db.py` | Schema migrations (backup first), optional manifest update check |
| Self-test | `selftest.py` | `motionprint --selftest` for any installation |
| Recovery Manager | `recovery.py` | Crash detection, marks uncertain pages Unverified, reports, re-attaches to still-queued jobs |
| Report Generator | `reports.py` | Daily/weekly/monthly/document reports -> PDF, CSV, XLSX |
| Covers | `covers.py` | Spine width, cover spread PDF |
| UI | `ui/` | PySide6: 10 screens + dialogs, light/dark themes |

## Status state machine (the core accuracy rule)
```
pending -> printing -> submitted -> unverified -> printed
              |            |            ^             ^
              |            |            |   only the USER (or the optional auto-confirm setting)
              v            v            |
           failed      cancelled   spooler says "job finished" (NOT physical proof)
```
* `printing` = being rendered and sent to the spooler. `submitted` = handed to the spooler.
* Spooler completion produces **unverified**, never printed. A confirm dialog asks the user.
* Automatic code can never overwrite `printed`; only an explicit user action can.
* After a crash anything `printing`/`submitted` becomes `unverified`. Nothing is reprinted automatically.

## Database tables
documents, pdf_pages, bookmarks, page_status, page_history, printers, book_settings, book_signatures, physical_sheets
(original page <-> book page <-> sheet <-> side <-> left/right <-> signature <-> job), print_batches, print_jobs, job_pages,
print_history, recovery_sessions, settings. See `db.py` for the exact DDL.

## Cross-platform notes
* Windows prints raster pages through Qt (GDI spooler). Linux sends a finished vector PDF to CUPS (`print-scaling=fit`, `sides=...`, `media=` matched to the printer's list).
* One SQLite schema (v2) on both platforms; data directory per OS (`config.user_data_root`), portable mode via `portable.flag`.
* Job states are normalised, so the controller/recovery logic is identical everywhere; only `printing/*` knows about Windows flags or IPP attributes.

## Roadmap status
1. PDF import/library/DB - done  2. Normal printing + page tracking - done  3. Windows spooler monitoring - done (needs real-printer validation)
4. Recovery + history - done  5. Booklet imposition - done (148 automated tests)  6. Signatures - done
7. Batches + manual duplex assistant - done  8. Reports/settings/UI - done  9. Testing + packaging - scripts provided (`build_exe.bat`)
