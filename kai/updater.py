"""In-app updates for Kai.

The update service is independent of Flask and the database: it reads a GitHub
Release JSON feed (or the ``KAI_UPDATE_FEED_URL`` override used by tests),
picks the asset for the current platform, downloads it with SHA-256
verification, prepares it for installation and exposes a JSON-serialisable
status snapshot.

Windows installs update the portable folder (``Kai.exe``, ``static/``,
``templates/``, ``docs/``, README/LICENSE/launch note) without touching
``data/``: the running process starts a detached PowerShell script that waits
for the current PID to exit, replaces the files, relaunches ``Kai.exe`` and
cleans up the staging directory.  Android downloads the APK into private app
storage; the WebView bridge in ``MainActivity`` hands it to the system package
installer.  When the release provides a delta patch
(``Kai-<new>-from-<old>-android.patch``), only the patch is downloaded and
applied to the installed APK; the result is verified against the full APK
SHA-256 and the full APK is downloaded as a fallback if the patch is missing,
fails to download or does not apply.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import shutil
import ssl
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path
from typing import Any, Callable

from . import apk_delta

DEFAULT_REPO = "kayamaraja/Kai"
API_BASE = "https://api.github.com"
CHECK_TIMEOUT = 10.0
DOWNLOAD_TIMEOUT = 60.0
DOWNLOAD_CHUNK = 256 * 1024
AUTO_RETRY_WINDOW = 3600.0
SHA256_RE = re.compile(r"^[0-9a-fA-F]{64}$")
VERSION_RE = re.compile(r"^v?(\d+(?:\.\d+){1,2})$")
SUMS_ASSET_NAME = "SHA256SUMS.txt"
WINDOWS_DIRS = ("static", "templates", "docs")
WINDOWS_FILES = ("Kai.exe", "README.md", "LICENSE", "ЗАПУСТИТЬ.txt")
ANDROID_APK_ENV = "KAI_ANDROID_APK_PATH"
LOG = logging.getLogger("kai.updater")


def normalize_version(value: str) -> str:
    parsed = parse_version(value)
    return ".".join(str(part) for part in parsed)


class UpdateError(RuntimeError):
    """User-facing update failure (network, missing asset, bad checksum...)."""


# --------------------------------------------------------------------------- versions


def parse_version(value: str) -> tuple[int, int, int]:
    """Parse ``1.3.0`` / ``v1.3`` into a comparable three-part tuple."""
    match = VERSION_RE.match(str(value or "").strip())
    if not match:
        raise UpdateError(f"Неожиданный формат версии: {value!r}")
    parts = [int(part) for part in match.group(1).split(".")]
    while len(parts) < 3:
        parts.append(0)
    return parts[0], parts[1], parts[2]


def is_newer_version(latest: str, current: str) -> bool:
    return parse_version(latest) > parse_version(current)


def detect_platform() -> str:
    """Return ``windows`` or ``android`` for release asset selection."""
    forced = (os.environ.get("KAI_PLATFORM") or "").strip().lower()
    if forced in ("windows", "android"):
        return forced
    if os.name == "nt":
        return "windows"
    if "ANDROID_ROOT" in os.environ or "ANDROID_DATA" in os.environ:
        return "android"
    return "windows"


def can_install_updates(platform: str | None = None) -> bool:
    """Whether this runtime can install an update by itself."""
    override = (os.environ.get("KAI_UPDATE_CAN_INSTALL") or "").strip().lower()
    if override in ("1", "true", "yes", "on"):
        return True
    if override in ("0", "false", "no", "off"):
        return False
    platform = platform or detect_platform()
    if platform == "android":
        return True
    if platform == "windows":
        return bool(getattr(sys, "frozen", False))
    return False


# --------------------------------------------------------------------------- feed


def _ssl_context() -> ssl.SSLContext | None:
    """HTTPS trust store for GitHub requests.

    Android (Chaquopy) has no system CA bundle for OpenSSL, so the APK bundles
    ``certifi`` and uses its CA file when available.  On Windows Python's
    default context works without certifi, so a missing package is fine.
    """
    try:
        import certifi  # type: ignore[import-not-found]
    except Exception:  # noqa: BLE001
        return None
    try:
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:  # noqa: BLE001
        return None


def _urlopen(request: urllib.request.Request, timeout: float):
    context = _ssl_context()
    if context is not None:
        return urllib.request.urlopen(request, timeout=timeout, context=context)
    return urllib.request.urlopen(request, timeout=timeout)


def _release_url(repo: str, feed_url: str | None) -> str:
    if feed_url:
        return feed_url
    return f"{API_BASE}/repos/{repo}/releases/latest"


def fetch_release_json(repo: str, feed_url: str | None = None, timeout: float = CHECK_TIMEOUT) -> dict[str, Any]:
    url = _release_url(repo, feed_url)
    req = urllib.request.Request(
        url,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": "Kai-Updater",
        },
    )
    try:
        with _urlopen(req, timeout) as response:
            raw = response.read(2 * 1024 * 1024 + 1)
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            raise UpdateError("Релиз не найден на GitHub.") from None
        raise UpdateError(f"GitHub ответил ошибкой HTTP {exc.code}.") from None
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        reason = getattr(exc, "reason", exc)
        if isinstance(reason, (FileNotFoundError, IsADirectoryError)):
            raise UpdateError("Релиз не найден на GitHub.") from None
        raise UpdateError(f"Не удалось связаться с GitHub: {reason}") from None
    if len(raw) > 2 * 1024 * 1024:
        raise UpdateError("Слишком большой ответ от GitHub.")
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise UpdateError("GitHub вернул некорректный ответ.") from None
    if not isinstance(data, dict):
        raise UpdateError("GitHub вернул некорректный ответ.")
    return data


def _asset_digest(asset: dict[str, Any], assets: list[dict[str, Any]]) -> str:
    raw = str(asset.get("digest") or "").strip()
    if raw.lower().startswith("sha256:"):
        digest = raw.split(":", 1)[1].strip()
        if SHA256_RE.match(digest):
            return digest.upper()
    sums_asset = next((item for item in assets if item.get("name") == SUMS_ASSET_NAME), None)
    if sums_asset and sums_asset.get("browser_download_url"):
        try:
            req = urllib.request.Request(str(sums_asset["browser_download_url"]), headers={"User-Agent": "Kai-Updater"})
            with _urlopen(req, CHECK_TIMEOUT) as response:
                text = response.read(256 * 1024).decode("utf-8", "replace")
        except (urllib.error.URLError, TimeoutError, OSError):
            text = ""
        for line in text.splitlines():
            match = re.match(r"^([0-9A-Fa-f]{64})\s+\*?(.+)$", line.strip())
            if match and match.group(2).strip() == str(asset.get("name") or ""):
                return match.group(1).upper()
    raise UpdateError("В релизе нет контрольной суммы SHA-256 для файла обновления.")


def check_for_update(
    current_version: str,
    platform: str,
    repo: str = DEFAULT_REPO,
    feed_url: str | None = None,
    timeout: float = CHECK_TIMEOUT,
    source_apk: str | Path | None = None,
) -> dict[str, Any]:
    """Fetch the latest release and choose the asset for ``platform``.

    For Android, when the release contains a delta patch built from
    ``current_version`` and ``source_apk`` exists, the patch is described by
    ``patch_name``/``patch_url``/``patch_size``/``patch_sha256`` while
    ``sha256``/``asset_size`` always describe the full target APK (used to
    verify the patched result and as the fallback download).
    """
    data = fetch_release_json(repo, feed_url, timeout)
    tag = str(data.get("tag_name") or "").strip()
    raw_latest = tag[1:] if tag[:1].lower() == "v" else tag
    latest = raw_latest or str(data.get("name") or "").strip()
    parsed = parse_version(latest)
    canonical = ".".join(str(part) for part in parsed)
    release_url = str(data.get("html_url") or f"https://github.com/{repo}/releases/tag/{tag or ('v' + canonical)}")
    info: dict[str, Any] = {
        "latest_version": canonical,
        "update_available": is_newer_version(canonical, current_version),
        "release_name": str(data.get("name") or f"Kai {canonical}"),
        "release_url": release_url,
        "published_at": str(data.get("published_at") or ""),
        "asset_name": "",
        "asset_url": "",
        "asset_size": 0,
        "sha256": "",
        "patch_available": False,
        "patch_name": "",
        "patch_url": "",
        "patch_size": 0,
        "patch_sha256": "",
    }
    if not info["update_available"]:
        return info
    assets = data.get("assets") if isinstance(data.get("assets"), list) else []
    assets = [item for item in assets if isinstance(item, dict)]
    suffix = "-win64.zip" if platform == "windows" else "-android.apk"
    expected = f"Kai-{canonical}{suffix}"
    asset = next((item for item in assets if item.get("name") == expected), None)
    if asset is None:
        raw_expected = f"Kai-{raw_latest}{suffix}"
        asset = next((item for item in assets if item.get("name") == raw_expected), None)
    if asset is None:
        asset = next(
            (item for item in assets if str(item.get("name") or "").endswith(suffix)),
            None,
        )
    if asset is None:
        kind = "Windows" if platform == "windows" else "Android"
        raise UpdateError(f"В релизе {canonical} нет файла обновления для {kind}.")
    url = str(asset.get("browser_download_url") or "").strip()
    if not url:
        raise UpdateError("В релизе нет ссылки на файл обновления.")
    digest = _asset_digest(asset, assets)
    info.update({
        "asset_name": str(asset.get("name") or expected),
        "asset_url": url,
        "asset_size": int(asset.get("size") or 0),
        "sha256": digest,
    })
    if platform == "android" and source_apk:
        try:
            if Path(source_apk).is_file():
                current_canonical = normalize_version(current_version)
                wanted_patch = apk_delta.patch_name(canonical, current_canonical)
                patch_asset = next((item for item in assets if item.get("name") == wanted_patch), None)
                if patch_asset is not None:
                    patch_url = str(patch_asset.get("browser_download_url") or "").strip()
                    if patch_url:
                        patch_digest = _asset_digest(patch_asset, assets)
                        info.update({
                            "patch_available": True,
                            "patch_name": wanted_patch,
                            "patch_url": patch_url,
                            "patch_size": int(patch_asset.get("size") or 0),
                            "patch_sha256": patch_digest,
                        })
        except UpdateError:
            info.update({"patch_available": False, "patch_name": "", "patch_url": "", "patch_size": 0, "patch_sha256": ""})
    return info


# --------------------------------------------------------------------------- download / extract


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest().upper()


def download_asset(
    url: str,
    dest: Path,
    expected_sha256: str,
    expected_size: int = 0,
    progress: Callable[[int, int], None] | None = None,
    timeout: float = DOWNLOAD_TIMEOUT,
) -> Path:
    """Stream ``url`` into ``dest`` and verify its size and SHA-256."""
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    try:
        part.unlink()
    except OSError:
        pass
    hasher = hashlib.sha256()
    downloaded = 0
    total = int(expected_size or 0)
    req = urllib.request.Request(str(url), headers={"User-Agent": "Kai-Updater"})
    try:
        with _urlopen(req, timeout) as response:
            header_size = response.headers.get("Content-Length") if response.headers else None
            if not total and header_size and str(header_size).isdigit():
                total = int(header_size)
            with part.open("wb") as handle:
                while True:
                    chunk = response.read(DOWNLOAD_CHUNK)
                    if not chunk:
                        break
                    handle.write(chunk)
                    hasher.update(chunk)
                    downloaded += len(chunk)
                    if progress is not None:
                        progress(downloaded, total)
    except urllib.error.HTTPError as exc:
        _unlink_quiet(part)
        raise UpdateError(f"Сервер обновлений ответил ошибкой HTTP {exc.code}.") from None
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        _unlink_quiet(part)
        reason = getattr(exc, "reason", exc)
        raise UpdateError(f"Не удалось скачать обновление: {reason}") from None
    if expected_size and downloaded != int(expected_size):
        _unlink_quiet(part)
        raise UpdateError("Размер скачанного обновления не совпадает с ожидаемым.")
    actual = hasher.hexdigest().upper()
    if actual != str(expected_sha256 or "").upper():
        _unlink_quiet(part)
        raise UpdateError("Контрольная сумма SHA-256 скачанного обновления не совпадает.")
    os.replace(part, dest)
    if progress is not None:
        progress(downloaded, total or downloaded)
    return dest


def _unlink_quiet(path: Path) -> None:
    try:
        path.unlink()
    except OSError:
        pass


def extract_release_archive(zip_path: Path, staging_dir: Path, version: str) -> Path:
    """Safely extract ``Kai-<version>-win64.zip`` into ``staging_dir``.

    Returns the directory that contains ``Kai.exe`` and ``static/``.  Any
    member outside the release folder or with traversal components aborts the
    extraction, so a corrupted/malicious archive cannot write outside staging.
    """
    prefix = f"Kai-{version}-win64/"
    staging_dir = Path(staging_dir)
    if staging_dir.exists():
        shutil.rmtree(staging_dir, ignore_errors=True)
    root = staging_dir / f"Kai-{version}-win64"
    root.mkdir(parents=True, exist_ok=True)
    root_resolved = root.resolve()
    try:
        with zipfile.ZipFile(zip_path) as archive:
            extracted = 0
            for info in archive.infolist():
                raw_name = info.filename.replace("\\", "/")
                if raw_name.startswith("/") or raw_name.startswith("../") or "/../" in raw_name:
                    raise UpdateError("Архив обновления содержит недопустимые пути.")
                if not raw_name.startswith(prefix):
                    raise UpdateError("Архив обновления имеет неожиданную структуру.")
                rel = raw_name[len(prefix):]
                if not rel:
                    continue
                if info.is_dir():
                    (root / rel).mkdir(parents=True, exist_ok=True)
                    continue
                target = (root / rel).resolve()
                if root_resolved not in target.parents:
                    raise UpdateError("Архив обновления содержит недопустимые пути.")
                target.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(info) as src, target.open("wb") as dst:
                    shutil.copyfileobj(src, dst, 1024 * 1024)
                extracted += 1
            if extracted == 0:
                raise UpdateError("Архив обновления пуст.")
        if (
            not (root / "Kai.exe").is_file()
            or not (root / "static").is_dir()
            or not (root / "templates" / "index.html").is_file()
        ):
            raise UpdateError("В архиве обновления нет обязательных файлов Kai.")
        return root
    except UpdateError:
        shutil.rmtree(staging_dir, ignore_errors=True)
        raise
    except (zipfile.BadZipFile, OSError) as exc:
        shutil.rmtree(staging_dir, ignore_errors=True)
        raise UpdateError(f"Не удалось распаковать архив обновления: {exc}") from None


# --------------------------------------------------------------------------- windows installer


def _ps_quote(value: Any) -> str:
    return "'" + str(value).replace("'", "''") + "'"


def build_windows_update_script(
    source_dir: Path,
    app_dir: Path,
    updates_dir: Path,
    pid: int,
    from_version: str,
    to_version: str,
    *,
    relaunch: bool = True,
) -> str:
    """PowerShell script that replaces the app files after Kai exits.

    ``source_dir`` is the extracted ``Kai-<version>-win64`` folder.  User data
    (``data/``) is never touched; ``robocopy /E`` keeps imported deck audio
    and other extra files inside ``static/``.  Replaced files and folders are
    copied to a ``rollback-*`` folder inside ``updates_dir`` first; if any
    replacement fails, the previous state is restored from that copy and the
    failure is written to ``update.log``.

    After a successful copy the script prunes files that were listed in the
    previous release manifest (``installed-manifest.txt`` in ``updates_dir``)
    but are gone from the new release, so old versions do not pile up in
    ``static/``/``templates/``/``docs/``.  Files that were never part of a
    release (user files) and runtime data (``static/audio/decks/``,
    ``static/audio/tmp/``, ``static/vendor/hanzi-writer-data/``) are kept.
    The manifest of the new release is saved at the very end.
    """
    dirs_ps = ", ".join(_ps_quote(name) for name in WINDOWS_DIRS)
    files_ps = ", ".join(_ps_quote(name) for name in WINDOWS_FILES)
    relaunch_ps = "$true" if relaunch else "$false"
    log_file = Path(updates_dir) / "update.log"
    last_update = Path(updates_dir) / "last_update.txt"
    installed_manifest = Path(updates_dir) / "installed-manifest.txt"
    return f"""# Kai updater — generated automatically. Do not edit.
