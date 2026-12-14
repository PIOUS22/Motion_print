# Motion Print - User Manual

## 1. Concepts you must know
* **Pending / Printing / Submitted / Unverified / Printed / Failed / Cancelled** - see the colour legend in Page Tracker.
* A page becomes **Printed** only when *you* confirm it (or if you switch on auto-confirm in Settings, which trusts the driver).
* When Windows reports a job finished, pages become **Unverified**. A dialog asks you to confirm after you look at the output.
* Motion Print never reprints Unverified pages by itself and warns before any duplicate print.

## 2. Getting started
1. **PDF Library -> Import PDF(s)**. Large files (20,000+ pages) import in seconds; pages are not loaded into memory.
2. Moved or changed files are flagged (MISSING / MODIFIED). Use *Locate moved file* or *Accept changed file*.
3. Select a bookmark and press *Print selected chapter* to jump to Normal Printing with that range.

## 3. Normal Printing
Enter ranges like `1-500, 650-1000, 1500-end` (descending ranges such as `10-1` give a custom sequence).
Choose odd/even/reverse, printer, single/double-sided, copies, pages per side (1/2/4/8), paper, margins, scaling.
*Test print* sends only the first page and changes no status. Printing a page that is already Printed/Unverified asks you what to do.

## 4. Book Printing
1. Choose the document, book size (A4/A5/A6/Letter/Custom). The sheet paper is suggested (A5 book -> A4 landscape, 2 pages per side).
2. Pick binding (left / right), signature size (whole book, 4, 8, 16, 24, 32, custom multiple of 4), optional covers, extra blank pages, margins, scaling.
3. **Generate / verify plan** - imposition is calculated and verified automatically (every page exactly once, facing pages correct).
4. Use the **Sheet preview** to inspect every front/back side: original page numbers, blanks, spine line, binding.
5. Select signature rows and press **Print selected signatures** (automatic duplex) or choose *Manual duplex* in the Duplex box.
6. **Manual duplex assistant**: Print fronts -> reload paper -> Print backs -> confirm. Use *Test print* first to settle "reverse order" and "rotate 180 deg".
7. *Export imposed PDF* saves the print-ready sheet PDF; *Cover && spine tool* calculates spine width and creates a cover spread.
Notes: booklets are always 2 pages per side (4 per sheet). The default flip edge for booklets is **short edge**.
Margins smaller than your printer's unprintable area (usually 4-6 mm) will be clipped.

## 5. Page Tracker
Pages are shown in groups of 100. Click, Ctrl-click, Shift-click or drag to select; click a group title to select the group.
Use the buttons to mark selection Printed/Failed/Cancelled/Pending/Unverified, or *Retry selected pages*.
Tick colours under *Highlight* to filter; type a page number and *Go to page*. Each page keeps its full history.

## 6. Batch Manager
Create page batches (e.g. 100 pages) or signature batches. Print, pause/resume, retry failed, cancel, view history. A batch is
"Completed" only when all of its pages are confirmed Printed.

## 7. Recovery
If the computer or app stops during printing, the next start shows a summary: confirmed pages (kept), Unverified (check these), pending.
You decide what to do. If the job is still in the Windows queue Motion Print watches it again.

## 8. Reports and History
Print History lists every job with live confirmed/unverified/failed counts. Reports: daily, weekly, monthly, document-wise -> PDF / CSV / XLSX.

## 9. Printer feedback and the status vocabulary
The same screens work on Windows (Print Spooler) and Linux (CUPS). What each level means:

| Level | Where you see it | Meaning |
|---|---|---|
| Submitted | page status / job "Submitted to printer system" | Motion Print handed the job to Windows/CUPS. |
| Accepted | job "Accepted by spooler" | The spooler knows the job (queued/spooling). |
| Completed | job "Completed at job level" | The spooler says it finished. **Not** proof of paper. |
| Unverified | page status (yellow) | Job-level completion or an uncertain state. Needs you. |
| Physically confirmed | page status **Printed** (green) | Only you (or the optional auto-confirm setting) set this. |

Windows can report: queued, printing, pages printed (some drivers), finished, paused, deleted, offline, paper out, user intervention.
CUPS can report: pending, held, processing, stopped, completed, cancelled, aborted, and printer reasons such as out of paper, jam, door open, offline,
toner; impression counts only on some drivers. Neither can see a sheet physically leave the printer. USB and network printers behave the same through CUPS.

Linux problems are shown in plain words: CUPS service not running (how to start it), permission denied (how to fix), missing printers.
Linux duplex: choose the flip edge in Book Printing; if the test print shows the back upside-down enable *Invert flip edge* in Settings.

## 10. Safety
Automatic database backups (Settings), integrity check at startup, versioned database migrations with a backup before each, one running instance only, WAL journaling with full sync on every change. Run `motionprint --selftest` to check an installation.
