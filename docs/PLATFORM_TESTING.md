# Platform support and what has actually been tested

"Supported" below means **tested**. Everything else is *expected to work but unverified* - please run the self-test on it.

## Verified so far (development sandbox)
| Item | Environment | Result |
|---|---|---|
| Full test suite (175 tests: imposition, page tracking, recovery, reports, migration, backends) | Ubuntu 24.04, Python 3.12, PySide6 6.12 | pass |
| Linux CUPS backend (pycups): printer list, status decoding, duplex detection, submit, job state, pause, resume, cancel, disabled-printer detection, **CUPS not running** | Ubuntu 24.04 + real CUPS 2.4 + cups-pdf queue | pass |
| cups-client fallback backend (lp / lpstat) | same | pass |
| Booklet job end-to-end through CUPS (imposed vector PDF -> CUPS -> job completed -> pages Unverified, never Printed) | same | pass |
| Frozen app (PyInstaller) `--selftest` incl. CUPS job | same | pass |
| `.deb` installed with apt (dependencies resolved), launched under real X11 (Xvfb), `--selftest`, removed | Ubuntu 24.04 | pass |
| AppImage `--selftest` | Ubuntu 24.04 | pass |
| `.rpm` built; contents/requirements inspected | rpmbuild on Ubuntu 24.04 | **built, not installed anywhere** |
| Windows backend: spooler flag/state mapping unit tests | logic only | pass |

## NOT tested (no access) - do not assume these work
* Windows 10 / 11: the real Windows spooler (pywin32), `build_windows.bat`, `MotionPrint-Setup.exe`, the portable zip.
* Any physical printer (USB, network, duplex unit): paper-out, jam, offline, real duplex orientation.
* Fedora, openSUSE, Arch/Manjaro, Debian, Linux Mint, Pop!_OS installs. (Mint/Pop!_OS are Ubuntu based and should behave like Ubuntu.)
* Wayland sessions, KDE/GNOME specific behaviour, SELinux/AppArmor policies.
* Upgrade-over-previous-version of the installed packages.

## Known compatibility limits
* The Linux packages here were built on **Ubuntu 24.04 (glibc 2.39)**: they need a distro with glibc >= 2.39 (Ubuntu 24.04+, Debian 13+, Fedora 40+, Arch,
  openSUSE Tumbleweed). For older distros build on the oldest one you support: `packaging/linux/build_linux.sh` (the CI file uses Ubuntu 22.04, glibc 2.35).
* AppImages additionally need the host's FUSE2 (or run with `--appimage-extract-and-run`). Arch: `pacman -S fuse2`.
* Qt 6 needs `libxcb-cursor0` (Debian/Ubuntu) / `xcb-util-cursor` (Fedora) / `libxcb-cursor0` (openSUSE) / `xcb-util-cursor` (Arch) on X11.
* Printers are **only usable through a configured CUPS queue**. The CUPS service must run and your user needs permission to print.

## How to test a new machine in 1 minute
```
motionprint --selftest                      # checks Qt, database, imposition, PDF, CUPS/Windows spooler, PDF-file job
motionprint --selftest --print-test "My Printer Name"    # also sends a real 2-page job and prints the job states it sees
motionprint --selftest --json > report.json
```
Then print a 4-sheet booklet with duplex on your real printer and check front/back order and orientation before any large job.
For a distro matrix (needs docker/podman): `tools/test_in_containers.sh`. The CI workflow in `.github/workflows/build.yml` automates build + matrix (never run by the author).