$ErrorActionPreference = 'Stop'
$Source = {_ps_quote(source_dir)}
$AppDirPrefix = ({_ps_quote(app_dir)}).TrimEnd('\\', '/')
$AppDir = $AppDirPrefix
$UpdatesDir = {_ps_quote(updates_dir)}
$LogFile = {_ps_quote(log_file)}
$LastUpdateFile = {_ps_quote(last_update)}
$InstalledManifest = {_ps_quote(installed_manifest)}
$PidToWait = {int(pid)}
$FromVersion = {_ps_quote(from_version)}
$ToVersion = {_ps_quote(to_version)}
$Relaunch = {relaunch_ps}
$BackupDir = Join-Path $UpdatesDir ('rollback-' + (Get-Date -Format 'yyyyMMdd-HHmmss') + '-' + $PidToWait)

function Write-UpdateLog([string]$Message) {{
    try {{
        $line = '[{{0}}] {{1}}' -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'), $Message
        Add-Content -LiteralPath $LogFile -Value $line -Encoding UTF8
    }} catch {{ }}
}}

function Get-ReleaseManifest([string]$Root) {{
    $items = New-Object System.Collections.Generic.List[string]
    foreach ($dir in @({dirs_ps})) {{
        $base = Join-Path $Root $dir
        if (-not (Test-Path -LiteralPath $base -PathType Container)) {{ continue }}
        $baseLen = $base.TrimEnd('\\', '/').Length
        $files = @(Get-ChildItem -LiteralPath $base -Recurse -File -Force -ErrorAction SilentlyContinue)
        foreach ($entry in $files) {{
            $items.Add($dir + '/' + $entry.FullName.Substring($baseLen + 1).Replace('\\', '/'))
        }}
    }}
    return $items
}}

