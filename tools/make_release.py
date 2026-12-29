"""Build the portable Windows release archive ``dist/Kai-<version>-win64.zip``.

The archive contains everything a normal user needs to run Kai offline:

* ``Kai.exe`` (single-file launcher; seeds and translations are embedded)
* ``static/`` (templates/vendor data and all offline audio)
* ``templates/``
* ``README.md``, ``docs/screenshots/`` (README images), ``LICENSE`` and ``ЗАПУСТИТЬ.txt``

Tests, tools, sources, local shortcuts and ``data/`` are not included.
``--exe PATH`` lets you package a freshly built launcher while the repo-root
``Kai.exe`` is still locked by a running instance.  ``SHA256SUMS.txt`` lists
the uploaded release assets: the Windows zip and, when already built, the
versioned Android APK from ``dist/``.

Usage:
    python tools/make_release.py [--exe path\\to\\Kai.exe]
"""
from __future__ import annotations

import argparse
import hashlib
import re
import shutil
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DIST = ROOT / "dist"
VERSION_FILE = ROOT / "tools" / "kai_version_info.txt"
STAGE_ROOT = ROOT / "data" / "tmp" / "release"
EXE = ROOT / "Kai.exe"
LICENSE = ROOT / "LICENSE"
README = ROOT / "README.md"
STORED_SUFFIXES = {".mp3", ".png", ".jpg", ".jpeg", ".ico", ".gif", ".zip"}


def version() -> str:
    match = re.search(r"StringStruct\('FileVersion',\s*'([^']+)'\)", VERSION_FILE.read_text(encoding="utf-8"))
    if not match:
        raise SystemExit(f"Не найдена версия в {VERSION_FILE}")
    return match.group(1)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest().upper()


def ignore_static(directory: str, names: list[str]) -> set[str]:
    ignored = {name for name in names if name.endswith(".lnk") or name == "__pycache__" or name.endswith(".pyc")}
    # Media of imported decks is generated at runtime and never shipped.
    if Path(directory).name == "audio":
        ignored.update(name for name in names if name in {"decks", "tmp"})
    return ignored


