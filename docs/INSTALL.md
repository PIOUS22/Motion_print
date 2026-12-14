# Installing Motion Print

User data is kept outside the program folder, so installing/updating/uninstalling never deletes your history:
* Windows: `%APPDATA%\MotionPrint`    * Linux: `~/.local/share/motionprint` (or `$XDG_DATA_HOME/motionprint`)
* Portable mode: a file named `portable.flag` next to the program (or `motionprint --portable`) keeps everything in `./data`.
* v1.0 users on Linux: the old `~/.motionprint` folder is copied automatically on first start (the original stays untouched).

## Windows 10 / 11 (64-bit)  *(packages built by `packaging\windows\build_windows.bat` - see PLATFORM_TESTING.md: not yet tested by the author)*
* **MotionPrint-Setup.exe** - run it; same installer upgrades in place. Start menu + optional desktop icon.
* **MotionPrint-Portable-win64.zip** - unzip anywhere (USB stick), run `MotionPrint.exe`. Data stays in the `data` folder next to it.
* Printers: install them in Windows as usual. Motion Print uses the Windows Print Spooler.

## Linux
Needs a working CUPS: `systemctl status cups` must be active, and your printer must exist in "Printers" settings (or http://localhost:631).
If CUPS refuses with "forbidden": `sudo usermod -aG lpadmin $USER` and log in again.

| Distro family | Package | Install |
|---|---|---|
| Ubuntu, Linux Mint, Pop!_OS, Debian | `motionprint_1.2.0_amd64.deb` | `sudo apt install ./motionprint_1.2.0_amd64.deb` |
| Fedora | `motionprint-1.2.0-1.x86_64.rpm` | `sudo dnf install ./motionprint-1.2.0-1.x86_64.rpm xcb-util-cursor libxkbcommon-x11` |
| openSUSE | same .rpm | `sudo zypper install ./motionprint-1.2.0-1.x86_64.rpm libxcb-cursor0 libxkbcommon-x11-0` |
| Arch, Manjaro, any other | `MotionPrint-1.2.0-x86_64.AppImage` | `chmod +x MotionPrint-*.AppImage && ./MotionPrint-*.AppImage` (needs `fuse2`; Arch: `sudo pacman -S cups python-pycups fuse2 xcb-util-cursor`) |

Optional but recommended for richer monitoring: `python3-cups` is bundled; the fallback uses `cups-client` (`lp`, `lpstat`).
Verify: `motionprint --selftest`.  Uninstall: `sudo apt remove motionprint` / `sudo dnf remove motionprint` / delete the AppImage.

## From source (all platforms)
```
python3 -m venv --system-site-packages .venv      # Linux: keeps the distro's python3-cups visible
. .venv/bin/activate   (Windows: .venv\Scripts\activate)
pip install -r requirements.txt
python main.py
```
Linux system packages for source use: Debian/Ubuntu `sudo apt install python3-cups libcups2-dev cups-client libxcb-cursor0`;
Fedora `sudo dnf install python3-cups cups-client xcb-util-cursor`; Arch `sudo pacman -S python-pycups cups xcb-util-cursor`;
openSUSE `sudo zypper install python3-pycups cups-client libxcb-cursor0`.

## Building the packages yourself
* Windows: `packaging\windows\build_windows.bat` -> `dist\packages\MotionPrint-Setup.exe` and `MotionPrint-Portable-win64.zip` (Inno Setup needed for the installer).
* Linux: `packaging/linux/build_linux.sh [deb] [rpm] [appimage]` -> `dist/packages/`. Build on the oldest distro you want to support.

## Updating
Installed copies notify you of new GitHub releases (sidebar button + dialog) and can download and verify the right package. See `docs/RELEASING.md`.
Install the new package over the old one (all packages keep your data). Before an existing database is migrated Motion Print makes a backup in `backups/`
(`pre_migration_...`, `upgrade_from_...`). Interrupted printing is recovered the same way on both platforms (recovery summary at next start).
