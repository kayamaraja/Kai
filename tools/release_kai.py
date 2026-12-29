"""Build, verify and publish Kai releases.

Commands
--------
``build``    Build the Windows launcher (``Kai.exe``) and the Android APK in
             parallel, then pack ``dist/Kai-<version>-win64.zip`` and
             ``dist/SHA256SUMS.txt`` with ``tools/make_release.py``.
``check``    Verify the release artifacts in ``dist/``: SHA-256 sums, archive
             integrity, Windows zip contents, Android APK contents and that
             the packed web files and version match the current repository.
``publish``  Create (or reuse) a draft GitHub release for tag ``v<version>``,
             upload the zip, APK and ``SHA256SUMS.txt`` one by one with
             ``curl`` directly (no proxy unless ``--proxy`` is given), check
             sizes and SHA-256 reported by GitHub, then publish the release.
             The tag must already be pushed and point at HEAD; the script
             never runs ``git add``, ``commit`` or ``tag``.
``all``      ``build`` + ``check`` + ``publish``.  Publish requirements
             (notes file, gh token, clean tree, pushed tag) are checked
             before the build starts.

The version is read from ``tools/kai_version_info.txt``.  Release notes are
taken from ``data/tmp/release-notes-<version>.md`` (or ``--notes PATH``).
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import marshal
import os
import re
import shutil
import subprocess
import sys
import time
import types
import urllib.error
import urllib.parse
import urllib.request
import zipfile
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOOLS = ROOT / "tools"
DIST = ROOT / "dist"
TMP = ROOT / "data" / "tmp"
VERSION_FILE = TOOLS / "kai_version_info.txt"
BUILD_LOG_DIR = TMP / "release-build"
DEFAULT_REPO = "kayamaraja/Kai"
API_BASE = "https://api.github.com"
UPLOAD_BASE = "https://uploads.github.com"
PROXY_ENV_KEYS = (
    "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY",
    "http_proxy", "https_proxy", "all_proxy", "no_proxy",
)
CURL_SPEED_LIMIT = "10240"      # bytes/sec: abort a stalled upload after 60 s below 10 KB/s
CURL_SPEED_TIME = "60"
CURL_MAX_TIME = "1800"
APK_PYC_MODULES = (
    "android_entry.pyc",
    "kai/__init__.pyc",
    "kai/apk_delta.pyc",
    "kai/app.pyc",
    "kai/apkg_import.pyc",
    "kai/backup_service.pyc",
    "kai/context_words.pyc",
    "kai/kai_dictionary.pyc",
    "kai/kai_seed_data.pyc",
    "kai/pinyin_utils.pyc",
    "kai/settings_store.pyc",
    "kai/srs.pyc",
    "kai/updater.pyc",
)
MIN_DELTA_BASE_VERSION = (1, 4, 0)
ZIP_FORBIDDEN_PARTS = ("/data/", "/tests/", "/tools/", "/static/audio/decks/", "/static/audio/tmp/")


class PublishError(RuntimeError):
    """User-facing error while preparing or publishing a GitHub release."""


class ApiError(RuntimeError):
    def __init__(self, status: int, message: str, body: str = ""):
        super().__init__(message)
        self.status = status
        self.body = body


# --------------------------------------------------------------------------- helpers


def configure_console() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except (OSError, ValueError):
                pass


def read_version() -> str:
    text = VERSION_FILE.read_text(encoding="utf-8")
    match = re.search(r"StringStruct\('FileVersion',\s*'([^']+)'\)", text)
    if not match:
        raise SystemExit(f"Не найдена версия в {VERSION_FILE}")
    ver = match.group(1).strip()
    if not re.fullmatch(r"\d+\.\d+\.\d+", ver):
        raise SystemExit(f"Неожиданный формат версии в {VERSION_FILE}: {ver!r}")
    return ver


def version_tuple(value: str) -> tuple[int, int, int]:
    parts = [int(part) for part in value.split(".")]
    return parts[0], parts[1], parts[2]


def previous_delta_apk(ver: str) -> tuple[str, Path] | None:
    """Newest APK in dist/ that can be a base for an Android delta patch.

    Only versions from 1.4.0 on understand delta patches; older updaters always
    download the full APK.
    """
    current = version_tuple(ver)
    best: tuple[tuple[int, int, int], str, Path] | None = None
    if not DIST.is_dir():
        return None
    for path in DIST.glob("Kai-*-android.apk"):
        match = re.fullmatch(r"Kai-(\d+\.\d+\.\d+)-android\.apk", path.name)
        if not match:
            continue
        candidate = version_tuple(match.group(1))
        if MIN_DELTA_BASE_VERSION <= candidate < current and (best is None or candidate > best[0]):
            best = (candidate, match.group(1), path)
    if best is None:
        return None
    return best[1], best[2]


def delta_patch_path(ver: str, prev_ver: str) -> Path:
    return DIST / f"Kai-{ver}-from-{prev_ver}-android.patch"


def artifact_paths(ver: str) -> dict[str, Path]:
    paths = {
        "zip": DIST / f"Kai-{ver}-win64.zip",
        "apk": DIST / f"Kai-{ver}-android.apk",
        "sums": DIST / "SHA256SUMS.txt",
    }
    previous = previous_delta_apk(ver)
    if previous is not None:
        paths["patch"] = delta_patch_path(ver, previous[0])
    return paths


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest().upper()


def file_crc_size(path: Path) -> tuple[int, int]:
    crc = 0
    size = 0
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            size += len(chunk)
            crc = zlib.crc32(chunk, crc)
    return crc & 0xFFFFFFFF, size


def same_streams(left, right) -> bool:
    while True:
        a = left.read(1024 * 1024)
        b = right.read(1024 * 1024)
        if a != b:
            return False
        if not a:
            return True


def human_size(size: int) -> str:
    if size >= 1024 * 1024:
        return f"{size / (1024 * 1024):.1f} МБ"
    if size >= 1024:
        return f"{size / 1024:.1f} КБ"
    return f"{size} Б"


def collect_web_files(mode: str) -> dict[str, Path]:
    """Files of templates/ and static/ that must be packed in the zip or APK."""
    files: dict[str, Path] = {}
    for top in ("templates", "static"):
        base = ROOT / top
        if not base.is_dir():
            continue
        for path in sorted(base.rglob("*")):
            if not path.is_file():
                continue
            rel = path.relative_to(ROOT).as_posix()
            if rel.startswith(("static/audio/decks/", "static/audio/tmp/")):
                continue
            if path.suffix.lower() in {".lnk", ".pyc"} or "__pycache__" in path.parts:
                continue
            files[rel] = path
    return files


def readme_screenshots() -> list[str]:
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    return sorted(set(re.findall(r"docs/screenshots/[A-Za-z0-9_.-]+\.png", text)))


def pyc_version_strings(blob: bytes) -> set[str] | None:
    """Collect x.y.z string constants from a Python 3.12 .pyc without executing it."""
    try:
        code = marshal.loads(blob[16:])
    except Exception:
        return None
    found: set[str] = set()
    seen: set[int] = set()
    stack = [code]
    while stack:
        item = stack.pop()
        if id(item) in seen:
            continue
        seen.add(id(item))
        if isinstance(item, str):
            if re.fullmatch(r"\d+\.\d+\.\d+", item):
                found.add(item)
        elif isinstance(item, types.CodeType):
            stack.extend(item.co_consts)
    return found


# --------------------------------------------------------------------------- check


def check_repo(ver: str, fail) -> bool:
    ok = True
    problems: list[str] = []
    vtext = VERSION_FILE.read_text(encoding="utf-8")
    product = re.search(r"StringStruct\('ProductVersion',\s*'([^']+)'\)", vtext)
    if not product or product.group(1).strip() != ver:
        problems.append(f"ProductVersion в kai_version_info.txt не совпадает с {ver}")
    parts = [int(p) for p in ver.split(".")]
    tuple_text = f"filevers=({parts[0]}, {parts[1]}, {parts[2]}, 0)"
    if tuple_text not in vtext:
        problems.append(f"в kai_version_info.txt нет {tuple_text}")
    app_text = (ROOT / "kai" / "app.py").read_text(encoding="utf-8")
    match = re.search(r'APP_VERSION\s*=\s*\(os\.environ\.get\("KAI_VERSION"\)\s*or\s*"([^"]+)"\)', app_text)
    if not match or match.group(1) != ver:
        problems.append(f"APP_VERSION в kai/app.py не совпадает с {ver}")
    readme_text = (ROOT / "README.md").read_text(encoding="utf-8")
    for needle in (f"Kai-{ver}-win64.zip", f"Kai-{ver}-android.apk"):
        if needle not in readme_text:
            problems.append(f"README.md не упоминает {needle}")
    for rel in readme_screenshots():
        if not (ROOT / rel).is_file():
            problems.append(f"README.md ссылается на отсутствующий скриншот {rel}")
    if problems:
        ok = False
        for problem in problems:
            fail(problem)
    else:
        print(f"[check] OK   версия {ver}: kai_version_info.txt, app.py и README.md согласованы", flush=True)
    return ok


def check_sums(paths: dict[str, Path], fail, digests: dict[str, str], sizes: dict[str, int]) -> None:
    sums_path = paths["sums"]
    zip_path, apk_path = paths["zip"], paths["apk"]
    patch_path = paths.get("patch")
    expected = {zip_path.name: zip_path, apk_path.name: apk_path}
    if patch_path is not None:
        expected[patch_path.name] = patch_path
    checks = [("Windows-архив", zip_path), ("APK", apk_path)]
    if patch_path is not None:
        checks.append(("дельта-патч APK", patch_path))
    checks.append(("SHA256SUMS.txt", sums_path))
    for label, path in checks:
        if not path.is_file():
            fail(f"нет файла {path} ({label})")
    if not sums_path.is_file() or any(not path.is_file() for path in expected.values()):
        return
    entries: dict[str, str] = {}
    bad_lines = []
    for line in sums_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        match = re.match(r"^([0-9A-Fa-f]{64})\s+\*?(.+)$", line)
        if not match:
            bad_lines.append(line[:80])
            continue
        entries[match.group(2).strip()] = match.group(1).upper()
    if bad_lines:
        fail("непонятные строки в SHA256SUMS.txt: " + "; ".join(bad_lines))
    if set(entries) != set(expected):
        fail(
            "SHA256SUMS.txt должен перечислять ровно "
            + ", ".join(sorted(expected))
            + "; в файле: "
            + (", ".join(sorted(entries)) or "(пусто)")
        )
    sums_ok = not bad_lines and set(entries) == set(expected)
    for name, path in expected.items():
        actual = sha256_file(path)
        digests[name] = actual
        sizes[name] = path.stat().st_size
        listed = entries.get(name)
        if listed != actual:
            sums_ok = False
            fail(f"SHA-256 не совпадает для {name}: в SHA256SUMS.txt {listed}, фактически {actual}")
    if sums_ok:
        print(
            "[check] OK   SHA256SUMS.txt: "
            + ", ".join(f"{name} ({human_size(sizes[name])})" for name in sorted(expected))
            + " — суммы совпадают",
            flush=True,
        )


def check_windows_zip(ver: str, paths: dict[str, Path], fail) -> None:
    path = paths["zip"]
    if not path.is_file():
        return
    name = path.name
    prefix = f"Kai-{ver}-win64/"
    problems: list[str] = []
    try:
        with zipfile.ZipFile(path) as archive:
            bad = archive.testzip()
            if bad is not None:
                fail(f"повреждённый файл в {name}: {bad}")
                return
            infos = {zi.filename: zi for zi in archive.infolist() if not zi.is_dir()}
            names = set(infos)
            outside = sorted(n for n in names if not n.startswith(prefix))
            if outside:
                problems.append(f"файлы вне папки {prefix}: {', '.join(outside[:5])}")
            required = {
                prefix + "Kai.exe",
                prefix + "LICENSE",
                prefix + "README.md",
                prefix + "ЗАПУСТИТЬ.txt",
                prefix + "templates/index.html",
                prefix + "static/icon/kai.ico",
                prefix + "static/vendor/components.json",
                prefix + "static/audio/zhonga-001.mp3",
            }
            required.update(prefix + rel for rel in readme_screenshots())
            missing = sorted(required - names)
            if missing:
                problems.append("нет обязательных файлов: " + ", ".join(m.replace(prefix, "") for m in missing[:8]))
            forbidden = sorted(
                n for n in names
                if n.endswith(".lnk")
                or n.endswith(".pyc")
                or "__pycache__" in n
                or any(part in n for part in ZIP_FORBIDDEN_PARTS)
            )
            if forbidden:
                problems.append("лишние файлы: " + ", ".join(n.replace(prefix, "") for n in forbidden[:8]))
            if prefix + "README.md" in names and archive.read(prefix + "README.md") != (ROOT / "README.md").read_bytes():
                problems.append("README.md в архиве не совпадает с текущим README.md")
            root_exe = ROOT / "Kai.exe"
            if prefix + "Kai.exe" in names and root_exe.is_file():
                with archive.open(prefix + "Kai.exe") as packed, root_exe.open("rb") as current:
                    if not same_streams(packed, current):
                        problems.append(f"Kai.exe в {name} не совпадает с Kai.exe в корне — пересоберите make_release.py")
            elif not root_exe.is_file():
                problems.append("в корне нет Kai.exe для сверки с архивом")
            expected = collect_web_files("zip")
            actual = {
                n[len(prefix):]: zi
                for n, zi in infos.items()
                if n.startswith(prefix + "static/") or n.startswith(prefix + "templates/")
            }
            missing_web = sorted(set(expected) - set(actual))
            extra_web = sorted(set(actual) - set(expected))
            if missing_web:
                problems.append(f"в архиве нет {len(missing_web)} файлов static/templates, например: " + ", ".join(missing_web[:5]))
            if extra_web:
                problems.append(f"в архиве лишние файлы static/templates: " + ", ".join(extra_web[:5]))
            stale: list[str] = []
            for rel in sorted(set(expected) & set(actual)):
                crc, size = file_crc_size(expected[rel])
                zi = actual[rel]
                if zi.CRC != crc or zi.file_size != size:
                    stale.append(rel)
            if stale:
                problems.append(f"{len(stale)} файлов в архиве отличаются от текущих в репозитории, например: " + ", ".join(stale[:5]))
    except zipfile.BadZipFile as exc:
        fail(f"{name}: не zip-архив ({exc})")
        return
    if problems:
        for problem in problems:
            fail(f"{name}: {problem}")
    else:
        print(
            f"[check] OK   {name}: {human_size(path.stat().st_size)}, {len(names):,} файлов, "
            "целостность и содержимое совпадают с репозиторием",
            flush=True,
        )


def check_apk(ver: str, paths: dict[str, Path], fail) -> None:
    path = paths["apk"]
    if not path.is_file():
        return
    name = path.name
    problems: list[str] = []
    try:
        with zipfile.ZipFile(path) as archive:
            bad = archive.testzip()
            if bad is not None:
                fail(f"повреждённый файл в {name}: {bad}")
                return
            names = set(archive.namelist())
            required = {"AndroidManifest.xml", "classes.dex", "assets/webroot.zip", "assets/chaquopy/app.imy"}
            missing = sorted(required - names)
            if missing:
                problems.append("нет файлов: " + ", ".join(missing))
            abis = {n.split("/")[1] for n in names if n.startswith("lib/") and n.endswith(".so") and len(n.split("/")) > 2}
            for abi in ("arm64-v8a", "x86_64"):
                if abi not in abis:
                    problems.append(f"нет нативных библиотек для {abi}")
            webroot_files = 0
            if "assets/webroot.zip" in names:
                with zipfile.ZipFile(io.BytesIO(archive.read("assets/webroot.zip"))) as webroot:
                    wbad = webroot.testzip()
                    if wbad is not None:
                        problems.append(f"повреждённый файл в assets/webroot.zip: {wbad}")
                    winfos = {zi.filename: zi for zi in webroot.infolist() if not zi.is_dir()}
                webroot_files = len(winfos)
                expected = collect_web_files("apk")
                missing_web = sorted(set(expected) - set(winfos))
                extra_web = sorted(set(winfos) - set(expected))
                if missing_web:
                    problems.append(f"в webroot.zip нет {len(missing_web)} файлов, например: " + ", ".join(missing_web[:5]))
                if extra_web:
                    problems.append("в webroot.zip лишние файлы: " + ", ".join(extra_web[:5]))
                stale = []
                for rel in sorted(set(expected) & set(winfos)):
                    crc, size = file_crc_size(expected[rel])
                    zi = winfos[rel]
                    if zi.CRC != crc or zi.file_size != size:
                        stale.append(rel)
                if stale:
                    problems.append(
                        f"{len(stale)} файлов в webroot.zip отличаются от текущих в репозитории, например: "
                        + ", ".join(stale[:5])
                    )
            if "assets/chaquopy/app.imy" in names:
                try:
                    with zipfile.ZipFile(io.BytesIO(archive.read("assets/chaquopy/app.imy"))) as imy:
                        inames = set(imy.namelist())
                        missing_pyc = sorted(m for m in APK_PYC_MODULES if m not in inames)
                        if missing_pyc:
                            problems.append("в app.imy нет модулей: " + ", ".join(missing_pyc))
                        found = pyc_version_strings(imy.read("kai/app.pyc")) if "kai/app.pyc" in inames else None
                    if found is None:
                        print("[check]      версия в kai/app.pyc не проверена (нужен Python 3.12)", flush=True)
                    elif ver not in found:
                        problems.append(f"kai/app.pyc в APK не содержит версию {ver} (найдено: {', '.join(sorted(found)) or 'нет'})")
                except (zipfile.BadZipFile, KeyError) as exc:
                    problems.append(f"не удалось прочитать assets/chaquopy/app.imy: {exc}")
    except zipfile.BadZipFile as exc:
        fail(f"{name}: не zip-архив ({exc})")
        return
    if problems:
        for problem in problems:
            fail(f"{name}: {problem}")
    else:
        print(
            f"[check] OK   {name}: {human_size(path.stat().st_size)}, ABI arm64-v8a/x86_64, "
            f"webroot {webroot_files:,} файлов совпадает с репозиторием, версия {ver} в app.pyc",
            flush=True,
        )


def check_android_patch(ver: str, paths: dict[str, Path], fail) -> None:
    patch_path = paths.get("patch")
    apk_path = paths["apk"]
    if patch_path is None or not patch_path.is_file() or not apk_path.is_file():
        return
    previous = previous_delta_apk(ver)
    if previous is None:
        fail(f"{patch_path.name}: не найден предыдущий APK для проверки патча")
        return
    prev_ver, prev_path = previous
    tmp = TMP / f"patch-check-{ver}.apk"
    try:
        if str(ROOT) not in sys.path:
            sys.path.insert(0, str(ROOT))
        from kai import apk_delta

        apk_delta.apply_patch(prev_path, patch_path, tmp)
        if sha256_file(tmp) != sha256_file(apk_path):
            fail(f"{patch_path.name}: результат применения к {prev_path.name} не совпадает с {apk_path.name}")
            return
        patch_size = patch_path.stat().st_size
        apk_size = apk_path.stat().st_size
        saved = (1 - patch_size / apk_size) * 100 if apk_size else 0
        print(
            f"[check] OK   {patch_path.name}: {human_size(patch_size)} вместо {human_size(apk_size)} "
            f"(-{saved:.1f}%), из {prev_path.name} получается {apk_path.name}",
            flush=True,
        )
    except Exception as exc:  # noqa: BLE001 - report as a release check failure
        fail(f"{patch_path.name}: не применяется к {prev_path.name}: {exc}")
    finally:
        tmp.unlink(missing_ok=True)
        Path(str(tmp) + ".part").unlink(missing_ok=True)


def run_checks(ver: str) -> tuple[list[str], dict[str, str], dict[str, int]]:
    errors: list[str] = []
    digests: dict[str, str] = {}
    sizes: dict[str, int] = {}

    def fail(message: str) -> None:
        errors.append(message)
        print(f"[check] FAIL {message}", flush=True)

    paths = artifact_paths(ver)
    print(f"[check] Проверка артефактов Kai {ver} в {DIST}", flush=True)
    check_repo(ver, fail)
    check_sums(paths, fail, digests, sizes)
    check_windows_zip(ver, paths, fail)
    check_apk(ver, paths, fail)
    check_android_patch(ver, paths, fail)
    if errors:
        print(f"[check] Ошибок: {len(errors)}", flush=True)
    else:
        print("[check] Всё в порядке.", flush=True)
    return errors, digests, sizes


# --------------------------------------------------------------------------- build


def tail_lines(path: Path, count: int, max_bytes: int = 16384) -> str:
    try:
        with path.open("rb") as handle:
            handle.seek(0, os.SEEK_END)
            size = handle.tell()
            handle.seek(max(0, size - max_bytes))
            data = handle.read()
    except OSError:
        return ""
    lines = [line.rstrip() for line in data.decode("utf-8", "replace").splitlines() if line.strip()]
    return "\n".join(lines[-count:])


def tail_line(path: Path) -> str:
    lines = [line.strip() for line in tail_lines(path, 1, 4096).splitlines() if line.strip()]
    if not lines:
        return ""
    line = lines[-1]
    return line if len(line) <= 150 else line[:147] + "…"


def build_android_patch(ver: str) -> Path | None:
    """Create ``Kai-<ver>-from-<prev>-android.patch`` when a base APK exists."""
    previous = previous_delta_apk(ver)
    if previous is None:
        print(
            f"[build] В dist/ нет APK предыдущей версии (>= {'.'.join(str(p) for p in MIN_DELTA_BASE_VERSION)}) — "
            "дельта-патч не нужен.",
            flush=True,
        )
        return None
    prev_ver, prev_path = previous
    apk_path = DIST / f"Kai-{ver}-android.apk"
    if not apk_path.is_file():
        raise FileNotFoundError(f"нет свежесобранного APK: {apk_path}")
    out = delta_patch_path(ver, prev_ver)
    for stale in DIST.glob(f"Kai-{ver}-from-*-android.patch"):
        if stale.name != out.name:
            stale.unlink(missing_ok=True)
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from kai import apk_delta

    print(
        f"[build] Дельта-патч {out.name}: {prev_path.name} ({human_size(prev_path.stat().st_size)}) → "
        f"{apk_path.name} ({human_size(apk_path.stat().st_size)})…",
        flush=True,
    )
    started = time.time()
    header = apk_delta.make_patch(
        prev_path,
        apk_path,
        out,
        source_version=prev_ver,
        target_version=ver,
    )
    saved = header.get("savings", 0) * 100
    print(
        f"[build] Готово: {out.name} ({human_size(out.stat().st_size)}, -{saved:.1f}% от APK, "
        f"{time.time() - started:.0f} с)",
        flush=True,
    )
    return out


def cmd_build(ver: str, _args) -> int:
    BUILD_LOG_DIR.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    no_window = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    jobs_spec = [
        ("Kai.exe", [sys.executable, "-B", "-X", "utf8", str(TOOLS / "build_kai_exe.py")], BUILD_LOG_DIR / "kai-exe.log"),
        ("APK", [sys.executable, "-B", "-X", "utf8", str(TOOLS / "build_android_apk.py")], BUILD_LOG_DIR / "android-apk.log"),
    ]
    started = time.time()
    jobs = []
    try:
        for label, cmd, log_path in jobs_spec:
            print(f"[build] Старт: {label} (лог: {log_path.relative_to(ROOT)})", flush=True)
            log_handle = log_path.open("wb")
            proc = subprocess.Popen(
                cmd, cwd=str(ROOT), env=env, stdout=log_handle, stderr=subprocess.STDOUT, creationflags=no_window
            )
            jobs.append({"label": label, "proc": proc, "log": log_handle, "log_path": log_path, "t0": time.time(), "done": None})
        last_beat = 0.0
        while any(job["done"] is None for job in jobs):
            for job in jobs:
                if job["done"] is not None:
                    continue
                rc = job["proc"].poll()
                if rc is None:
                    continue
                job["done"] = rc
                job["log"].close()
                elapsed = time.time() - job["t0"]
                if rc == 0:
                    print(f"[build] Готово: {job['label']} за {elapsed:.0f} с", flush=True)
                else:
                    print(f"[build] ОШИБКА: {job['label']} завершился с кодом {rc} за {elapsed:.0f} с. Последние строки лога:", flush=True)
                    print(tail_lines(job["log_path"], 30) or "(лог пуст)", flush=True)
            if any(job["done"] is None for job in jobs) and time.time() - last_beat >= 15:
                last_beat = time.time()
                parts = []
                for job in jobs:
                    if job["done"] is None:
                        detail = tail_line(job["log_path"]) or "…"
                        parts.append(f"{job['label']}: идёт {time.time() - job['t0']:.0f} с — {detail}")
                    else:
                        parts.append(f"{job['label']}: {'готово' if job['done'] == 0 else 'ошибка'}")
                print(f"[build] {int(time.time() - started)} с | " + " | ".join(parts), flush=True)
            time.sleep(0.5)
    except KeyboardInterrupt:
        for job in jobs:
            if job["done"] is None:
                try:
                    job["proc"].terminate()
                except OSError:
                    pass
        for job in jobs:
            try:
                job["log"].close()
            except OSError:
                pass
        print("[build] Прервано пользователем.", file=sys.stderr, flush=True)
        return 130
    failed = [job for job in jobs if job["done"] != 0]
    if failed:
        print("[build] Сборка не удалась: " + ", ".join(job["label"] for job in failed), file=sys.stderr, flush=True)
        return 1
    try:
        build_android_patch(ver)
    except Exception as exc:  # noqa: BLE001 - patch failure must fail the release build
        print(f"[build] Не удалось собрать дельта-патч APK: {exc}", file=sys.stderr, flush=True)
        return 1
    print("[build] Сборка win64-архива и SHA256SUMS.txt…", flush=True)
    result = subprocess.run(
        [sys.executable, "-B", "-X", "utf8", str(TOOLS / "make_release.py")], cwd=str(ROOT)
    )
    if result.returncode != 0:
        print("[build] make_release.py завершился с ошибкой.", file=sys.stderr, flush=True)
        return 1
    print(f"[build] Готово за {time.time() - started:.0f} с.", flush=True)
    return 0


# --------------------------------------------------------------------------- publish


def find_tool(env_var: str, names: tuple[str, ...], windows_paths: tuple[str, ...] = ()) -> str:
    explicit = (os.environ.get(env_var) or "").strip()
    if explicit:
        if Path(explicit).is_file():
            return explicit
        found = shutil.which(explicit)
        if found:
            return found
        raise PublishError(f"{env_var}={explicit}: файл не найден")
    for name in names:
        found = shutil.which(name)
        if found:
            return found
    if os.name == "nt":
        for raw in windows_paths:
            candidate = Path(os.path.expandvars(raw))
            if candidate.is_file():
                return str(candidate)
    raise PublishError(f"Не найдена программа {names[0]} (добавьте её в PATH).")


def github_token() -> str:
    for key in ("GH_TOKEN", "GITHUB_TOKEN"):
        value = (os.environ.get(key) or "").strip()
        if value:
            return value
    try:
        gh = find_tool("GH", ("gh", "gh.exe"), (r"%ProgramFiles%\GitHub CLI\gh.exe",))
    except PublishError:
        raise PublishError("Нет токена GitHub: выполните gh auth login или задайте GH_TOKEN.") from None
    result = subprocess.run([gh, "auth", "token"], capture_output=True, text=True, encoding="utf-8", errors="replace")
    token = (result.stdout or "").strip()
    if result.returncode != 0 or not token:
        raise PublishError("Не удалось получить токен GitHub через gh auth token: " + (result.stderr or "").strip())
    return token


class GitHub:
    def __init__(self, token: str, repo: str, proxy: str | None = None):
        self.token = token
        self.repo = repo
        handler = urllib.request.ProxyHandler({"http": proxy, "https": proxy} if proxy else {})
        self.opener = urllib.request.build_opener(handler)

    def request(self, method: str, path: str, payload=None):
        url = path if path.startswith("http") else API_BASE + path
        data = None
        headers = {
            "Authorization": f"Bearer {self.token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "Kai-release-script",
        }
        if payload is not None:
            data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json; charset=utf-8"
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with self.opener.open(req, timeout=60) as resp:
                raw = resp.read()
                if not raw:
                    return None
                return json.loads(raw.decode("utf-8"))
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode("utf-8", "replace")
            message = raw
            try:
                message = json.loads(raw).get("message", raw)
            except (ValueError, AttributeError):
                pass
            raise ApiError(exc.code, str(message), raw) from None
        except urllib.error.URLError as exc:
            raise ApiError(0, f"сеть недоступна: {exc.reason}") from None


def curl_escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"')


def verify_git_state(tag: str) -> None:
    git = find_tool("GIT", ("git", "git.exe"), (r"%ProgramFiles%\Git\cmd\git.exe", r"%LocalAppData%\Programs\Git\cmd\git.exe"))

    def run(args: list[str]) -> tuple[int, str, str]:
        result = subprocess.run(
            [git, *args], cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8", errors="replace"
        )
        return result.returncode, (result.stdout or "").strip(), (result.stderr or "").strip()

    rc, status, err = run(["status", "--porcelain", "--untracked-files=no"])
    if rc != 0:
        raise PublishError("git status не выполнился: " + err)
    if status:
        raise PublishError(
            "Есть незакоммиченные изменения в отслеживаемых файлах — закоммитьте и отправьте их перед публикацией:\n" + status
        )
    rc, head, err = run(["rev-parse", "HEAD"])
    if rc != 0 or not head:
        raise PublishError("git rev-parse HEAD не выполнился: " + err)
    rc, out, err = run(["ls-remote", "--tags", "origin", f"refs/tags/{tag}", f"refs/tags/{tag}^{{}}"])
    if rc != 0:
        raise PublishError("git ls-remote не выполнился: " + err)
    tag_shas = set()
    for line in out.splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[1] in (f"refs/tags/{tag}", f"refs/tags/{tag}^{{}}"):
            tag_shas.add(parts[0])
    if not tag_shas:
        raise PublishError(f"На GitHub нет тега {tag}. Сначала выполните: git tag {tag} && git push origin main --tags")
    if tag_shas != {head}:
        raise PublishError(
            f"Тег {tag} на GitHub указывает на {', '.join(s[:8] for s in sorted(tag_shas))}, "
            f"а локальный HEAD — {head[:8]}. Отправьте тег заново или пересоберите релиз."
        )
    rc, out, err = run(["ls-remote", "origin", "refs/heads/main"])
    if rc != 0:
        raise PublishError("git ls-remote не выполнился: " + err)
    main_sha = out.split()[0] if out.split() else ""
    if main_sha and main_sha != head:
        raise PublishError(
            f"Ветка main на GitHub ({main_sha[:8]}) не совпадает с локальным HEAD ({head[:8]}). "
            "Сначала выполните: git push origin main --tags"
        )


def prepare_publish(ver: str, args) -> dict:
    notes_path = Path(args.notes).expanduser() if args.notes else (TMP / f"release-notes-{ver}.md")
    if not notes_path.is_absolute():
        notes_path = (Path.cwd() / notes_path).resolve()
    if not notes_path.is_file():
        raise PublishError(f"Не найден файл описания релиза: {notes_path} (создайте его или укажите --notes PATH)")
    body = notes_path.read_text(encoding="utf-8-sig").strip()
    if not body:
        raise PublishError(f"Файл описания релиза пуст: {notes_path}")
    curl_exe = find_tool("CURL", ("curl", "curl.exe"), (r"%SystemRoot%\System32\curl.exe",))
    tag = f"v{ver}"
    verify_git_state(tag)
    token = github_token()
    api = GitHub(token, args.repo, args.proxy)
    return {"notes_path": notes_path, "body": body, "curl_exe": curl_exe, "tag": tag, "api": api, "token": token}


def upload_asset(ctx: dict, release_id: int, path: Path, proxy: str | None) -> None:
    size = path.stat().st_size
    print(f"[publish] Загрузка {path.name} ({human_size(size)})…", flush=True)
    url = f"{UPLOAD_BASE}/repos/{ctx['api'].repo}/releases/{release_id}/assets?name={urllib.parse.quote(path.name)}"
    config = (
        f'header = "Authorization: Bearer {curl_escape(ctx["token"])}"\n'
        'header = "Accept: application/vnd.github+json"\n'
        'header = "X-GitHub-Api-Version: 2022-11-28"\n'
        'header = "Content-Type: application/octet-stream"\n'
    )
    cmd = [
        ctx["curl_exe"],
        "--silent", "--show-error", "--location", "--fail-with-body", "--progress-bar",
        "--request", "POST",
        "--config", "-",
        "--upload-file", str(path),
        "--write-out", "\n%{http_code} %{time_total} %{size_upload} %{speed_upload}",
        "--speed-limit", CURL_SPEED_LIMIT,
        "--speed-time", CURL_SPEED_TIME,
        "--max-time", CURL_MAX_TIME,
        "--retry", "3",
        "--retry-delay", "5",
    ]
    if proxy:
        cmd.extend(["--proxy", proxy])
    else:
        # Direct upload: make sure no proxy environment variable leaks into curl.
        cmd.extend(["--noproxy", "*"])
    cmd.append(url)
    upload_env = os.environ.copy()
    for key in PROXY_ENV_KEYS:
        upload_env.pop(key, None)
    t0 = time.time()
    try:
        result = subprocess.run(
            cmd, input=config, text=True, encoding="utf-8", errors="replace",
            capture_output=True, env=upload_env, cwd=str(ROOT),
        )
    except OSError as exc:
        raise PublishError(f"Не удалось запустить curl: {exc}") from None
    elapsed = time.time() - t0
    output = (result.stdout or "").rstrip()
    lines = output.splitlines()
    http_code = "0"
    body = output
    if lines:
        parts = lines[-1].split()
        if parts and parts[0].isdigit():
            http_code = parts[0]
            body = "\n".join(lines[:-1])
    if result.returncode != 0 or not http_code.startswith("2"):
        message = body.strip()[:1000]
        try:
            message = json.loads(body).get("message", message)
        except (ValueError, AttributeError):
            pass
        detail = (result.stderr or "").strip()
        raise PublishError(
            f"загрузка {path.name} не удалась (curl rc={result.returncode}, HTTP {http_code}, {elapsed:.0f} с): "
            f"{message or detail[:500] or 'нет ответа'}"
        )
    speed = size / max(elapsed, 0.001) / (1024 * 1024)
    print(f"[publish]   загружено за {elapsed:.1f} с (~{speed:.1f} МБ/с, HTTP {http_code})", flush=True)


def verify_asset(api: GitHub, release_id: int, name: str, size: int, sha_upper: str) -> None:
    want = "sha256:" + sha_upper.lower()
    for _ in range(10):
        assets = api.request("GET", f"/repos/{api.repo}/releases/{release_id}/assets?per_page=100") or []
        asset = next((a for a in assets if a.get("name") == name), None)
        if asset and asset.get("state") == "uploaded" and asset.get("size") == size:
            digest = (asset.get("digest") or "").lower()
            if digest:
                if digest != want:
                    raise ApiError(0, f"SHA-256 на GitHub не совпадает для {name}: {digest}, ожидалось {want}")
                print(f"[publish]   проверено: {name} — {size:,} байт, SHA-256 совпадает", flush=True)
            else:
                print(f"[publish]   проверено: {name} — {size:,} байт (digest GitHub не вернул)", flush=True)
            return
        time.sleep(2)
    raise ApiError(0, f"файл {name} не появился на GitHub в нужном размере ({size:,} байт)")


def publish_release(ctx: dict, ver: str, digests: dict[str, str], sizes: dict[str, int], args) -> int:
    api: GitHub = ctx["api"]
    repo = api.repo
    tag = ctx["tag"]
    paths = artifact_paths(ver)
    uploads = [
        (paths["zip"], digests.get(paths["zip"].name, ""), sizes.get(paths["zip"].name, 0)),
        (paths["apk"], digests.get(paths["apk"].name, ""), sizes.get(paths["apk"].name, 0)),
    ]
    if "patch" in paths:
        patch_path = paths["patch"]
        uploads.append((patch_path, digests.get(patch_path.name, ""), sizes.get(patch_path.name, 0)))
    uploads.append((paths["sums"], sha256_file(paths["sums"]), paths["sums"].stat().st_size))
    try:
        existing = None
        try:
            existing = api.request("GET", f"/repos/{repo}/releases/tags/{tag}")
        except ApiError as exc:
            if exc.status != 404:
                raise
        if existing is None:
            # GET /releases/tags/<tag> does not return draft releases; look for an
            # existing draft of this tag in the list so a retry reuses it.
            for candidate in api.request("GET", f"/repos/{repo}/releases?per_page=100") or []:
                if candidate.get("draft") and candidate.get("tag_name") == tag:
                    existing = candidate
                    break
        if existing and not existing.get("draft"):
            print(
                f"[publish] Релиз {tag} уже опубликован: {existing.get('html_url')}. "
                "Опубликованный релиз не перезаписывается; удалите его на GitHub, если нужен перевыпуск.",
                file=sys.stderr,
                flush=True,
            )
            return 1
        meta = {"name": f"Kai {ver}", "body": ctx["body"], "prerelease": False}
        if existing:
            release = api.request(
                "PATCH", f"/repos/{repo}/releases/{existing['id']}",
                {**meta, "draft": True, "target_commitish": "main"},
            )
            print(f"[publish] Обновлён черновик {tag} (id {release['id']})", flush=True)
        else:
            release = api.request(
                "POST", f"/repos/{repo}/releases",
                {**meta, "tag_name": tag, "target_commitish": "main", "draft": True},
            )
            print(f"[publish] Создан черновик {tag} (id {release['id']})", flush=True)
        release_id = int(release["id"])
        wanted_names = {path.name for path, _, _ in uploads}
        for asset in api.request("GET", f"/repos/{repo}/releases/{release_id}/assets?per_page=100") or []:
            if asset.get("name") in wanted_names:
                print(f"[publish] Удалён старый файл черновика {asset['name']} (id {asset['id']})", flush=True)
                api.request("DELETE", f"/repos/{repo}/releases/assets/{asset['id']}")
        for path, expected_sha, expected_size in uploads:
            if not expected_sha:
                raise PublishError(f"нет SHA-256 для {path.name} — сначала выполните check")
            upload_asset(ctx, release_id, path, args.proxy)
            verify_asset(api, release_id, path.name, expected_size, expected_sha)
        if args.draft:
            print(f"[publish] Черновик готов и не опубликован (--draft): https://github.com/{repo}/releases/tag/{tag}", flush=True)
            return 0
        patch = {"draft": False, "name": f"Kai {ver}", "body": ctx["body"], "make_latest": "false" if args.no_latest else "true"}
        final = api.request("PATCH", f"/repos/{repo}/releases/{release_id}", patch)
        url = final.get("html_url") or f"https://github.com/{repo}/releases/tag/{tag}"
        print(f"[publish] Релиз опубликован: {url}", flush=True)
        check = api.request("GET", f"/repos/{repo}/releases/tags/{tag}")
        if check.get("draft"):
            raise ApiError(0, f"релиз {tag} после публикации всё ещё отмечен как черновик")
        for asset in sorted(check.get("assets", []), key=lambda a: a.get("name", "")):
            print(
                f"[publish]   {asset.get('name')}: {int(asset.get('size') or 0):,} байт, "
                f"{asset.get('state')}, {asset.get('digest') or 'digest нет'}",
                flush=True,
            )
        if not args.no_latest:
            latest = api.request("GET", f"/repos/{repo}/releases/latest")
            if latest.get("tag_name") == tag:
                print(f"[publish] Метка Latest: {tag}", flush=True)
            else:
                print(
                    f"[publish] ВНИМАНИЕ: latest на GitHub сейчас {latest.get('tag_name')}, а не {tag}",
                    file=sys.stderr,
                    flush=True,
                )
        return 0
    except ApiError as exc:
        print(f"[publish] Ошибка GitHub API ({exc.status}): {exc}", file=sys.stderr, flush=True)
        if exc.body and exc.body.strip() and exc.body.strip() != str(exc):
            print(exc.body[:1500], file=sys.stderr, flush=True)
        return 1


def cmd_publish(ver: str, args, ctx: dict | None = None, checked: tuple | None = None) -> int:
    try:
        if ctx is None:
            ctx = prepare_publish(ver, args)
    except PublishError as exc:
        print(f"[publish] {exc}", file=sys.stderr, flush=True)
        return 1
    if checked is None:
        errors, digests, sizes = run_checks(ver)
        if errors:
            print("[publish] Проверка артефактов не пройдена — публикация отменена.", file=sys.stderr, flush=True)
            return 1
    else:
        errors, digests, sizes = checked
        if errors:
            print("[publish] Проверка артефактов не пройдена — публикация отменена.", file=sys.stderr, flush=True)
            return 1
    try:
        return publish_release(ctx, ver, digests, sizes, args)
    except PublishError as exc:
        print(f"[publish] {exc}", file=sys.stderr, flush=True)
        return 1


def cmd_all(ver: str, args) -> int:
    # Fail fast on missing notes, token, tag or dirty tree before a long build.
    try:
        ctx = prepare_publish(ver, args)
    except PublishError as exc:
        print(f"[publish] {exc}", file=sys.stderr, flush=True)
        return 1
    rc = cmd_build(ver, args)
    if rc != 0:
        return rc
    checked = run_checks(ver)
    return cmd_publish(ver, args, ctx=ctx, checked=checked)


# --------------------------------------------------------------------------- CLI


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="release_kai.py",
        description="Сборка, проверка и публикация релиза Kai на GitHub.",
        epilog=(
            "Примеры: release_kai.py build; release_kai.py check; "
            "release_kai.py publish --notes data\\tmp\\release-notes-1.3.1.md; release_kai.py all"
        ),
    )
    parser.add_argument("--repo", default=DEFAULT_REPO, help=f"репозиторий GitHub (по умолчанию {DEFAULT_REPO})")
    sub = parser.add_subparsers(dest="command", required=True, metavar="{build,check,publish,all}")
    sub.add_parser("build", help="собрать Kai.exe и APK параллельно, затем win64 zip и SHA256SUMS.txt")
    sub.add_parser("check", help="проверить файлы в dist/ по SHA256SUMS.txt и содержимому")
    for name, text in (
        ("publish", "создать/обновить черновик релиза, загрузить файлы и опубликовать"),
        ("all", "build + check + publish"),
    ):
        p = sub.add_parser(name, help=text)
        p.add_argument("--notes", default=None, help="файл описания релиза (по умолчанию data/tmp/release-notes-<версия>.md)")
        p.add_argument("--draft", action="store_true", help="оставить релиз черновиком и не публиковать")
        p.add_argument("--no-latest", action="store_true", help="не помечать релиз меткой Latest")
        p.add_argument("--proxy", default=None, help="прокси для загрузки на GitHub (по умолчанию напрямую, без прокси)")
    return parser


def main(argv: list[str] | None = None) -> int:
    configure_console()
    args = build_parser().parse_args(argv)
    ver = read_version()
    if args.command == "build":
        return cmd_build(ver, args)
    if args.command == "check":
        errors, _digests, _sizes = run_checks(ver)
        return 1 if errors else 0
    if args.command == "publish":
        return cmd_publish(ver, args)
    if args.command == "all":
        return cmd_all(ver, args)
    raise SystemExit(2)


if __name__ == "__main__":
    raise SystemExit(main())