function Test-PreservedRelPath([string]$Rel) {{
    return ($Rel -match '^static/(audio/(decks|tmp)|vendor/hanzi-writer-data)(/|$)')
}}

function Remove-EmptyParentDirs([string]$Path) {{
    $parent = Split-Path -Parent $Path
    while ($parent) {{
        $full = $parent.TrimEnd('\\', '/')
        $prefix = $AppDirPrefix + '\\'
        if (-not $full.StartsWith($prefix, [System.StringComparison]::OrdinalIgnoreCase)) {{ break }}
        $rel = $full.Substring($prefix.Length).Replace('\\', '/')
        if (-not ($rel -match '^(static|templates|docs)(/|$)')) {{ break }}
        if (Test-PreservedRelPath $rel) {{ break }}
        try {{
            $children = @(Get-ChildItem -LiteralPath $full -Force -ErrorAction Stop)
        }} catch {{ break }}
        if ($children.Count -gt 0) {{ break }}
        try {{ Remove-Item -LiteralPath $full -Force -ErrorAction Stop }} catch {{ break }}
        $parent = Split-Path -Parent $full
    }}
}}

Write-UpdateLog "Start update $FromVersion -> $ToVersion (pid $PidToWait)"
$old = Get-Process -Id $PidToWait -ErrorAction SilentlyContinue
if ($old) {{
    try {{ $old.WaitForExit(45000) | Out-Null }} catch {{ }}
}}
Start-Sleep -Milliseconds 600

