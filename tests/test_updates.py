import hashlib, io, json
import pytest
from motionprint import updater
from motionprint.updater import UpdateError, UpdateInfo


def release(tag="v9.0.0", draft=False, pre=False, names=None):
    names = names or ["MotionPrint-Setup.exe", "MotionPrint-Portable-win64.zip", "motionprint_9.0.0_amd64.deb",
                      "motionprint-9.0.0-1.x86_64.rpm", "MotionPrint-9.0.0-x86_64.AppImage", "SHA256SUMS.txt"]
    return {"tag_name": tag, "draft": draft, "prerelease": pre, "body": "notes", "html_url": "https://github.com/o/r/releases/tag/" + tag,
            "published_at": "2026-12-20T10:00:00Z",
            "assets": [{"name": n, "browser_download_url": f"https://github.com/o/r/releases/download/{tag}/{n}", "size": 10} for n in names]}


def fake_get(rel, sums=""):
    def _get(url, timeout, limit=0):
        if url.endswith("/releases/latest"):
            if rel is None:
                raise UpdateError("No release found.")
            return json.dumps(rel).encode()
        return sums.encode()
    return _get


def test_versions_and_repo(monkeypatch):
    assert updater.is_newer("1.2.0", "1.1.0") and updater.is_newer("1.10", "1.9") and not updater.is_newer("1.1.0", "1.1.0")
    class S:
        def __init__(s, v): s.v = v
        def get(s, k): return s.v
    assert updater.repo_from_settings(S("https://github.com/foo/bar/")) == "foo/bar"
    # CI stamps the real repository into config.GITHUB_REPO before building, so pin both cases explicitly
    monkeypatch.setattr(updater.config, "GITHUB_REPO", "YOUR-GITHUB-USER/motion-print")
    assert updater.repo_from_settings(S("")) == ""                           # placeholder repo => updates disabled
    assert updater.repo_from_settings(S("bad repo name")) == ""
    monkeypatch.setattr(updater.config, "GITHUB_REPO", "PIOUS22/Motion_print")
    assert updater.repo_from_settings(S("")) == "PIOUS22/Motion_print"       # stamped by the release build
    assert updater.repo_from_settings(S("other/repo")) == "other/repo"        # user setting wins


@pytest.mark.parametrize("kind,expect", [("windows-setup", "MotionPrint-Setup.exe"), ("windows-portable", "MotionPrint-Portable-win64.zip"),
                                         ("deb", "motionprint_9.0.0_amd64.deb"), ("rpm", "motionprint-9.0.0-1.x86_64.rpm"),
                                         ("appimage", "MotionPrint-9.0.0-x86_64.AppImage")])
def test_asset_selection_per_installation(monkeypatch, kind, expect):
    h = hashlib.sha256(b"x").hexdigest()
    monkeypatch.setattr(updater, "_get", fake_get(release(), f"{h}  {expect}\n{'0' * 64}  other\n"))
    info = updater.check_for_updates("o/r", "1.1.0", kind)
    assert info.version == "9.0.0" and info.asset_name == expect and info.sha256 == h and info.kind == kind


def test_no_update_cases(monkeypatch):
    for rel in (release("v1.1.0"), release("v0.9.0"), release(draft=True), release(pre=True), release("nightly")):
        monkeypatch.setattr(updater, "_get", fake_get(rel))
        assert updater.check_for_updates("o/r", "1.1.0", "deb") is None
    monkeypatch.setattr(updater, "_get", fake_get(None))
    with pytest.raises(UpdateError):
        updater.check_for_updates("o/r", "1.1.0", "deb")
    with pytest.raises(UpdateError):
        updater.check_for_updates("", "1.1.0")


def test_source_install_has_no_asset(monkeypatch):
    monkeypatch.setattr(updater, "_get", fake_get(release()))
    info = updater.check_for_updates("o/r", "1.1.0", "source")
    assert info.version == "9.0.0" and not info.asset_url and "git pull" in updater.install_hint("source", "")


def test_download_verifies_checksum(monkeypatch, tmp_path):
    data = b"PACKAGE" * 1000
    class R(io.BytesIO):
        headers = {"Content-Length": str(len(data))}
        def __enter__(s): return s
        def __exit__(s, *a): pass
    monkeypatch.setattr(updater.urllib.request, "urlopen", lambda *a, **k: R(data))
    info = UpdateInfo("9.0.0", "v9.0.0", "", "", "deb", "p.deb", "https://x/p.deb", len(data), hashlib.sha256(data).hexdigest())
    seen = []
    p = updater.download_asset(info, str(tmp_path), lambda d, t: seen.append((d, t)))
    assert open(p, "rb").read() == data and seen[-1] == (len(data), len(data))
    info.sha256 = "0" * 64                                                     # tampered / corrupt download
    with pytest.raises(UpdateError):
        updater.download_asset(info, str(tmp_path))
    assert not (tmp_path / "p.deb").exists()                                    # deleted
    info.asset_url = "http://insecure/p.deb"
    with pytest.raises(UpdateError):
        updater.download_asset(info, str(tmp_path))


def test_parse_checksums_and_startup_note(ctx):
    assert updater.parse_checksums("ab" * 32 + "  *file.deb\nnonsense") == {"file.deb": "ab" * 32}
    assert updater.note_startup_version(ctx) is None
    ctx.settings.set("last_app_version", "0.9.0")
    assert updater.note_startup_version(ctx) == "0.9.0"
    assert any("upgrade_from_0.9.0" in b.name for b in ctx.db.list_backups())


def test_ui_notification(ctx, qapp, monkeypatch):
    from motionprint.ui.main_window import MainWindow
    from motionprint.ui import update_ui
    win = MainWindow(ctx, None); win.timer.stop(); win.show()
    opened = []
    monkeypatch.setattr(win, "show_update", lambda: opened.append(1))
    info = UpdateInfo("9.0.0", "v9.0.0", "n", "https://x", "deb", "a.deb", "https://x/a.deb", 5, "")
    win.updates.available.emit(info)
    qapp.processEvents()
    assert win.update_btn.isVisible() and "9.0.0" in win.update_btn.text()
    import time; time.sleep(0.5); qapp.processEvents(); assert opened                   # dialog offered automatically
    ctx.settings.set("skipped_version", "9.0.0"); opened.clear()
    win.updates.available.emit(info); time.sleep(0.5); qapp.processEvents()
    assert not opened and win.update_btn.isVisible()                                     # skipped: button only, no pop-up
    win.updates.info = info
    dlg = update_ui.UpdateDialog(ctx, info, lambda: False, win); dlg.skip(); assert ctx.settings.get("skipped_version") == "9.0.0"
    win.go("settings"); win.views["settings"].repo.setText("o/r"); win.views["settings"].save_quiet()
    assert ctx.settings.get("github_repo") == "o/r"
