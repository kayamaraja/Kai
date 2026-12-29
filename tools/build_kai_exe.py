"""Build the single-file Windows launcher ``Kai.exe`` with PyInstaller.

The exe contains Python, Flask, pywebview/pythonnet, the WebView2 glue and the
compressed bundled data (``kai_seed_data.py``); templates, static files, audio,
the database and data/tmp stay outside next to Kai.exe (see README).
PyInstaller intermediates stay in ``data/tmp`` inside the project.

Portable builds leave PyInstaller's runtime-tmpdir unset (system ``%TEMP%``).
For local builds with a fixed runtime temp directory set ``KAI_RUNTIME_TMPDIR``
(for example ``E:\\Kai\\data\\tmp``) before building.
"""
from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TMP = ROOT / "data" / "tmp"
EXE = ROOT / "Kai.exe"
ICON = ROOT / "static" / "icon" / "kai.ico"
VERSION_FILE = ROOT / "tools" / "kai_version_info.txt"
BUILD_DIR = TMP / "pyinstaller-build"
SPEC_DIR = TMP / "pyinstaller-spec"


def main() -> int:
    if not ICON.is_file():
        print("Icon not found:", ICON, file=sys.stderr)
        return 1
    TMP.mkdir(parents=True, exist_ok=True)
    runtime_tmpdir = (os.environ.get("KAI_RUNTIME_TMPDIR") or "").strip()
    env = os.environ.copy()
    env["TEMP"] = str(TMP)
    env["TMP"] = str(TMP)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    cmd = [
        sys.executable,
        "-B",
        "-X",
        "utf8",
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onefile",
        "--windowed",
        "--name",
        "Kai",
        "--icon",
        str(ICON),
        "--version-file",
        str(VERSION_FILE),
        "--distpath",
        str(ROOT),
        "--workpath",
        str(BUILD_DIR),
        "--specpath",
        str(SPEC_DIR),
    ]
    if runtime_tmpdir:
        cmd.extend(["--runtime-tmpdir", runtime_tmpdir])
    hidden_modules = (
        "kai",
        "kai.__main__",
        "kai.apk_delta",
        "kai.apkg_import",
        "kai.app",
        "kai.backup_service",
        "kai.context_words",
        "kai.kai_dictionary",
        "kai.kai_seed_data",
        "kai.launcher",
        "kai.pinyin_utils",
        "kai.settings_store",
        "kai.srs",
        "kai.updater",
    )
    cmd.extend([
        "--collect-all",
        "webview",
        "--collect-all",
        "pythonnet",
        "--collect-all",
        "clr_loader",
    ])
    for module_name in hidden_modules:
        cmd.extend(["--hidden-import", module_name])
    cmd.extend([
        "--exclude-module",
        "playwright",
        str(ROOT / "kai" / "launcher.py"),
    ])
    print("Building", EXE)
    result = subprocess.run(cmd, cwd=str(ROOT), env=env)
    if result.returncode != 0 or not EXE.is_file():
        print("PyInstaller build failed:", result.returncode, file=sys.stderr)
        return 1
    shutil.rmtree(BUILD_DIR, ignore_errors=True)
    shutil.rmtree(SPEC_DIR, ignore_errors=True)
    size = EXE.stat().st_size
    digest = hashlib.sha256(EXE.read_bytes()).hexdigest().upper()
    print(f"Built {EXE} ({size:,} bytes)")
    print("SHA256", digest)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