$failed = $false
$backedUp = $false
$keepBackup = $false
try {{
    New-Item -ItemType Directory -Force -Path $BackupDir | Out-Null
    foreach ($name in @({dirs_ps})) {{
        $src = Join-Path $Source $name
        $dst = Join-Path $AppDir $name
        if ((Test-Path -LiteralPath $src) -and (Test-Path -LiteralPath $dst)) {{
            Copy-Item -LiteralPath $dst -Destination (Join-Path $BackupDir $name) -Recurse -Force
        }}
    }}
    foreach ($name in @({files_ps})) {{
        $src = Join-Path $Source $name
        $dst = Join-Path $AppDir $name
        if ((Test-Path -LiteralPath $src) -and (Test-Path -LiteralPath $dst)) {{
            Copy-Item -LiteralPath $dst -Destination (Join-Path $BackupDir $name) -Force
        }}
    }}
    $backedUp = $true
    Write-UpdateLog "Backup saved to $BackupDir"

    foreach ($name in @({dirs_ps})) {{
        $src = Join-Path $Source $name
        if (Test-Path -LiteralPath $src) {{
            $dst = Join-Path $AppDir $name
            New-Item -ItemType Directory -Force -Path $dst | Out-Null
            & "$env:SystemRoot\\System32\\robocopy.exe" $src $dst /E /NFL /NDL /NJH /NJS /NP /R:5 /W:1 | Out-Null
            $code = $LASTEXITCODE
            if ($code -ge 8) {{ throw "robocopy $name failed with code $code" }}
        }}
    }}
    foreach ($name in @({files_ps})) {{
        $src = Join-Path $Source $name
        if (Test-Path -LiteralPath $src) {{
            $dst = Join-Path $AppDir $name
            $copied = $false
            for ($i = 0; $i -lt 12 -and -not $copied; $i++) {{
                try {{
                    Copy-Item -LiteralPath $src -Destination $dst -Force
                    $copied = $true
                }} catch {{
                    Start-Sleep -Milliseconds 500
                }}
            }}
            if (-not $copied) {{ throw "cannot replace $name" }}
        }}
    }}

    # Prune files that belonged to the previous release but were removed from
    # the new one.  The comparison is manifest-based: user files that were
    # never shipped by Kai are not in the old manifest and stay untouched.
    $newManifest = @(Get-ReleaseManifest $Source)
    $newSet = New-Object 'System.Collections.Generic.HashSet[string]' ([System.StringComparer]::OrdinalIgnoreCase)
    foreach ($rel in $newManifest) {{ [void]$newSet.Add([string]$rel) }}
    $oldManifest = New-Object System.Collections.Generic.List[string]
    if (Test-Path -LiteralPath $InstalledManifest -PathType Leaf) {{
        foreach ($line in @(Get-Content -LiteralPath $InstalledManifest -ErrorAction SilentlyContinue)) {{
            $rel = ([string]$line).Trim().Replace('\\', '/')
            if ($rel) {{ $oldManifest.Add($rel) }}
        }}
    }}
    $removed = 0
    foreach ($rel in $oldManifest) {{
        if ($newSet.Contains($rel)) {{ continue }}
        if ($rel.Contains(':') -or $rel -match '(^|/)\\.\\.(/|$)' -or $rel -notmatch '^(static|templates|docs)/') {{ continue }}
        if (Test-PreservedRelPath $rel) {{ continue }}
        $candidate = Join-Path $AppDirPrefix ($rel -replace '/', '\\')
        if (Test-Path -LiteralPath $candidate -PathType Leaf) {{
            Remove-Item -LiteralPath $candidate -Force -ErrorAction SilentlyContinue
            if (-not (Test-Path -LiteralPath $candidate)) {{
                $removed += 1
                Remove-EmptyParentDirs $candidate
            }}
        }}
    }}
    if ($removed -gt 0) {{ Write-UpdateLog "Removed $removed stale file(s) from previous versions." }}
    $manifestTmp = $InstalledManifest + '.tmp'
    $manifestText = (@($newManifest | Sort-Object) -join "`r`n")
    Set-Content -LiteralPath $manifestTmp -Value $manifestText -Encoding UTF8
    Move-Item -LiteralPath $manifestTmp -Destination $InstalledManifest -Force
    Write-UpdateLog "Release manifest saved ($($newManifest.Count) files)."
    Write-UpdateLog 'Files replaced successfully.'
}} catch {{
    $failed = $true
    Write-UpdateLog ("Update failed: " + $_.Exception.Message)
    if ($backedUp) {{
        Write-UpdateLog ("Restoring previous files from " + $BackupDir)
        try {{
            foreach ($name in @({dirs_ps})) {{
                $src = Join-Path $Source $name
                if (Test-Path -LiteralPath $src) {{
                    $dst = Join-Path $AppDir $name
                    $saved = Join-Path $BackupDir $name
                    if (Test-Path -LiteralPath $saved) {{
                        if (Test-Path -LiteralPath $dst) {{ Remove-Item -LiteralPath $dst -Recurse -Force }}
                        Copy-Item -LiteralPath $saved -Destination $dst -Recurse -Force
                    }} elseif (Test-Path -LiteralPath $dst) {{
                        Remove-Item -LiteralPath $dst -Recurse -Force
                    }}
                }}
            }}
            foreach ($name in @({files_ps})) {{
                $src = Join-Path $Source $name
                if (Test-Path -LiteralPath $src) {{
                    $dst = Join-Path $AppDir $name
                    $saved = Join-Path $BackupDir $name
                    if (Test-Path -LiteralPath $saved) {{
                        Copy-Item -LiteralPath $saved -Destination $dst -Force
                    }} elseif (Test-Path -LiteralPath $dst) {{
                        Remove-Item -LiteralPath $dst -Force
                    }}
                }}
            }}
            Write-UpdateLog 'Rollback completed.'
        }} catch {{
            $keepBackup = $true
            try {{
                Set-Content -LiteralPath (Join-Path $BackupDir 'keep-backup.txt') -Value 'Rollback failed; previous files are kept here.' -Encoding UTF8
            }} catch {{ }}
            Write-UpdateLog ("Rollback failed: " + $_.Exception.Message + " (backup kept at " + $BackupDir + ")")
        }}
    }}
}}

