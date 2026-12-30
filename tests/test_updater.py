"""Tests for in-app updates (updater.py) and the update HTTP API."""
from __future__ import annotations

import contextlib
import functools
import hashlib
import http.server
import json
import os
import random
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import zipfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
TMP_ROOT = ROOT / "data" / "tmp"
TMP_ROOT.mkdir(parents=True, exist_ok=True)
tempfile.tempdir = str(TMP_ROOT)

from kai import app as app_module  # noqa: E402
from kai import apk_delta  # noqa: E402
from kai import context_words  # noqa: E402
from kai import launcher  # noqa: E402
from kai import updater  # noqa: E402
from kai.app import create_app  # noqa: E402
from kai.settings_store import load_settings  # noqa: E402


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest().upper()


def sha256_file(path: Path) -> str:
    return sha256_bytes(path.read_bytes())


def next_version(current: str | None = None) -> str:
    major, minor, _patch = updater.parse_version(current or app_module.APP_VERSION)
    return f"{major}.{minor + 1}.0"


class QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, format, *args):  # noqa: A002 - stdlib signature
        pass


@contextlib.contextmanager
def serve_dir(directory: Path):
    handler = functools.partial(QuietHandler, directory=str(directory))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def make_release_zip(path: Path, version: str, files: dict[str, bytes] | None = None, extra: dict[str, bytes] | None = None) -> Path:
    default_files = {
        "Kai.exe": b"new-exe",
        "static/js/update.js": b"/* new updater */",
        "templates/index.html": b"<html>new</html>",
        "README.md": b"new readme",
    }
    payload = files if files is not None else default_files
    prefix = f"Kai-{version}-win64/"
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        for rel, data in payload.items():
            archive.writestr(prefix + rel, data)
        for name, data in (extra or {}).items():
            archive.writestr(name, data)
    return path


def make_release_json(version: str, assets: list[dict] | None = None, **overrides) -> dict:
    payload = {
        "tag_name": "v" + version,
        "name": "Kai " + version,
        "html_url": f"https://github.com/kayamaraja/Kai/releases/tag/v{version}",
        "published_at": "2026-12-29T10:00:00Z",
        "body": "Release notes",
        "assets": assets or [],
    }
    payload.update(overrides)
    return payload


def asset_entry(name: str, path: Path, base_url: str, *, digest: bool = True, digest_override: str | None = None) -> dict:
    data = {
        "name": name,
        "size": path.stat().st_size,
        "browser_download_url": f"{base_url}/{name}",
    }
    if digest_override is not None:
        data["digest"] = "sha256:" + digest_override
    elif digest:
        data["digest"] = "sha256:" + sha256_file(path).lower()
    return data


def wait_for(predicate, timeout: float = 8.0, interval: float = 0.02):
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        last = predicate()
        if last:
            return last
        time.sleep(interval)
    return last


