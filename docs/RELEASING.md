# Releasing: GitHub -> all platforms -> users are notified

## One-time setup (about 10 minutes)
1. Create a **public** GitHub repository (e.g. `yourname/motion-print`) and push this project to it.
   (Public matters: the installed app reads the release list without a login. Private repos cannot notify users.)
2. In the repo: *Settings -> Actions -> General -> Workflow permissions -> Read and write permissions*.
3. That is all. The release workflow stamps your repository name into the built programs automatically, so installed copies know where to look.
   (For a manual/local build set it in `motionprint/config.py` -> `GITHUB_REPO`, or in the app: Settings -> GitHub repository.)

## Every update (one command)
```
tools/release.sh 1.3.0 "What changed, in one line"
```
It runs the tests, stamps the version, commits, tags `v1.3.0` and pushes. GitHub Actions (`.github/workflows/release.yml`) then:
1. builds **Windows** `MotionPrint-Setup.exe` + `MotionPrint-Portable-win64.zip` and self-tests the exe;
2. builds **Linux** `.deb`, `.rpm`, `AppImage` (on Ubuntu 22.04 for broad glibc compatibility);
3. installs the Linux packages in clean Ubuntu / Debian / Fedora / openSUSE / Arch containers and runs `motionprint --selftest`;
4. only if everything passed, publishes one GitHub Release with all files + `SHA256SUMS.txt` and auto-generated notes.
If any step fails nothing is published and nobody is notified. Fix, then tag again (`v1.3.1`).
Manual alternative: GitHub -> Actions -> *release* only runs on tags, so push a tag to trigger it. Day-to-day pushes run `ci.yml` (tests on Linux + Windows).

## What users see
* Installed apps check GitHub at start-up and every 6 hours (Settings can switch this off). Only the public Releases API is contacted; no personal data is sent.
* A newer version shows an orange **"Update X available"** button in the sidebar and a dialog with the release notes:
  *Download and verify* (picks the right file for **this** installation: Setup, portable zip, .deb, .rpm or AppImage, checks its SHA-256),
  *Release page*, *Remind me later*, *Skip this version*.
* Installing is always the user's decision: Windows Setup can be launched from the dialog (upgrades in place); on Linux the dialog shows the exact
  `sudo apt/dnf/zypper install ...` command. Data is kept; the database is backed up before migrations.
* Pre-releases and drafts never notify. Mark a release "pre-release" on GitHub to test without notifying anyone.

## Honest status
The workflows and Windows scripts were written but **never executed** by the author (no GitHub runner or Windows machine was available). Expect to fix small
things on the first run (tool versions, runner images). The update logic itself is unit-tested with simulated GitHub responses, including checksum
mismatch, draft/pre-release handling and per-installation asset choice; it has not talked to the real GitHub API yet - do a first release and check
that an older installed copy shows the notification.