def launch_note(ver: str) -> str:
    return (
        f"Kai {ver} — как запустить\r\n"
        "\r\n"
        "1. Полностью распакуйте архив в любую папку (например, E:\\Kai или C:\\Kai).\r\n"
        "2. Запустите Kai.exe.\r\n"
        "   Если Windows покажет «Система Windows защитила ваш компьютер»:\r\n"
        "   нажмите «Подробнее» → «Выполнить в любом случае».\r\n"
        "3. При первом запуске рядом с Kai.exe появится папка data с базой,\r\n"
        "   настройками и журналом. Удаление папки data сбрасывает прогресс.\r\n"
        "\r\n"
        "Нужен Windows 10/11 x64 и Microsoft Edge WebView2 Runtime\r\n"
        "(в Windows 11 уже есть). Python и интернет не нужны.\r\n"
        "Подробности — в README.md.\r\n"
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build the portable Windows release archive")
    parser.add_argument(
        "--exe",
        default=str(EXE),
        help="Kai.exe to package (default: repo-root Kai.exe; useful when it is locked by a running instance)",
    )
    args = parser.parse_args(argv)
    exe = Path(args.exe).expanduser()
    if not exe.is_absolute():
        exe = (ROOT / exe).resolve()
    ver = version()
    name = f"Kai-{ver}-win64"
    stage = STAGE_ROOT / name
    zip_path = DIST / f"{name}.zip"
    sums_path = DIST / "SHA256SUMS.txt"
    apk_path = DIST / f"Kai-{ver}-android.apk"

    for required in (exe, LICENSE, README, ROOT / "static", ROOT / "templates"):
        if not required.exists():
            print(f"Не найдено: {required}", file=sys.stderr)
            return 1

    if stage.exists():
        shutil.rmtree(stage)
    stage.mkdir(parents=True)
    try:
        shutil.copy2(exe, stage / "Kai.exe")
        shutil.copy2(LICENSE, stage / "LICENSE")
        shutil.copy2(README, stage / "README.md")
        (stage / "ЗАПУСТИТЬ.txt").write_text(launch_note(ver), encoding="utf-8-sig")
        shutil.copytree(ROOT / "templates", stage / "templates", ignore=ignore_static)
        shutil.copytree(ROOT / "static", stage / "static", ignore=ignore_static)
        docs_dir = ROOT / "docs"
        if docs_dir.is_dir():
            shutil.copytree(docs_dir, stage / "docs", ignore=ignore_static)
        readme_images = sorted(set(re.findall(r"docs/screenshots/[A-Za-z0-9_.-]+\.png", README.read_text(encoding="utf-8"))))
        missing_images = [rel for rel in readme_images if not (stage / rel).is_file()]
        if missing_images:
            print("В README есть отсутствующие картинки: " + ", ".join(missing_images), file=sys.stderr)
            return 1

        DIST.mkdir(parents=True, exist_ok=True)
        if zip_path.exists():
            zip_path.unlink()
        file_count = 0
        with zipfile.ZipFile(zip_path, "w", allowZip64=True) as archive:
            for path in sorted(stage.rglob("*")):
                if not path.is_file():
                    continue
                arcname = f"{name}/{path.relative_to(stage).as_posix()}"
                suffix = path.suffix.lower()
                if suffix in STORED_SUFFIXES:
                    archive.write(path, arcname, compress_type=zipfile.ZIP_STORED)
                else:
                    archive.write(path, arcname, compress_type=zipfile.ZIP_DEFLATED, compresslevel=6)
                file_count += 1

        # Validate the archive by reading its central directory and listing names.
        with zipfile.ZipFile(zip_path) as archive:
            bad = archive.testzip()
            if bad is not None:
                print(f"Повреждённый файл в архиве: {bad}", file=sys.stderr)
                return 1
            names = archive.namelist()
        required_names = {
            f"{name}/Kai.exe",
            f"{name}/LICENSE",
            f"{name}/README.md",
            f"{name}/ЗАПУСТИТЬ.txt",
            f"{name}/templates/index.html",
            f"{name}/static/icon/kai.ico",
            f"{name}/static/vendor/components.json",
            f"{name}/static/audio/zhonga-001.mp3",
            *(f"{name}/{rel}" for rel in readme_images),
        }
        missing = sorted(required_names - set(names))
        if missing:
            print("В архиве нет обязательных файлов: " + ", ".join(missing), file=sys.stderr)
            return 1
        forbidden = [
            item for item in names
            if item.endswith(".lnk") or "/data/" in item or "/tests/" in item or "/tools/" in item
        ]
        if forbidden:
            print("В архиве лишние файлы: " + ", ".join(forbidden[:10]), file=sys.stderr)
            return 1

        zip_sha = sha256(zip_path)
        sums = [f"{zip_sha}  {zip_path.name}"]
        if apk_path.is_file():
            sums.append(f"{sha256(apk_path)}  {apk_path.name}")
        patch_paths = sorted(DIST.glob(f"Kai-{ver}-from-*-android.patch"))
        for patch_path in patch_paths:
            sums.append(f"{sha256(patch_path)}  {patch_path.name}")
        sums_path.write_text("\n".join(sums) + "\n", encoding="utf-8")
        print(f"OK: {zip_path} ({zip_path.stat().st_size:,} байт, файлов: {file_count})")
        print("SHA256", zip_sha)
        if apk_path.is_file():
            print(f"APK: {apk_path.name} ({apk_path.stat().st_size:,} байт), сумма добавлена в {sums_path.name}")
        for patch_path in patch_paths:
            print(f"Патч: {patch_path.name} ({patch_path.stat().st_size:,} байт), сумма добавлена в {sums_path.name}")
        print(f"Списки сумм: {sums_path}")
        return 0
    finally:
        shutil.rmtree(stage, ignore_errors=True)
        try:
            STAGE_ROOT.rmdir()
        except OSError:
            pass


if __name__ == "__main__":
    raise SystemExit(main())