class UpdaterLogicTests(unittest.TestCase):
    def test_parse_and_compare_versions(self):
        self.assertEqual(updater.parse_version("1.3.0"), (1, 3, 0))
        self.assertEqual(updater.parse_version("v1.3"), (1, 3, 0))
        self.assertTrue(updater.is_newer_version("1.3.0", "1.2.3"))
        self.assertTrue(updater.is_newer_version("v1.10.0", "1.9.9"))
        self.assertFalse(updater.is_newer_version("1.2.3", "1.2.3"))
        self.assertFalse(updater.is_newer_version("1.2.2", "1.2.3"))
        for bad in ("", "2", "latest", "1.2.3.4", "v1.x"):
            with self.assertRaises(updater.UpdateError):
                updater.parse_version(bad)

    def test_detect_platform_and_can_install(self):
        with mock.patch.dict(os.environ, {"KAI_PLATFORM": "android"}, clear=False):
            self.assertEqual(updater.detect_platform(), "android")
            self.assertTrue(updater.can_install_updates())
        with mock.patch.dict(os.environ, {"KAI_PLATFORM": "windows", "KAI_UPDATE_CAN_INSTALL": "0"}, clear=False):
            self.assertEqual(updater.detect_platform(), "windows")
            self.assertFalse(updater.can_install_updates())
        with mock.patch.dict(os.environ, {"KAI_PLATFORM": "windows", "KAI_UPDATE_CAN_INSTALL": "1"}, clear=False):
            self.assertTrue(updater.can_install_updates())
        with mock.patch.dict(os.environ, {"KAI_PLATFORM": "linux"}, clear=False):
            os.environ.pop("KAI_UPDATE_CAN_INSTALL", None)
            self.assertFalse(updater.can_install_updates())

    def test_download_asset_verifies_checksum_and_reports_progress(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            payload = b"Kai update payload " * 5000
            serve = root / "serve"
            serve.mkdir()
            (serve / "Kai-9.9.0-win64.zip").write_bytes(payload)
            progress: list[tuple[int, int]] = []
            with serve_dir(serve) as base:
                dest = root / "updates" / "Kai-9.9.0-win64.zip"
                result = updater.download_asset(
                    base + "/Kai-9.9.0-win64.zip",
                    dest,
                    sha256_bytes(payload),
                    len(payload),
                    progress=lambda done, total: progress.append((done, total)),
                )
                self.assertEqual(result, dest)
                self.assertEqual(dest.read_bytes(), payload)
                self.assertEqual(progress[-1], (len(payload), len(payload)))
                self.assertTrue(all(total == len(payload) for _done, total in progress))
                self.assertGreater(len(progress), 1)
                self.assertFalse(dest.with_name(dest.name + ".part").exists())

                bad = root / "updates" / "bad.zip"
                with self.assertRaises(updater.UpdateError) as ctx:
                    updater.download_asset(base + "/Kai-9.9.0-win64.zip", bad, "0" * 64, len(payload))
                self.assertIn("SHA-256", str(ctx.exception))
                self.assertFalse(bad.exists())
                self.assertFalse(bad.with_name(bad.name + ".part").exists())

                wrong_size = root / "updates" / "wrong.zip"
                with self.assertRaises(updater.UpdateError) as ctx:
                    updater.download_asset(base + "/Kai-9.9.0-win64.zip", wrong_size, sha256_bytes(payload), len(payload) + 1)
                self.assertIn("Размер", str(ctx.exception))
                self.assertFalse(wrong_size.exists())

                missing = root / "updates" / "missing.zip"
                with self.assertRaises(updater.UpdateError) as ctx:
                    updater.download_asset(base + "/missing.zip", missing, "0" * 64)
                self.assertIn("404", str(ctx.exception))

    def test_check_for_update_selects_asset_and_digest(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            version = next_version()
            serve = root / "serve"
            serve.mkdir()
            win_zip = make_release_zip(serve / f"Kai-{version}-win64.zip", version)
            apk = serve / f"Kai-{version}-android.apk"
            apk.write_bytes(b"APK-DATA" * 100)
            with serve_dir(serve) as base:
                assets = [
                    asset_entry(apk.name, apk, base),
                    asset_entry(win_zip.name, win_zip, base),
                ]
                (serve / "release.json").write_text(json.dumps(make_release_json(version, assets)), encoding="utf-8")
                info = updater.check_for_update(app_module.APP_VERSION, "windows", feed_url=base + "/release.json")
                self.assertTrue(info["update_available"])
                self.assertEqual(info["latest_version"], version)
                self.assertEqual(info["asset_name"], win_zip.name)
                self.assertEqual(info["asset_size"], win_zip.stat().st_size)
                self.assertEqual(info["sha256"], sha256_file(win_zip))
                self.assertEqual(info["release_url"], f"https://github.com/kayamaraja/Kai/releases/tag/v{version}")
                self.assertEqual(info["published_at"], "2026-12-29T10:00:00Z")

                android = updater.check_for_update(app_module.APP_VERSION, "android", feed_url=base + "/release.json")
                self.assertEqual(android["asset_name"], apk.name)
                self.assertEqual(android["sha256"], sha256_file(apk))

                same = updater.check_for_update(version, "windows", feed_url=base + "/release.json")
                self.assertFalse(same["update_available"])
                self.assertEqual(same["latest_version"], version)
                self.assertEqual(same["asset_name"], "")

                older = updater.check_for_update("99.0.0", "windows", feed_url=base + "/release.json")
                self.assertFalse(older["update_available"])

                (serve / "release.json").write_text(json.dumps(make_release_json(version, [])), encoding="utf-8")
                with self.assertRaises(updater.UpdateError) as ctx:
                    updater.check_for_update(app_module.APP_VERSION, "windows", feed_url=base + "/release.json")
                self.assertIn("Windows", str(ctx.exception))
                with self.assertRaises(updater.UpdateError) as ctx:
                    updater.check_for_update(app_module.APP_VERSION, "android", feed_url=base + "/release.json")
                self.assertIn("Android", str(ctx.exception))

                (serve / "release.json").write_text(
                    json.dumps(make_release_json(version, [asset_entry(win_zip.name, win_zip, base, digest=False)])),
                    encoding="utf-8",
                )
                with self.assertRaises(updater.UpdateError) as ctx:
                    updater.check_for_update(app_module.APP_VERSION, "windows", feed_url=base + "/release.json")
                self.assertIn("SHA-256", str(ctx.exception))

                sums = f"{sha256_file(win_zip).lower()}  {win_zip.name}\n"
                (serve / "SHA256SUMS.txt").write_text(sums, encoding="utf-8")
                sums_asset = {"name": "SHA256SUMS.txt", "size": len(sums), "browser_download_url": base + "/SHA256SUMS.txt"}
                (serve / "release.json").write_text(
                    json.dumps(make_release_json(
                        version,
                        [asset_entry(win_zip.name, win_zip, base, digest=False), sums_asset],
                    )),
                    encoding="utf-8",
                )
                fallback = updater.check_for_update(app_module.APP_VERSION, "windows", feed_url=base + "/release.json")
                self.assertEqual(fallback["sha256"], sha256_file(win_zip))

                with self.assertRaises(updater.UpdateError) as ctx:
                    updater.fetch_release_json("kayamaraja/Kai", base + "/missing.json")
                self.assertIn("не найден", str(ctx.exception))
                (serve / "bad.json").write_text("not json", encoding="utf-8")
                with self.assertRaises(updater.UpdateError) as ctx:
                    updater.fetch_release_json("kayamaraja/Kai", base + "/bad.json")
                self.assertIn("некорректный", str(ctx.exception))

    def test_extract_release_archive_validation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            version = next_version()
            good_zip = make_release_zip(root / "good.zip", version)
            staging = root / "staging"
            extracted = updater.extract_release_archive(good_zip, staging, version)
            self.assertEqual(extracted, staging / f"Kai-{version}-win64")
            self.assertEqual((extracted / "Kai.exe").read_bytes(), b"new-exe")
            self.assertEqual((extracted / "templates" / "index.html").read_bytes(), b"<html>new</html>")

            traversal = make_release_zip(root / "traversal.zip", version, extra={f"Kai-{version}-win64/../evil.txt": b"evil"})
            with self.assertRaises(updater.UpdateError) as ctx:
                updater.extract_release_archive(traversal, staging, version)
            self.assertIn("недопустимые пути", str(ctx.exception))
            self.assertFalse((root / "evil.txt").exists())
            self.assertFalse(staging.exists())

            wrong_layout = make_release_zip(root / "wrong.zip", version, extra={"other/file.txt": b"x"})
            with self.assertRaises(updater.UpdateError) as ctx:
                updater.extract_release_archive(wrong_layout, staging, version)
            self.assertIn("неожиданную структуру", str(ctx.exception))

            incomplete = make_release_zip(root / "incomplete.zip", version, files={"Kai.exe": b"x"})
            with self.assertRaises(updater.UpdateError) as ctx:
                updater.extract_release_archive(incomplete, staging, version)
            self.assertIn("обязательных файлов", str(ctx.exception))
            self.assertFalse(staging.exists())

            not_zip = root / "broken.zip"
            not_zip.write_bytes(b"not a zip")
            with self.assertRaises(updater.UpdateError) as ctx:
                updater.extract_release_archive(not_zip, staging, version)
            self.assertIn("распаковать", str(ctx.exception))

    def test_attempt_guard_window(self):
        with tempfile.TemporaryDirectory() as tmp:
            updates = Path(tmp) / "updates"
            self.assertFalse(updater.recent_attempt(updates, "1.3.0", now=1000.0))
            updater.record_attempt(updates, "1.2.3", "1.3.0", now=1000.0)
            self.assertTrue(updater.recent_attempt(updates, "1.3.0", now=1000.0))
            self.assertTrue(updater.recent_attempt(updates, "1.3.0", now=1000.0 + 3599.0))
            self.assertFalse(updater.recent_attempt(updates, "1.3.0", now=1000.0 + 3600.0))
            self.assertFalse(updater.recent_attempt(updates, "1.4.0", now=1000.0))
            self.assertFalse(updater.recent_attempt(updates, "1.3.0", now=1000.0 - 301.0))
            self.assertTrue(updater.recent_attempt(updates, "1.3.0", now=1000.0 - 60.0))
            updater.clear_attempt(updates)
            self.assertFalse(updater.recent_attempt(updates, "1.3.0", now=1000.0))

    def test_build_windows_script_quotes_paths_and_relaunch(self):
        script = updater.build_windows_update_script(
            Path(r"D:\Kai app\data\updates\staging-1.3.0\Kai-1.3.0-win64"),
            Path(r"D:\Kai app"),
            Path(r"D:\Kai app\data\updates"),
            4321,
            "1.2.3",
            "1.3.0",
            relaunch=True,
        )
        self.assertIn("$PidToWait = 4321", script)
        self.assertIn("$FromVersion = '1.2.3'", script)
        self.assertIn("$ToVersion = '1.3.0'", script)
        self.assertIn("$Relaunch = $true", script)
        self.assertIn("Start-Process -FilePath $exe", script)
        self.assertIn(r"D:\Kai app\data\updates\staging-1.3.0\Kai-1.3.0-win64", script)
        self.assertNotIn("D:\\Kai app\\data'", script)
        self.assertIn("$BackupDir = Join-Path $UpdatesDir ('rollback-'", script)
        self.assertIn("Restoring previous files from", script)
        self.assertIn("Rollback completed.", script)
        self.assertIn("Rollback failed:", script)
        self.assertIn("keep-backup.txt", script)
        self.assertIn("if ($Relaunch -and -not $keepBackup)", script)

    @unittest.skipUnless(os.name == "nt", "Windows PowerShell is required")
    def test_windows_update_script_replaces_files_and_keeps_data(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "Kai test folder"
            app_dir = root
            updates = app_dir / "data" / "updates"
            staging = updates / "staging-9.9.0"
            version = "9.9.0"
            src = staging / f"Kai-{version}-win64"
            (src / "static" / "js").mkdir(parents=True)
            (src / "templates").mkdir()
            (src / "docs").mkdir()
            (src / "Kai.exe").write_bytes(b"new-exe")
            (src / "README.md").write_text("new readme", encoding="utf-8")
            (src / "static" / "js" / "update.js").write_text("new js", encoding="utf-8")
            (src / "templates" / "index.html").write_text("new index", encoding="utf-8")
            (src / "docs" / "notes.txt").write_text("new docs", encoding="utf-8")
            (app_dir / "data").mkdir(parents=True, exist_ok=True)
            (app_dir / "data" / "app.db").write_bytes(b"user-db")
            (app_dir / "static").mkdir(exist_ok=True)
            (app_dir / "static" / "extra.js").write_text("user extra", encoding="utf-8")
            (app_dir / "Kai.exe").write_bytes(b"old-exe")
            (app_dir / "README.md").write_text("old readme", encoding="utf-8")
            script = updater.build_windows_update_script(src, app_dir, updates, 999999, "1.2.3", version, relaunch=False)
            script_path = updater.write_windows_update_script(updates / "apply_update.ps1", script)
            result = subprocess.run(
                [
                    updater.powershell_executable(),
                    "-NoProfile",
                    "-ExecutionPolicy",
                    "Bypass",
                    "-File",
                    str(script_path),
                ],
                capture_output=True,
                text=True,
                timeout=60,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertEqual((app_dir / "Kai.exe").read_bytes(), b"new-exe")
            self.assertEqual((app_dir / "README.md").read_text(encoding="utf-8"), "new readme")
            self.assertEqual((app_dir / "static" / "js" / "update.js").read_text(encoding="utf-8"), "new js")
            self.assertEqual((app_dir / "static" / "extra.js").read_text(encoding="utf-8"), "user extra")
            self.assertEqual((app_dir / "templates" / "index.html").read_text(encoding="utf-8"), "new index")
            self.assertEqual((app_dir / "docs" / "notes.txt").read_text(encoding="utf-8"), "new docs")
            self.assertEqual((app_dir / "data" / "app.db").read_bytes(), b"user-db")
            self.assertFalse(staging.exists())
            self.assertEqual([p.name for p in updates.iterdir() if p.name.startswith("rollback-")], [])
            self.assertIn(version, (updates / "last_update.txt").read_text(encoding="utf-8-sig"))
            log = (updates / "update.log").read_text(encoding="utf-8-sig")
            self.assertIn("Backup saved to", log)
            self.assertIn("Files replaced successfully", log)

    @unittest.skipUnless(os.name == "nt", "Windows PowerShell is required")
    def test_windows_update_script_rolls_back_on_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "Kai rollback"
            app_dir = root
            updates = app_dir / "data" / "updates"
            version = "9.9.1"
            staging = updates / f"staging-{version}"
            src = staging / f"Kai-{version}-win64"
            (src / "static" / "js").mkdir(parents=True)
            (src / "templates").mkdir()
            (src / "docs").mkdir()
            (src / "Kai.exe").write_bytes(b"new-exe")
            (src / "README.md").write_text("new readme", encoding="utf-8")
            (src / "static" / "js" / "update.js").write_text("new js", encoding="utf-8")
            (src / "templates" / "index.html").write_text("new index", encoding="utf-8")
            (src / "docs" / "notes.txt").write_text("new docs", encoding="utf-8")
            (app_dir / "data").mkdir(parents=True, exist_ok=True)
            (app_dir / "data" / "app.db").write_bytes(b"user-db")
            (app_dir / "static" / "js").mkdir(parents=True)
            (app_dir / "static" / "extra.js").write_text("user extra", encoding="utf-8")
            (app_dir / "static" / "js" / "update.js").write_text("old js", encoding="utf-8")
            (app_dir / "Kai.exe").write_bytes(b"old-exe")
            (app_dir / "README.md").write_text("old readme", encoding="utf-8")
            # A plain file where the new release has a directory makes the
            # replacement fail after static/ was already updated.
            (app_dir / "templates").write_text("old templates file", encoding="utf-8")
            script = updater.build_windows_update_script(
                src, app_dir, updates, 999999, "1.3.1", version, relaunch=False
            )
            script_path = updater.write_windows_update_script(updates / "apply_update.ps1", script)
            result = subprocess.run(
                [
                    updater.powershell_executable(),
                    "-NoProfile",
                    "-ExecutionPolicy",
                    "Bypass",
                    "-File",
                    str(script_path),
                ],
                capture_output=True,
                text=True,
                timeout=60,
            )
            self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
            # Everything the updater touched is rolled back to the old state.
            self.assertEqual((app_dir / "Kai.exe").read_bytes(), b"old-exe")
            self.assertEqual((app_dir / "README.md").read_text(encoding="utf-8"), "old readme")
            self.assertEqual((app_dir / "static" / "js" / "update.js").read_text(encoding="utf-8"), "old js")
            self.assertEqual((app_dir / "static" / "extra.js").read_text(encoding="utf-8"), "user extra")
            self.assertTrue((app_dir / "templates").is_file())
            self.assertEqual((app_dir / "templates").read_text(encoding="utf-8"), "old templates file")
            self.assertFalse((app_dir / "docs").exists())
            self.assertEqual((app_dir / "data" / "app.db").read_bytes(), b"user-db")
            self.assertFalse(staging.exists())
            self.assertFalse((updates / "last_update.txt").exists())
            self.assertEqual([p.name for p in updates.iterdir() if p.name.startswith("rollback-")], [])
            log = (updates / "update.log").read_text(encoding="utf-8-sig")
            self.assertIn("Backup saved to", log)
            self.assertIn("Update failed", log)
            self.assertIn("Rollback completed", log)

    def test_cleanup_old_files_keeps_failed_rollback_backup(self):
        with tempfile.TemporaryDirectory() as tmp:
            updates = Path(tmp) / "updates"
            updates.mkdir()
            service = updater.UpdateService(
                "1.3.1",
                platform="windows",
                can_install=True,
                updates_dir=updates,
                app_dir=Path(tmp),
            )
            # Files that appear after the service has started (a download is
            # about to begin): _cleanup_old_files must protect keep_zip.
            keep_zip = updates / "Kai-9.9.9-win64.zip"
            keep_zip.write_bytes(b"new")
            (updates / "old.apk").write_bytes(b"old")
            (updates / "old.zip").write_bytes(b"old")
            (updates / "apply_update.ps1").write_text("old", encoding="utf-8")
            (updates / "staging-old").mkdir()
            (updates / "rollback-old").mkdir()
            keep_dir = updates / "rollback-20260101-000000-123"
            keep_dir.mkdir()
            (keep_dir / "keep-backup.txt").write_text("keep", encoding="utf-8")
            for name in ("update.log", "last_update.txt", "attempt.json", "installed-manifest.txt"):
                (updates / name).write_text("{}", encoding="utf-8")
            service._cleanup_old_files(keep_zip.name)
            self.assertEqual(
                sorted(p.name for p in updates.iterdir()),
                sorted([
                    keep_zip.name,
                    "update.log",
                    "last_update.txt",
                    "attempt.json",
                    "installed-manifest.txt",
                    keep_dir.name,
                ]),
            )

    def test_startup_cleanup_removes_orphaned_update_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            updates = root / "app" / "data" / "updates"
            updates.mkdir(parents=True)
            # Leftovers of an update that was interrupted (Kai was closed or
            # the script died before cleaning up).
            staging = updates / "staging-1.3.0"
            (staging / "Kai-1.3.0-win64" / "static").mkdir(parents=True)
            (staging / "Kai-1.3.0-win64" / "Kai.exe").write_bytes(b"copy")
            (updates / "rollback-20260101-010101-42").mkdir()
            (updates / "apply_update.ps1").write_text("script", encoding="utf-8")
            for name in (
                "Kai-1.3.0-win64.zip",
                "Kai-1.3.0-android.apk",
                "Kai-1.3.0-from-1.2.3-android.patch",
                "Kai-1.3.0-win64.zip.part",
                "installed-manifest.txt.tmp",
            ):
                (updates / name).write_bytes(b"junk")
            # Kept: failed-rollback backup, logs, attempt guard and manifest.
            keep_backup = updates / "rollback-20260101-020202-43"
            keep_backup.mkdir()
            (keep_backup / "keep-backup.txt").write_text("keep", encoding="utf-8")
            for name in ("update.log", "last_update.txt", "attempt.json", "installed-manifest.txt"):
                (updates / name).write_text("keep", encoding="utf-8")

            # Android keeps its own cleanup logic (MainActivity): untouched.
            updater.UpdateService(
                "1.2.3", platform="android", can_install=True, updates_dir=updates, app_dir=root / "app"
            )
            self.assertTrue(staging.exists())
            self.assertTrue((updates / "Kai-1.3.0-win64.zip").exists())

            # A fresh Windows service (app start) sweeps the orphans.
            updater.UpdateService(
                "1.2.3", platform="windows", can_install=True, updates_dir=updates, app_dir=root / "app"
            )
            self.assertEqual(
                sorted(p.name for p in updates.iterdir()),
                sorted([
                    "update.log",
                    "last_update.txt",
                    "attempt.json",
                    "installed-manifest.txt",
                    keep_backup.name,
                ]),
            )
            self.assertFalse(staging.exists())

    @unittest.skipUnless(os.name == "nt", "Windows PowerShell is required")
    def test_windows_update_script_prunes_obsolete_files_by_manifest(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "Kai prune"
            app_dir = root
            updates = app_dir / "data" / "updates"
            version = "9.9.2"
            # Existing installation of the previous release.
            (app_dir / "data").mkdir(parents=True)
            (app_dir / "data" / "app.db").write_bytes(b"user-db")
            (app_dir / "Kai.exe").write_bytes(b"old-exe")
            old_files = {
                "static/js/brush.js": "old brush",
                "static/js/removed.js": "removed js",
                "static/audio/bundled/gone.mp3": "gone audio",
                "templates/index.html": "old index",
                "templates/old.html": "old template",
                "docs/screenshots/old.png": "old screenshot",
                "docs/old-guide.txt": "old guide",
            }
            for rel, text in old_files.items():
                path = app_dir / rel
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(text, encoding="utf-8")
            # Runtime data and user files that are NOT part of the release
            # must survive pruning even when older manifests mention them.
            runtime = {
                "static/audio/decks/1/word.mp3": "imported audio",
                "static/vendor/hanzi-writer-data/买.json": "{}",
                "static/user-extra.js": "user extra",
            }
            for rel, text in runtime.items():
                path = app_dir / rel
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(text, encoding="utf-8")
            manifest = updates / "installed-manifest.txt"
            manifest.parent.mkdir(parents=True)
            manifest.write_text(
                "\n".join(sorted(list(old_files) + [
                    "static/js/brush.js",
                    "templates/index.html",
                    "static/audio/decks/1/word.mp3",
                    "static/vendor/hanzi-writer-data/买.json",
                ])) + "\n",
                encoding="utf-8",
            )

            # New release: brush.js replaced, old.js/template/screenshots gone.
            staging = updates / f"staging-{version}"
            src = staging / f"Kai-{version}-win64"
            (src / "static" / "js").mkdir(parents=True)
            (src / "templates").mkdir()
            (src / "docs").mkdir()
            (src / "Kai.exe").write_bytes(b"new-exe")
            (src / "static" / "js" / "brush.js").write_text("new brush", encoding="utf-8")
            (src / "static" / "js" / "update.js").write_text("new js", encoding="utf-8")
            (src / "templates" / "index.html").write_text("new index", encoding="utf-8")
            (src / "docs" / "notes.txt").write_text("new docs", encoding="utf-8")
            script = updater.build_windows_update_script(src, app_dir, updates, 999999, "9.9.1", version, relaunch=False)
            script_path = updater.write_windows_update_script(updates / "apply_update.ps1", script)
            result = subprocess.run(
                [
                    updater.powershell_executable(),
                    "-NoProfile",
                    "-ExecutionPolicy",
                    "Bypass",
                    "-File",
                    str(script_path),
                ],
                capture_output=True,
                text=True,
                timeout=60,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

            # New files are in place.
            self.assertEqual((app_dir / "Kai.exe").read_bytes(), b"new-exe")
            self.assertEqual((app_dir / "static" / "js" / "brush.js").read_text(encoding="utf-8"), "new brush")
            self.assertEqual((app_dir / "static" / "js" / "update.js").read_text(encoding="utf-8"), "new js")
            self.assertEqual((app_dir / "templates" / "index.html").read_text(encoding="utf-8"), "new index")
            self.assertEqual((app_dir / "docs" / "notes.txt").read_text(encoding="utf-8"), "new docs")
            # Files removed from the release are pruned by the old manifest.
            for rel in ("static/js/removed.js", "static/audio/bundled/gone.mp3", "templates/old.html", "docs/screenshots/old.png", "docs/old-guide.txt"):
                self.assertFalse((app_dir / rel).exists(), rel)
            self.assertFalse((app_dir / "docs" / "screenshots").exists())
            # Runtime data and user files survive; so does the user database.
            for rel, text in runtime.items():
                self.assertEqual((app_dir / rel).read_text(encoding="utf-8"), text, rel)
            self.assertEqual((app_dir / "data" / "app.db").read_bytes(), b"user-db")
            # The new manifest lists exactly the release files and is saved.
            new_manifest = manifest.read_text(encoding="utf-8-sig").splitlines()
            self.assertEqual(
                new_manifest,
                sorted([
                    "static/js/brush.js",
                    "static/js/update.js",
                    "templates/index.html",
                    "docs/notes.txt",
                ]),
            )
            # Staging and rollback copies of the release are gone.
            self.assertFalse(staging.exists())
            self.assertEqual([p.name for p in updates.iterdir() if p.name.startswith("rollback-")], [])
            log = (updates / "update.log").read_text(encoding="utf-8-sig")
            self.assertIn("Removed 5 stale file(s) from previous versions.", log)
            self.assertIn("Files replaced successfully", log)

            # A fresh app start removes the applied script too, so the folder
            # keeps no duplicate/leftover update machinery.
            updater.UpdateService(
                "9.9.2", platform="windows", can_install=True, updates_dir=updates, app_dir=app_dir
            )
            self.assertFalse((updates / "apply_update.ps1").exists())
            self.assertEqual(
                sorted(p.name for p in updates.iterdir()),
                sorted(["update.log", "last_update.txt", "installed-manifest.txt"]),
            )
            self.assertEqual(len(list(app_dir.rglob("Kai.exe"))), 1)

            # A later update uses the manifest saved above: a file shipped in
            # 9.9.2 and dropped in 9.9.3 (docs/notes.txt) is pruned as well.
            version2 = "9.9.3"
            staging2 = updates / f"staging-{version2}"
            src2 = staging2 / f"Kai-{version2}-win64"
            (src2 / "static" / "js").mkdir(parents=True)
            (src2 / "templates").mkdir()
            (src2 / "Kai.exe").write_bytes(b"newer-exe")
            (src2 / "static" / "js" / "brush.js").write_text("newer brush", encoding="utf-8")
            (src2 / "templates" / "index.html").write_text("newer index", encoding="utf-8")
            script2 = updater.build_windows_update_script(src2, app_dir, updates, 999999, "9.9.2", version2, relaunch=False)
            script_path2 = updater.write_windows_update_script(updates / "apply_update.ps1", script2)
            result2 = subprocess.run(
                [
                    updater.powershell_executable(),
                    "-NoProfile",
                    "-ExecutionPolicy",
                    "Bypass",
                    "-File",
                    str(script_path2),
                ],
                capture_output=True,
                text=True,
                timeout=60,
            )
            self.assertEqual(result2.returncode, 0, result2.stdout + result2.stderr)
            self.assertFalse((app_dir / "docs" / "notes.txt").exists())
            self.assertFalse((app_dir / "static" / "js" / "update.js").exists())
            self.assertEqual((app_dir / "static" / "js" / "brush.js").read_text(encoding="utf-8"), "newer brush")
            self.assertEqual((app_dir / "static" / "audio" / "decks" / "1" / "word.mp3").read_text(encoding="utf-8"), "imported audio")
            self.assertEqual((app_dir / "static" / "user-extra.js").read_text(encoding="utf-8"), "user extra")
            self.assertEqual(
                manifest.read_text(encoding="utf-8-sig").splitlines(),
                sorted([
                    "static/js/brush.js",
                    "templates/index.html",
                ]),
            )

    def test_context_words_segments_without_flask(self):
        data = context_words.build_word_data(
            [{"hanzi": "买到", "pinyin": "mǎi dào", "ru": "купить"}],
            {"买": {"p": "mǎi", "d": "покупать"}, "到": {"p": "dào", "d": "достигать"}},
            {},
            {"买": 1.0, "到": 1.0, "买到": 0.5},
        )
        tokens = context_words.segment_context_words("我买到了书。", "买到", None, data=data)
        self.assertEqual("".join(token["text"] for token in tokens), "我买到了书。")
        target_tokens = [token for token in tokens if token["text"] == "买到"]
        self.assertEqual(len(target_tokens), 1)
        self.assertEqual(target_tokens[0]["pinyin"], "mǎi dào")
        self.assertEqual(target_tokens[0]["meaning"], "купить")
        forced = context_words.segment_context_words(
            "我买到了书。",
            "买到",
            {"pinyin": "mǎi dào", "meaning": "купить (цель)"},
            data=data,
        )
        self.assertEqual(next(t for t in forced if t["text"] == "买到")["meaning"], "купить (цель)")
        self.assertEqual(context_words.segment_context_words("", "买到", None, data=data), [])

    def test_settings_store_auto_update_parsing(self):
        conn = sqlite3.connect(":memory:")
        conn.row_factory = sqlite3.Row
        conn.execute("CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        try:
            self.assertFalse(load_settings(conn)["auto_update"])
            for raw, expected in (("1", True), ("true", True), ("YES", True), ("on", True), ("0", False), ("maybe", False)):
                with conn:
                    conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('auto_update', ?)", (raw,))
                self.assertIs(load_settings(conn)["auto_update"], expected, raw)
        finally:
            conn.close()


class ApkDeltaTests(unittest.TestCase):
    def test_make_and_apply_patch_roundtrip_and_errors(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            rng = random.Random(20261229)
            old_data = rng.randbytes(1_500_000)
            new_data = (
                old_data[:300_000]
                + b"KAI-INSERT-" * 57
                + old_data[300_000:900_000]
                + bytes(reversed(old_data[900_000:902_000]))
                + old_data[902_000:]
                + b"KAI-TAIL"
            )
            old_apk = root / "old.apk"
            new_apk = root / "new.apk"
            old_apk.write_bytes(old_data)
            new_apk.write_bytes(new_data)
            patch = root / apk_delta.patch_name("1.5.0", "1.4.0")
            self.assertEqual(patch.name, "Kai-1.5.0-from-1.4.0-android.patch")
            stats = apk_delta.make_patch(
                old_apk, new_apk, patch, source_version="1.4.0", target_version="1.5.0"
            )
            self.assertTrue(patch.read_bytes().startswith(apk_delta.MAGIC))
            self.assertEqual(stats["patch_size"], patch.stat().st_size)
            self.assertLess(patch.stat().st_size, len(new_data) // 2)
            out = root / "out.apk"
            progress: list[tuple[int, int]] = []
            result = apk_delta.apply_patch(
                old_apk, patch, out, progress=lambda done, total: progress.append((done, total))
            )
            self.assertEqual(out.read_bytes(), new_data)
            self.assertEqual(result["target_sha256"], sha256_bytes(new_data))
            self.assertGreater(len(progress), 1)
            self.assertEqual(progress[-1], (len(new_data), len(new_data)))

            # Wrong base APK is rejected before any output file is created.
            wrong = root / "wrong.apk"
            tampered = bytearray(old_data)
            tampered[10] ^= 0xFF
            wrong.write_bytes(bytes(tampered))
            bad_out = root / "bad.apk"
            with self.assertRaises(apk_delta.DeltaError):
                apk_delta.apply_patch(wrong, patch, bad_out)
            self.assertFalse(bad_out.exists())
            self.assertFalse(bad_out.with_name(bad_out.name + ".part").exists())

            # Truncated patch is rejected and leaves no partial result.
            broken = root / "broken.patch"
            broken.write_bytes(patch.read_bytes()[:-50])
            with self.assertRaises(apk_delta.DeltaError):
                apk_delta.apply_patch(old_apk, broken, bad_out)
            self.assertFalse(bad_out.exists())
            self.assertFalse(bad_out.with_name(bad_out.name + ".part").exists())

            # Not a patch / missing files.
            not_patch = root / "not.patch"
            not_patch.write_bytes(b"plain bytes")
            with self.assertRaises(apk_delta.DeltaError):
                apk_delta.apply_patch(old_apk, not_patch, bad_out)
            with self.assertRaises(apk_delta.DeltaError):
                apk_delta.make_patch(root / "missing.apk", new_apk, patch)
            with self.assertRaises(apk_delta.DeltaError):
                apk_delta.apply_patch(root / "missing.apk", patch, bad_out)

    def test_check_for_update_reports_android_patch_only_when_usable(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            version = next_version()
            serve = root / "serve"
            serve.mkdir()
            rng = random.Random(4242)
            old_data = rng.randbytes(120_000)
            new_data = old_data[:60_000] + b"delta-payload" * 30 + old_data[60_000:]
            source_apk = root / "base.apk"
            source_apk.write_bytes(old_data)
            apk = serve / f"Kai-{version}-android.apk"
            apk.write_bytes(new_data)
            patch = serve / apk_delta.patch_name(version, app_module.APP_VERSION)
            apk_delta.make_patch(source_apk, apk, patch, source_version=app_module.APP_VERSION, target_version=version)
            with serve_dir(serve) as base:
                assets = [asset_entry(apk.name, apk, base), asset_entry(patch.name, patch, base)]
                (serve / "release.json").write_text(json.dumps(make_release_json(version, assets)), encoding="utf-8")
                info = updater.check_for_update(
                    app_module.APP_VERSION, "android", feed_url=base + "/release.json", source_apk=source_apk
                )
                self.assertTrue(info["patch_available"])
                self.assertEqual(info["patch_name"], patch.name)
                self.assertEqual(info["patch_url"], base + "/" + patch.name)
                self.assertEqual(info["patch_size"], patch.stat().st_size)
                self.assertEqual(info["patch_sha256"], sha256_file(patch))
                # Full APK metadata always describes the target APK.
                self.assertEqual(info["asset_name"], apk.name)
                self.assertEqual(info["asset_size"], apk.stat().st_size)
                self.assertEqual(info["sha256"], sha256_file(apk))

                no_source = updater.check_for_update(
                    app_module.APP_VERSION, "android", feed_url=base + "/release.json"
                )
                self.assertFalse(no_source["patch_available"])
                self.assertEqual(no_source["patch_url"], "")
                self.assertEqual(no_source["patch_size"], 0)
                missing_source = updater.check_for_update(
                    app_module.APP_VERSION, "android", feed_url=base + "/release.json", source_apk=root / "nope.apk"
                )
                self.assertFalse(missing_source["patch_available"])
                self.assertEqual(missing_source["asset_size"], apk.stat().st_size)
                # Windows never uses the Android patch.
                win_zip = make_release_zip(serve / f"Kai-{version}-win64.zip", version)
                assets_win = [asset_entry(win_zip.name, win_zip, base), asset_entry(patch.name, patch, base)]
                (serve / "release.json").write_text(json.dumps(make_release_json(version, assets_win)), encoding="utf-8")
                win_info = updater.check_for_update(
                    app_module.APP_VERSION, "windows", feed_url=base + "/release.json", source_apk=source_apk
                )
                self.assertFalse(win_info["patch_available"])
                self.assertEqual(win_info["asset_name"], win_zip.name)


class UpdateServiceTests(unittest.TestCase):
    def test_service_windows_check_download_install_and_auto_guard(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            version = next_version()
            serve = root / "serve"
            serve.mkdir()
            zip_path = make_release_zip(serve / f"Kai-{version}-win64.zip", version)
            app_dir = root / "app"
            updates_dir = app_dir / "data" / "updates"
            with serve_dir(serve) as base:
                assets = [asset_entry(zip_path.name, zip_path, base)]
                (serve / "release.json").write_text(json.dumps(make_release_json(version, assets)), encoding="utf-8")
                launched: list[tuple[Path, Path]] = []
                now = [1_000_000.0]
                service = updater.UpdateService(
                    app_module.APP_VERSION,
                    platform="windows",
                    can_install=True,
                    updates_dir=updates_dir,
                    app_dir=app_dir,
                    feed_url=base + "/release.json",
                    pid=424242,
                    clock=lambda: now[0],
                    script_launcher=lambda script, updates: launched.append((script, updates)),
                )
                initial = service.status()
                self.assertEqual(initial["state"], "idle")
                self.assertEqual(initial["current_version"], app_module.APP_VERSION)
                self.assertEqual(initial["platform"], "windows")
                self.assertFalse(initial["auto_blocked"])

                with self.assertRaises(updater.UpdateError):
                    service.install()

                checked = service.check()
                self.assertEqual(checked["state"], "available")
                self.assertTrue(checked["update_available"])
                self.assertEqual(checked["latest_version"], version)
                self.assertEqual(checked["asset_name"], zip_path.name)
                self.assertEqual(checked["sha256"], sha256_file(zip_path))
                self.assertFalse(checked["auto_blocked"])

                self.assertEqual(service.start_download()["state"], "downloading")
                ready = wait_for(lambda: service.status()["state"] in ("ready", "error"))
                self.assertTrue(ready)
                status = service.status()
                self.assertEqual(status["state"], "ready", status.get("error"))
                self.assertTrue(status["downloaded"])
                self.assertTrue(status["ready"])
                self.assertEqual(status["progress"], 100.0)
                self.assertEqual(status["downloaded_bytes"], zip_path.stat().st_size)
                self.assertEqual(status["total_bytes"], zip_path.stat().st_size)
                self.assertFalse((updates_dir / zip_path.name).exists())
                extracted = updates_dir / f"staging-{version}" / f"Kai-{version}-win64"
                self.assertEqual((extracted / "Kai.exe").read_bytes(), b"new-exe")
                self.assertTrue((extracted / "static").is_dir())

                installing = service.install()
                self.assertEqual(installing["state"], "installing")
                self.assertTrue(installing["installing"])
                self.assertTrue(installing["restart_required"])
                self.assertFalse(installing["android_install"])
                self.assertEqual(len(launched), 1)
                script_path, launched_updates = launched[0]
                self.assertEqual(launched_updates, updates_dir)
                script_text = script_path.read_text(encoding="utf-8-sig")
                self.assertIn(f"$ToVersion = '{version}'", script_text)
                self.assertIn(str(extracted), script_text)
                self.assertTrue((updates_dir / "attempt.json").is_file())
                self.assertTrue(service.status()["auto_blocked"])
                # Calling install again while installing is a no-op.
                self.assertEqual(service.install()["state"], "installing")
                self.assertEqual(len(launched), 1)

                # A new service with a recent attempt for the same version is blocked.
                service2 = updater.UpdateService(
                    app_module.APP_VERSION,
                    platform="windows",
                    can_install=True,
                    updates_dir=updates_dir,
                    app_dir=app_dir,
                    feed_url=base + "/release.json",
                    pid=424242,
                    clock=lambda: now[0],
                    script_launcher=lambda script, updates: launched.append((script, updates)),
                )
                self.assertTrue(service2.check()["auto_blocked"])

                # The guard expires after an hour.
                now[0] += 3600.0
                self.assertFalse(service.status()["auto_blocked"])
                self.assertFalse(service2.status()["auto_blocked"])

    def test_service_android_download_and_install(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            version = next_version()
            serve = root / "serve"
            serve.mkdir()
            apk = serve / f"Kai-{version}-android.apk"
            apk.write_bytes(b"APK-BYTES-" * 2000)
            updates_dir = root / "app" / "data" / "updates"
            with serve_dir(serve) as base:
                assets = [asset_entry(apk.name, apk, base)]
                (serve / "release.json").write_text(json.dumps(make_release_json(version, assets)), encoding="utf-8")
                service = updater.UpdateService(
                    app_module.APP_VERSION,
                    platform="android",
                    updates_dir=updates_dir,
                    app_dir=root / "app",
                    feed_url=base + "/release.json",
                    pid=1,
                    clock=lambda: 5000.0,
                )
                self.assertTrue(service.status()["can_install"])
                self.assertEqual(service.check()["state"], "available")
                service.start_download()
                self.assertTrue(wait_for(lambda: service.status()["state"] in ("ready", "error")))
                status = service.status()
                self.assertEqual(status["state"], "ready", status.get("error"))
                apk_copy = updates_dir / apk.name
                self.assertEqual(apk_copy.read_bytes(), apk.read_bytes())
                installing = service.install()
                self.assertEqual(installing["state"], "installing")
                self.assertTrue(installing["android_install"])
                self.assertEqual(installing["apk_name"], apk.name)
                self.assertFalse(installing["restart_required"])
                self.assertTrue((updates_dir / "attempt.json").is_file())

    def test_service_android_delta_patch_download_and_install(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            version = next_version()
            serve = root / "serve"
            serve.mkdir()
            rng = random.Random(777)
            old_data = rng.randbytes(260_000)
            new_data = (
                old_data[:80_000]
                + b"NEW-APK-BYTES-" * 101
                + old_data[80_000:200_000]
                + old_data[200_000:]
                + b"TAIL"
            )
            source_apk = root / "installed" / "base.apk"
            source_apk.parent.mkdir(parents=True)
            source_apk.write_bytes(old_data)
            apk = serve / f"Kai-{version}-android.apk"
            apk.write_bytes(new_data)
            patch_file = serve / apk_delta.patch_name(version, app_module.APP_VERSION)
            apk_delta.make_patch(
                source_apk, apk, patch_file, source_version=app_module.APP_VERSION, target_version=version
            )
            self.assertLess(patch_file.stat().st_size, apk.stat().st_size)
            app_dir = root / "app"
            updates_dir = app_dir / "data" / "updates"
            with serve_dir(serve) as base:
                assets = [asset_entry(apk.name, apk, base), asset_entry(patch_file.name, patch_file, base)]
                (serve / "release.json").write_text(json.dumps(make_release_json(version, assets)), encoding="utf-8")
                service = updater.UpdateService(
                    app_module.APP_VERSION,
                    platform="android",
                    updates_dir=updates_dir,
                    app_dir=app_dir,
                    feed_url=base + "/release.json",
                    pid=1,
                    clock=lambda: 5000.0,
                    source_apk=source_apk,
                )
                checked = service.check()
                self.assertEqual(checked["state"], "available")
                self.assertTrue(checked["patch_available"])
                self.assertEqual(checked["patch_name"], patch_file.name)
                self.assertEqual(checked["patch_size"], patch_file.stat().st_size)
                self.assertEqual(checked["download_size"], patch_file.stat().st_size)
                self.assertEqual(checked["asset_size"], apk.stat().st_size)
                self.assertEqual(checked["sha256"], sha256_file(apk))
                self.assertNotIn("patch_url", checked)
                self.assertNotIn("patch_sha256", checked)

                started = service.start_download()
                self.assertEqual(started["state"], "downloading")
                self.assertEqual(started["total_bytes"], patch_file.stat().st_size)
                self.assertTrue(wait_for(lambda: service.status()["state"] in ("ready", "error")))
                status = service.status()
                self.assertEqual(status["state"], "ready", status.get("error"))
                dest = updates_dir / apk.name
                self.assertEqual(dest.read_bytes(), new_data)
                self.assertEqual(status["downloaded_bytes"], patch_file.stat().st_size)
                self.assertEqual(status["total_bytes"], patch_file.stat().st_size)
                self.assertEqual(status["sha256"], sha256_file(apk))
                leftovers = [p.name for p in updates_dir.iterdir()]
                self.assertFalse(any(name.endswith(".patch") for name in leftovers), leftovers)
                self.assertFalse(any(name.endswith(".part") for name in leftovers), leftovers)
                installing = service.install()
                self.assertTrue(installing["android_install"])
                self.assertEqual(installing["apk_name"], apk.name)

    def test_service_android_corrupt_patch_falls_back_to_full_apk(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            version = next_version()
            serve = root / "serve"
            serve.mkdir()
            rng = random.Random(888)
            old_data = rng.randbytes(180_000)
            new_data = old_data[:70_000] + b"CHANGED-BYTES-" * 60 + old_data[70_000:]
            source_apk = root / "installed" / "base.apk"
            source_apk.parent.mkdir(parents=True)
            source_apk.write_bytes(old_data)
            apk = serve / f"Kai-{version}-android.apk"
            apk.write_bytes(new_data)
            patch_file = serve / apk_delta.patch_name(version, app_module.APP_VERSION)
            # A downloaded patch that is not a valid Kai patch: its digest
            # matches the release entry, so only applying it fails and must
            # trigger the full APK download fallback.
            patch_file.write_bytes(b"NOT-A-VALID-PATCH" * 500)
            app_dir = root / "app"
            updates_dir = app_dir / "data" / "updates"
            with serve_dir(serve) as base:
                assets = [asset_entry(apk.name, apk, base), asset_entry(patch_file.name, patch_file, base)]
                (serve / "release.json").write_text(json.dumps(make_release_json(version, assets)), encoding="utf-8")
                service = updater.UpdateService(
                    app_module.APP_VERSION,
                    platform="android",
                    updates_dir=updates_dir,
                    app_dir=app_dir,
                    feed_url=base + "/release.json",
                    pid=1,
                    clock=lambda: 5000.0,
                    source_apk=source_apk,
                )
                checked = service.check()
                self.assertTrue(checked["patch_available"])
                self.assertEqual(checked["download_size"], patch_file.stat().st_size)
                started = service.start_download()
                self.assertEqual(started["total_bytes"], patch_file.stat().st_size)
                self.assertTrue(wait_for(lambda: service.status()["state"] in ("ready", "error")))
                status = service.status()
                self.assertEqual(status["state"], "ready", status.get("error"))
                dest = updates_dir / apk.name
                self.assertEqual(dest.read_bytes(), new_data)
                self.assertEqual(status["downloaded_bytes"], apk.stat().st_size)
                self.assertEqual(status["total_bytes"], apk.stat().st_size)
                leftovers = [p.name for p in updates_dir.iterdir()]
                self.assertFalse(any(name.endswith(".patch") for name in leftovers), leftovers)
                self.assertFalse(any(name.endswith(".part") for name in leftovers), leftovers)
                self.assertTrue(service.install()["android_install"])

    def test_service_android_patch_missing_uses_full_apk(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            version = next_version()
            serve = root / "serve"
            serve.mkdir()
            old_data = b"OLD-APK-" * 4000
            new_data = b"NEW-APK-" * 4500
            source_apk = root / "base.apk"
            source_apk.write_bytes(old_data)
            apk = serve / f"Kai-{version}-android.apk"
            apk.write_bytes(new_data)
            patch_file = serve / apk_delta.patch_name(version, app_module.APP_VERSION)
            patch_file.write_bytes(b"patch")
            app_dir = root / "app"
            updates_dir = app_dir / "data" / "updates"
            with serve_dir(serve) as base:
                assets = [asset_entry(apk.name, apk, base), asset_entry(patch_file.name, patch_file, base)]
                (serve / "release.json").write_text(json.dumps(make_release_json(version, assets)), encoding="utf-8")
                service = updater.UpdateService(
                    app_module.APP_VERSION,
                    platform="android",
                    updates_dir=updates_dir,
                    app_dir=app_dir,
                    feed_url=base + "/release.json",
                    pid=1,
                    clock=lambda: 5000.0,
                    source_apk=source_apk,
                )
                checked = service.check()
                self.assertTrue(checked["patch_available"])
                # The installed APK disappears after the check: the download
                # starts with the full APK instead of a useless patch.
                source_apk.unlink()
                started = service.start_download()
                self.assertEqual(started["total_bytes"], apk.stat().st_size)
                self.assertTrue(wait_for(lambda: service.status()["state"] in ("ready", "error")))
                status = service.status()
                self.assertEqual(status["state"], "ready", status.get("error"))
                self.assertEqual((updates_dir / apk.name).read_bytes(), new_data)
                self.assertEqual(status["downloaded_bytes"], apk.stat().st_size)
                leftovers = [p.name for p in updates_dir.iterdir()]
                self.assertFalse(any(name.endswith(".patch") for name in leftovers), leftovers)

    def test_service_download_failure_cleans_up(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            version = next_version()
            serve = root / "serve"
            serve.mkdir()
            zip_path = make_release_zip(serve / f"Kai-{version}-win64.zip", version)
            updates_dir = root / "app" / "data" / "updates"
            with serve_dir(serve) as base:
                bad = asset_entry(zip_path.name, zip_path, base, digest_override="0" * 64)
                (serve / "release.json").write_text(json.dumps(make_release_json(version, [bad])), encoding="utf-8")
                service = updater.UpdateService(
                    app_module.APP_VERSION,
                    platform="windows",
                    can_install=True,
                    updates_dir=updates_dir,
                    app_dir=root / "app",
                    feed_url=base + "/release.json",
                    pid=1,
                )
                self.assertEqual(service.check()["state"], "available")
                service.start_download()
                self.assertTrue(wait_for(lambda: service.status()["state"] in ("ready", "error")))
                status = service.status()
                self.assertEqual(status["state"], "error")
                self.assertIn("SHA-256", status["error"])
                self.assertFalse(status["downloaded"])
                self.assertFalse(status["ready"])
                leftovers = [p.name for p in updates_dir.iterdir()] if updates_dir.exists() else []
                self.assertFalse(any(name.endswith((".zip", ".part", ".apk")) for name in leftovers), leftovers)
                self.assertFalse(any(name.startswith("staging-") for name in leftovers), leftovers)
                with self.assertRaises(updater.UpdateError):
                    service.install()


class UpdateApiTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.serve = self.root / "serve"
        self.serve.mkdir()
        self.version = next_version()
        self._server_cm = None
        self.addCleanup(self._stop_server)

    def _start_server(self) -> str:
        self._server_cm = serve_dir(self.serve)
        return self._server_cm.__enter__()

    def _stop_server(self):
        if self._server_cm is not None:
            self._server_cm.__exit__(None, None, None)
            self._server_cm = None

    def _app(self, env: dict[str, str], db_name: str = "app.db"):
        db_path = self.root / db_name
        with mock.patch.dict(os.environ, env, clear=False):
            if "KAI_UPDATE_CAN_INSTALL" not in env:
                os.environ.pop("KAI_UPDATE_CAN_INSTALL", None)
            if "KAI_UPDATE_REPO" not in env:
                os.environ.pop("KAI_UPDATE_REPO", None)
            application = create_app(db_path=db_path)
        return application

    def _write_feed(self, version: str, assets: list[dict], name: str = "release.json") -> Path:
        feed = self.serve / name
        feed.write_text(json.dumps(make_release_json(version, assets)), encoding="utf-8")
        return feed

    def test_settings_auto_update_validation_and_persistence(self):
        app_obj = self._app({"KAI_PLATFORM": "windows"})
        client = app_obj.test_client()
        defaults = client.get("/api/settings").get_json()
        self.assertIs(defaults["auto_update"], False)
        res = client.put("/api/settings", json={"auto_update": True})
        self.assertEqual(res.status_code, 200)
        self.assertIs(res.get_json()["auto_update"], True)
        self.assertIs(client.get("/api/settings").get_json()["auto_update"], True)
        for bad in ("true", "false", 1, 0, None, [], {}):
            res = client.put("/api/settings", json={"auto_update": bad})
            self.assertEqual(res.status_code, 400, bad)
            self.assertIn("автообновления", res.get_json()["error"])
        self.assertIs(client.get("/api/settings").get_json()["auto_update"], True)
        res = client.put("/api/settings", json={"auto_update": False})
        self.assertEqual(res.status_code, 200)
        self.assertIs(res.get_json()["auto_update"], False)

        app2 = self._app({"KAI_PLATFORM": "windows"}, db_name="app.db")
        self.assertIs(app2.test_client().get("/api/settings").get_json()["auto_update"], False)

    def test_update_api_windows_flow(self):
        base = self._start_server()
        zip_path = make_release_zip(self.serve / f"Kai-{self.version}-win64.zip", self.version)
        assets = [asset_entry(zip_path.name, zip_path, base)]
        feed = self._write_feed(self.version, assets)
        app_obj = self._app({
            "KAI_PLATFORM": "windows",
            "KAI_UPDATE_CAN_INSTALL": "1",
            "KAI_UPDATE_FEED_URL": feed.as_uri(),
        })
        service = app_obj.config["UPDATE_SERVICE"]
        launched: list[tuple[Path, Path]] = []
        service._script_launcher = lambda script, updates: launched.append((script, updates))
        client = app_obj.test_client()

        status = client.get("/api/update/status").get_json()
        self.assertEqual(status["current_version"], app_module.APP_VERSION)
        self.assertEqual(status["platform"], "windows")
        self.assertTrue(status["can_install"])
        self.assertEqual(status["state"], "idle")

        res = client.post("/api/update/download")
        self.assertEqual(res.status_code, 409)
        self.assertIn("Сначала проверьте обновления", res.get_json()["error"])
        res = client.post("/api/update/install")
        self.assertEqual(res.status_code, 409)
        self.assertIn("ещё не скачано", res.get_json()["error"])

        res = client.post("/api/update/check")
        self.assertEqual(res.status_code, 200)
        checked = res.get_json()
        self.assertEqual(checked["state"], "available")
        self.assertEqual(checked["latest_version"], self.version)
        self.assertTrue(checked["update_available"])
        self.assertEqual(checked["asset_name"], zip_path.name)
        self.assertEqual(checked["sha256"], sha256_file(zip_path))
        self.assertEqual(checked["asset_size"], zip_path.stat().st_size)
        self.assertGreater(checked["checked_at"], 0)

        res = client.post("/api/update/download")
        self.assertEqual(res.status_code, 200)
        self.assertIn(res.get_json()["state"], ("downloading", "ready"))
        ready = wait_for(lambda: client.get("/api/update/status").get_json()["state"] in ("ready", "error"))
        self.assertTrue(ready)
        status = client.get("/api/update/status").get_json()
        self.assertEqual(status["state"], "ready", status.get("error"))
        self.assertTrue(status["ready"])
        self.assertTrue(status["downloaded"])
        self.assertEqual(status["progress"], 100.0)
        self.assertEqual(status["downloaded_bytes"], zip_path.stat().st_size)
        self.assertEqual(status["total_bytes"], zip_path.stat().st_size)

        updates_dir = Path(status["updates_dir"])
        self.assertEqual(updates_dir, self.root / "updates")
        extracted = updates_dir / f"staging-{self.version}" / f"Kai-{self.version}-win64"
        self.assertTrue((extracted / "Kai.exe").is_file())
        self.assertTrue((extracted / "static" / "js" / "update.js").is_file())

        res = client.post("/api/update/install")
        self.assertEqual(res.status_code, 200)
        installing = res.get_json()
        self.assertEqual(installing["state"], "installing")
        self.assertTrue(installing["installing"])
        self.assertTrue(installing["restart_required"])
        self.assertFalse(installing["android_install"])
        self.assertEqual(len(launched), 1)
        self.assertTrue(launched[0][0].is_file())
        self.assertEqual(launched[0][0].name, "apply_update.ps1")
        self.assertIn(f"$ToVersion = '{self.version}'", launched[0][0].read_text(encoding="utf-8-sig"))
        self.assertTrue((updates_dir / "attempt.json").is_file())
        status = client.get("/api/update/status").get_json()
        self.assertEqual(status["state"], "installing")
        self.assertTrue(status["auto_blocked"])

    def test_update_api_android_flow(self):
        base = self._start_server()
        apk = self.serve / f"Kai-{self.version}-android.apk"
        apk.write_bytes(b"ANDROID-APK-BODY" * 500)
        assets = [asset_entry(apk.name, apk, base)]
        feed = self._write_feed(self.version, assets)
        app_obj = self._app({
            "KAI_PLATFORM": "android",
            "KAI_UPDATE_CAN_INSTALL": "1",
            "KAI_UPDATE_FEED_URL": feed.as_uri(),
        })
        client = app_obj.test_client()
        status = client.get("/api/update/status").get_json()
        self.assertEqual(status["platform"], "android")
        self.assertTrue(status["can_install"])
        checked = client.post("/api/update/check").get_json()
        self.assertEqual(checked["state"], "available")
        self.assertEqual(checked["asset_name"], apk.name)
        self.assertEqual(client.post("/api/update/download").status_code, 200)
        self.assertTrue(wait_for(lambda: client.get("/api/update/status").get_json()["state"] in ("ready", "error")))
        status = client.get("/api/update/status").get_json()
        self.assertEqual(status["state"], "ready", status.get("error"))
        updates_dir = Path(status["updates_dir"])
        self.assertEqual((updates_dir / apk.name).read_bytes(), apk.read_bytes())
        res = client.post("/api/update/install")
        self.assertEqual(res.status_code, 200)
        installing = res.get_json()
        self.assertEqual(installing["state"], "installing")
        self.assertTrue(installing["android_install"])
        self.assertEqual(installing["apk_name"], apk.name)
        self.assertFalse(installing["restart_required"])
        self.assertTrue((updates_dir / "attempt.json").is_file())

    def test_update_api_source_mode_blocks_install_and_reports_errors(self):
        base = self._start_server()
        zip_path = make_release_zip(self.serve / f"Kai-{self.version}-win64.zip", self.version)
        assets = [asset_entry(zip_path.name, zip_path, base)]
        feed = self._write_feed(self.version, assets)
        app_obj = self._app({
            "KAI_PLATFORM": "windows",
            "KAI_UPDATE_FEED_URL": feed.as_uri(),
        })
        client = app_obj.test_client()
        self.assertFalse(client.get("/api/update/status").get_json()["can_install"])
        checked = client.post("/api/update/check").get_json()
        self.assertEqual(checked["state"], "available")
        self.assertFalse(checked["can_install"])
        self.assertEqual(client.post("/api/update/download").status_code, 200)
        self.assertTrue(wait_for(lambda: client.get("/api/update/status").get_json()["state"] in ("ready", "error")))
        self.assertEqual(client.get("/api/update/status").get_json()["state"], "ready")
        res = client.post("/api/update/install")
        self.assertEqual(res.status_code, 409)
        self.assertIn("только в установленной версии", res.get_json()["error"])
        self.assertEqual(client.get("/api/update/status").get_json()["state"], "ready")

        # Up-to-date release.
        up_to_date = self._write_feed(app_module.APP_VERSION, [], name="same.json")
        app_same = self._app({"KAI_PLATFORM": "windows", "KAI_UPDATE_FEED_URL": up_to_date.as_uri()}, db_name="same.db")
        res = app_same.test_client().post("/api/update/check").get_json()
        self.assertEqual(res["state"], "up_to_date")
        self.assertFalse(res["update_available"])
        self.assertEqual(res["latest_version"], app_module.APP_VERSION)

        # Missing release -> clean error state, not an exception.
        app_missing = self._app(
            {"KAI_PLATFORM": "windows", "KAI_UPDATE_FEED_URL": (self.serve / "nope.json").as_uri()},
            db_name="missing.db",
        )
        client_missing = app_missing.test_client()
        res = client_missing.post("/api/update/check")
        self.assertEqual(res.status_code, 200)
        payload = res.get_json()
        self.assertEqual(payload["state"], "error")
        self.assertIn("не найден", payload["error"])
        self.assertFalse(payload["update_available"])
        res = client_missing.post("/api/update/download")
        self.assertEqual(res.status_code, 409)
        self.assertIn("Сначала проверьте обновления", res.get_json()["error"])

        # Corrupted checksum is reported through the status endpoint.
        bad_feed = self._write_feed(self.version, [asset_entry(zip_path.name, zip_path, base, digest_override="0" * 64)], name="bad.json")
        app_bad = self._app({"KAI_PLATFORM": "windows", "KAI_UPDATE_FEED_URL": bad_feed.as_uri()}, db_name="bad.db")
        client_bad = app_bad.test_client()
        self.assertEqual(client_bad.post("/api/update/check").get_json()["state"], "available")
        self.assertEqual(client_bad.post("/api/update/download").status_code, 200)
        self.assertTrue(wait_for(lambda: client_bad.get("/api/update/status").get_json()["state"] in ("ready", "error")))
        status = client_bad.get("/api/update/status").get_json()
        self.assertEqual(status["state"], "error")
        self.assertIn("SHA-256", status["error"])
        self.assertFalse(status["ready"])


class LauncherApiTests(unittest.TestCase):
    def test_quit_for_update_destroys_window(self):
        api = launcher.LauncherApi()
        self.assertFalse(api.quit_for_update())

        class FakeWindow:
            destroyed = False

            def destroy(self):
                self.destroyed = True

        window = FakeWindow()
        api.attach(window)
        self.assertTrue(api.quit_for_update())
        self.assertTrue(window.destroyed)

    def test_open_external_only_allows_http_links(self):
        api = launcher.LauncherApi()
        with mock.patch.object(launcher.webbrowser, "open") as opened:
            self.assertFalse(api.open_external("file:///C:/Windows/System32/calc.exe"))
            self.assertFalse(api.open_external("javascript:alert(1)"))
            self.assertFalse(api.open_external(""))
            opened.assert_not_called()
            url = "https://github.com/kayamaraja/Kai/releases/latest"
            self.assertTrue(api.open_external(url))
            opened.assert_called_once_with(url)


if __name__ == "__main__":
    unittest.main()