try {{
    $staging = Split-Path -Parent $Source
    if ($staging -and (Test-Path -LiteralPath $staging)) {{
        Remove-Item -LiteralPath $staging -Recurse -Force -ErrorAction SilentlyContinue
    }}
}} catch {{ }}

if (-not $keepBackup) {{
    try {{
        if ($BackupDir -and (Test-Path -LiteralPath $BackupDir)) {{
            Remove-Item -LiteralPath $BackupDir -Recurse -Force -ErrorAction SilentlyContinue
        }}
    }} catch {{ }}
}}

if (-not $failed) {{
    try {{
        $stamp = '{{0}}|{{1}}|{{2}}' -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'), $FromVersion, $ToVersion
        Set-Content -LiteralPath $LastUpdateFile -Value $stamp -Encoding UTF8
    }} catch {{ }}
}}

if ($Relaunch -and -not $keepBackup) {{
    $exe = Join-Path $AppDir 'Kai.exe'
    if (Test-Path -LiteralPath $exe) {{
        try {{
            Start-Process -FilePath $exe -WorkingDirectory $AppDir
        }} catch {{
            Write-UpdateLog ("Cannot relaunch Kai: " + $_.Exception.Message)
        }}
    }}
}}
if ($failed) {{ exit 1 }}
exit 0
"""


def write_windows_update_script(script_path: Path, script: str) -> Path:
    script_path = Path(script_path)
    script_path.parent.mkdir(parents=True, exist_ok=True)
    script_path.write_text(script, encoding="utf-8-sig", newline="\r\n")
    return script_path


def powershell_executable() -> str:
    explicit = (os.environ.get("KAI_POWERSHELL") or "").strip()
    if explicit:
        return explicit
    system_root = os.environ.get("SystemRoot") or os.environ.get("WINDIR") or r"C:\Windows"
    candidate = Path(system_root) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    if candidate.is_file():
        return str(candidate)
    found = shutil.which("powershell.exe") or shutil.which("pwsh.exe")
    return found or "powershell.exe"


def start_windows_update_script(script_path: Path, updates_dir: Path) -> None:
    creationflags = 0
    for flag_name in ("DETACHED_PROCESS", "CREATE_NEW_PROCESS_GROUP"):
        creationflags |= int(getattr(subprocess, flag_name, 0) or 0)
    subprocess.Popen(
        [
            powershell_executable(),
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-WindowStyle",
            "Hidden",
            "-File",
            str(script_path),
        ],
        cwd=str(updates_dir),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        close_fds=True,
        creationflags=creationflags,
    )


# --------------------------------------------------------------------------- auto-update guard


def attempt_path(updates_dir: Path) -> Path:
    return Path(updates_dir) / "attempt.json"


def record_attempt(updates_dir: Path, from_version: str, to_version: str, now: float | None = None) -> None:
    updates_dir = Path(updates_dir)
    try:
        updates_dir.mkdir(parents=True, exist_ok=True)
        payload = {
            "from_version": from_version,
            "to_version": to_version,
            "attempted_at": float(time.time() if now is None else now),
        }
        tmp = attempt_path(updates_dir).with_suffix(".tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, attempt_path(updates_dir))
    except OSError:
        pass


def clear_attempt(updates_dir: Path) -> None:
    _unlink_quiet(attempt_path(updates_dir))


def recent_attempt(updates_dir: Path, to_version: str, now: float | None = None, window: float = AUTO_RETRY_WINDOW) -> bool:
    try:
        payload = json.loads(attempt_path(updates_dir).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    if not isinstance(payload, dict) or payload.get("to_version") != to_version:
        return False
    try:
        attempted_at = float(payload.get("attempted_at"))
    except (TypeError, ValueError):
        return False
    current = float(time.time() if now is None else now)
    elapsed = current - attempted_at
    return -300.0 <= elapsed < window


# --------------------------------------------------------------------------- service


def cleanup_stale_update_files(updates_dir: Path, *, keep: str | None = None) -> None:
    """Remove leftovers of earlier/interrupted Windows updates.

    A fresh Kai process always starts with no update in progress, so anything
    from a previous download/install is orphaned: extracted ``staging-*``
    folders (full copies of the release), ``rollback-*`` snapshots without
    ``keep-backup.txt`` (those are kept when the automatic rollback failed),
    the applied ``apply_update.ps1`` script and leftover archives/patches
    (``.zip``, ``.apk``, ``.patch``, ``.part``, ``.tmp``).  The update log,
    ``last_update.txt``, ``attempt.json``, the installed release manifest and
    optionally the download currently being started (``keep``) survive.
    """
    updates_dir = Path(updates_dir)
    try:
        entries = list(updates_dir.iterdir())
    except OSError:
        return
    keep_names = {"update.log", "last_update.txt", "attempt.json", "installed-manifest.txt"}
    if keep:
        keep_names.update({keep, keep + ".part"})
    for entry in entries:
        name = entry.name
        if name in keep_names:
            continue
        try:
            is_dir = entry.is_dir()
        except OSError:
            continue
        if name.startswith("rollback-") and is_dir:
            # The updater keeps the snapshot when its automatic rollback
            # failed, so the user can restore files manually.
            if (entry / "keep-backup.txt").is_file():
                continue
            shutil.rmtree(entry, ignore_errors=True)
            continue
        if name.startswith(("staging-", "rollback-")) or name == "apply_update.ps1":
            if is_dir:
                shutil.rmtree(entry, ignore_errors=True)
            else:
                _unlink_quiet(entry)
            continue
        if entry.suffix.lower() in (".zip", ".apk", ".patch", ".part", ".tmp"):
            _unlink_quiet(entry)


class UpdateService:
    """Thread-safe update state machine used by the Flask routes."""

    def __init__(
        self,
        current_version: str,
        *,
        platform: str | None = None,
        can_install: bool | None = None,
        updates_dir: str | Path,
        app_dir: str | Path | None = None,
        repo: str = DEFAULT_REPO,
        feed_url: str | None = None,
        pid: int | None = None,
        clock: Callable[[], float] | None = None,
        script_launcher: Callable[[Path, Path], None] | None = None,
        download_func: Callable[..., Path] | None = None,
        source_apk: str | Path | None = None,
    ) -> None:
        self.current_version = str(current_version)
        self.platform = platform or detect_platform()
        self.can_install = can_install_updates(self.platform) if can_install is None else bool(can_install)
        self.updates_dir = Path(updates_dir)
        self.app_dir = Path(app_dir) if app_dir is not None else self.updates_dir.parent
        raw_apk = source_apk if source_apk is not None else os.environ.get(ANDROID_APK_ENV)
        self.source_apk = Path(raw_apk) if raw_apk else None
        self.repo = repo
        self.feed_url = feed_url or None
        self.pid = int(pid if pid is not None else os.getpid())
        self._clock = clock or time.time
        self._script_launcher = script_launcher or start_windows_update_script
        self._download_func = download_func or download_asset
        self._lock = threading.RLock()
        self._state = self._blank_state()
        self._staging_root: Path | None = None
        self._apk_path: Path | None = None
        self._thread: threading.Thread | None = None
        # Patch URL/digest from the last check; kept off the public state.
        self._patch_url = ""
        self._patch_sha256 = ""
        if self.platform == "windows":
            # A new process means no update is being downloaded or applied:
            # clean up stale staging/rollback copies and old update archives
            # left behind by an interrupted or failed update.
            cleanup_stale_update_files(self.updates_dir)

    def _blank_state(self) -> dict[str, Any]:
        return {
            "platform": self.platform,
            "current_version": self.current_version,
            "can_install": self.can_install,
            "state": "idle",
            "latest_version": "",
            "update_available": False,
            "release_name": "",
            "release_url": "",
            "published_at": "",
            "asset_name": "",
            "asset_url": "",
            "asset_size": 0,
            "sha256": "",
            "patch_available": False,
            "patch_name": "",
            "patch_size": 0,
            "download_size": 0,
            "progress": 0.0,
            "downloaded_bytes": 0,
            "total_bytes": 0,
            "downloaded": False,
            "ready": False,
            "installing": False,
            "restart_required": False,
            "android_install": False,
            "apk_name": "",
            "error": "",
            "checked_at": 0,
            "updates_dir": str(self.updates_dir),
        }

    def _auto_blocked_locked(self) -> bool:
        if not self._state["update_available"] or not self._state["latest_version"]:
            return False
        return recent_attempt(self.updates_dir, self._state["latest_version"], now=self._clock())

    def _snapshot_locked(self) -> dict[str, Any]:
        payload = dict(self._state)
        payload["auto_blocked"] = self._auto_blocked_locked()
        return payload

    def status(self) -> dict[str, Any]:
        with self._lock:
            return self._snapshot_locked()

    def check(self) -> dict[str, Any]:
        with self._lock:
            if self._state["state"] in ("checking", "downloading", "ready", "installing"):
                return self._snapshot_locked()
            self._state["state"] = "checking"
            self._state["error"] = ""
        try:
            info = check_for_update(
                self.current_version,
                self.platform,
                repo=self.repo,
                feed_url=self.feed_url,
                source_apk=self.source_apk if self.platform == "android" else None,
            )
        except Exception as exc:  # noqa: BLE001 - every failure becomes UI state
            message = str(exc) if isinstance(exc, UpdateError) else f"Не удалось проверить обновления: {exc}"
            with self._lock:
                self._state.update({
                    "state": "error",
                    "error": message,
                    "checked_at": self._clock(),
                    "update_available": False,
                    "latest_version": "",
                    "release_name": "",
                    "release_url": "",
                    "published_at": "",
                    "asset_name": "",
                    "asset_url": "",
                    "asset_size": 0,
                    "sha256": "",
                    "patch_available": False,
                    "patch_name": "",
                    "patch_size": 0,
                    "download_size": 0,
                    "progress": 0.0,
                    "downloaded_bytes": 0,
                    "total_bytes": 0,
                    "downloaded": False,
                    "ready": False,
                })
                self._patch_url = ""
                self._patch_sha256 = ""
                return self._snapshot_locked()
        with self._lock:
            patch_available = bool(info.get("patch_available"))
            patch_size = int(info.get("patch_size") or 0)
            asset_size = int(info["asset_size"])
            download_size = patch_size if patch_available and patch_size else asset_size
            self._patch_url = str(info.get("patch_url") or "") if patch_available else ""
            self._patch_sha256 = str(info.get("patch_sha256") or "") if patch_available else ""
            self._state.update({
                "latest_version": info["latest_version"],
                "update_available": bool(info["update_available"]),
                "release_name": info["release_name"],
                "release_url": info["release_url"],
                "published_at": info["published_at"],
                "asset_name": info["asset_name"],
                "asset_url": info["asset_url"],
                "asset_size": asset_size,
                "sha256": info["sha256"],
                "patch_available": patch_available,
                "patch_name": str(info.get("patch_name") or ""),
                "patch_size": patch_size,
                "download_size": download_size,
                "progress": 0.0,
                "downloaded_bytes": 0,
                "total_bytes": download_size,
                "downloaded": False,
                "ready": False,
                "installing": False,
                "restart_required": False,
                "android_install": False,
                "apk_name": "",
                "error": "",
                "checked_at": self._clock(),
                "state": "available" if info["update_available"] else "up_to_date",
            })
            return self._snapshot_locked()

    def _cleanup_old_files(self, keep_name: str) -> None:
        cleanup_stale_update_files(self.updates_dir, keep=keep_name)

    def start_download(self) -> dict[str, Any]:
        with self._lock:
            if self._state["state"] in ("downloading", "ready", "installing"):
                return self._snapshot_locked()
            if not self._state["update_available"] or not self._state["asset_url"]:
                raise UpdateError("Сначала проверьте обновления.")
            if self._state["state"] == "checking":
                raise UpdateError("Идёт проверка обновлений, подождите.")
            self._state["state"] = "downloading"
            self._state["error"] = ""
            self._state["progress"] = 0.0
            self._state["downloaded_bytes"] = 0
            patch_usable = bool(
                self.platform == "android"
                and self._state.get("patch_available")
                and self._patch_url
                and self.source_apk is not None
                and self.source_apk.is_file()
            )
            self._state["total_bytes"] = (
                int(self._state["patch_size"]) if patch_usable else int(self._state["asset_size"])
            )
            snapshot = {
                "asset_name": Path(self._state["asset_name"]).name,
                "asset_url": self._state["asset_url"],
                "asset_size": int(self._state["asset_size"]),
                "sha256": self._state["sha256"],
                "latest_version": self._state["latest_version"],
                "platform": self.platform,
                "patch": {
                    "name": Path(self._state.get("patch_name") or "").name,
                    "url": self._patch_url,
                    "size": int(self._state.get("patch_size") or 0),
                    "sha256": self._patch_sha256,
                } if patch_usable else None,
                "source_apk": str(self.source_apk) if self.source_apk is not None else "",
            }
            thread = threading.Thread(
                target=self._download_worker,
                args=(snapshot,),
                name="kai-update-download",
                daemon=True,
            )
            self._thread = thread
            thread.start()
            return self._snapshot_locked()

    def _download_worker(self, snapshot: dict[str, Any]) -> None:
        asset_name = snapshot["asset_name"]
        dest = self.updates_dir / asset_name
        staging_dir: Path | None = None
        try:
            self.updates_dir.mkdir(parents=True, exist_ok=True)
            self._cleanup_old_files(asset_name)

            def on_progress(done: int, total: int) -> None:
                with self._lock:
                    if self._state["state"] != "downloading":
                        return
                    self._state["downloaded_bytes"] = int(done)
                    if total:
                        self._state["total_bytes"] = int(total)
                    total_for_percent = total or self._state["total_bytes"]
                    if total_for_percent:
                        self._state["progress"] = round(min(99.0, done * 100.0 / total_for_percent), 1)

            patch = snapshot.get("patch") if self.platform == "android" else None
            patch_applied = False
            if patch and snapshot.get("source_apk"):
                try:
                    self._download_and_apply_patch(snapshot, patch, dest)
                    patch_applied = True
                except Exception as exc:  # noqa: BLE001 - fall back to the full APK
                    LOG.warning("Android delta patch failed, downloading full APK: %s", exc)
                    patch_file = self.updates_dir / str(patch.get("name") or "")
                    if patch.get("name"):
                        _unlink_quiet(patch_file)
                        _unlink_quiet(patch_file.with_name(patch_file.name + ".part"))
                    _unlink_quiet(dest)
                    _unlink_quiet(dest.with_name(dest.name + ".part"))
                    with self._lock:
                        self._state.update({
                            "downloaded_bytes": 0,
                            "total_bytes": int(snapshot.get("asset_size") or 0),
                            "progress": 0.0,
                        })
            if not patch_applied:
                self._download_func(
                    snapshot["asset_url"],
                    dest,
                    snapshot["sha256"],
                    snapshot["asset_size"],
                    on_progress,
                )
            if self.platform == "windows":
                staging_dir = self.updates_dir / f"staging-{snapshot['latest_version']}"
                root = extract_release_archive(dest, staging_dir, snapshot["latest_version"])
                _unlink_quiet(dest)
                with self._lock:
                    self._staging_root = root
                    self._apk_path = None
            else:
                with self._lock:
                    self._apk_path = dest
                    self._staging_root = None
            with self._lock:
                self._state.update({
                    "state": "ready",
                    "progress": 100.0,
                    "downloaded": True,
                    "ready": True,
                    "error": "",
                })
                if self.platform == "windows" or not patch_applied:
                    total = self._state["total_bytes"] or self._state["downloaded_bytes"]
                else:
                    total = int(self._state["total_bytes"])
                self._state["downloaded_bytes"] = total
                self._state["total_bytes"] = total
        except Exception as exc:  # noqa: BLE001 - feed the UI a readable error
            if staging_dir is not None:
                shutil.rmtree(staging_dir, ignore_errors=True)
            _unlink_quiet(dest)
            _unlink_quiet(dest.with_name(dest.name + ".part"))
            message = str(exc) if isinstance(exc, UpdateError) else f"Не удалось скачать обновление: {exc}"
            with self._lock:
                self._state.update({
                    "state": "error",
                    "error": message,
                    "progress": 0.0,
                    "downloaded": False,
                    "ready": False,
                })

    def _download_and_apply_patch(self, snapshot: dict[str, Any], patch: dict[str, Any], dest: Path) -> None:
        """Download the delta patch and rebuild the full target APK from it."""
        patch_name = str(patch.get("name") or "")
        if not patch_name or not patch.get("url"):
            raise UpdateError("В релизе нет патча обновления.")
        patch_file = self.updates_dir / Path(patch_name).name
        patch_size = int(patch.get("size") or 0)

        def patch_progress(done: int, total: int) -> None:
            total_for_percent = total or patch_size or 1
            with self._lock:
                if self._state["state"] != "downloading":
                    return
                self._state["total_bytes"] = int(total_for_percent)
                self._state["downloaded_bytes"] = int(min(done, total_for_percent))
                # Patch download takes the first 90% of the progress bar; the
                # remaining 10% is applying it to the installed APK.
                self._state["progress"] = round(min(90.0, done * 90.0 / total_for_percent), 1)

        try:
            self._download_func(
                str(patch["url"]),
                patch_file,
                str(patch.get("sha256") or ""),
                patch_size,
                patch_progress,
            )
            with self._lock:
                if self._state["state"] != "downloading":
                    return
                self._state["progress"] = 90.0
                self._state["total_bytes"] = patch_size or int(self._state.get("total_bytes") or 1)
                self._state["downloaded_bytes"] = self._state["total_bytes"]

            def apply_progress(done: int, total: int) -> None:
                if total <= 0:
                    return
                with self._lock:
                    if self._state["state"] != "downloading":
                        return
                    self._state["progress"] = round(90.0 + min(9.0, done * 9.0 / total), 1)

            apk_delta.apply_patch(
                snapshot["source_apk"],
                patch_file,
                dest,
                progress=apply_progress,
            )
            expected = str(snapshot.get("sha256") or "").upper()
            if expected and sha256_file(dest) != expected:
                raise UpdateError("SHA-256 результата патча не совпадает с APK из релиза.")
        finally:
            _unlink_quiet(patch_file)
            _unlink_quiet(patch_file.with_name(patch_file.name + ".part"))

    def install(self) -> dict[str, Any]:
        with self._lock:
            if self._state["state"] == "installing":
                return self._snapshot_locked()
            if self._state["state"] != "ready" or not self._state["ready"]:
                raise UpdateError("Обновление ещё не скачано.")
            if not self.can_install:
                raise UpdateError(
                    "Установка обновлений доступна только в установленной версии Kai для Windows или Android."
                )
            to_version = self._state["latest_version"]
            updates_dir = self.updates_dir
            if self.platform == "windows":
                root = self._staging_root
                if root is None or not (root / "Kai.exe").is_file():
                    raise UpdateError("Файлы обновления не найдены. Скачайте обновление заново.")
                script_path = updates_dir / "apply_update.ps1"
                script = build_windows_update_script(
                    root,
                    self.app_dir,
                    updates_dir,
                    self.pid,
                    self.current_version,
                    to_version,
                )
                write_windows_update_script(script_path, script)
                record_attempt(updates_dir, self.current_version, to_version, now=self._clock())
                try:
                    self._script_launcher(script_path, updates_dir)
                except Exception as exc:  # noqa: BLE001
                    clear_attempt(updates_dir)
                    raise UpdateError(f"Не удалось запустить установку обновления: {exc}") from None
                self._state.update({
                    "state": "installing",
                    "installing": True,
                    "restart_required": True,
                    "android_install": False,
                    "apk_name": "",
                    "error": "",
                })
                return self._snapshot_locked()
            if self.platform == "android":
                apk = self._apk_path
                if apk is None or not Path(apk).is_file():
                    raise UpdateError("Файл обновления не найден. Скачайте обновление заново.")
                record_attempt(updates_dir, self.current_version, to_version, now=self._clock())
                self._state.update({
                    "state": "installing",
                    "installing": True,
                    "restart_required": False,
                    "android_install": True,
                    "apk_name": Path(apk).name,
                    "error": "",
                })
                return self._snapshot_locked()
            raise UpdateError("Установка обновлений не поддерживается на этой платформе.")
