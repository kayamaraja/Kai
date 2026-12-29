"""Full backups of the Kai database and imported deck audio.

A backup is a ZIP archive named ``kai-backup-YYYYMMDD-HHMMSS.zip`` with:

* ``manifest.json`` - format version, creation time and SHA-256/size of every
  other file in the archive;
* ``app.db`` - a consistent standalone SQLite copy of the database;
* ``media/decks/<deck id>/<file>`` - audio files of imported decks.

Legacy ``kai-backup-*.db`` files (SQLite only) remain readable, listable,
downloadable and restorable.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import sqlite3
import tempfile
import time
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

BACKUP_NAME_RE = re.compile(r"^kai-backup-\d{8}-\d{6}(?:-\d+)?\.(?:zip|db)$")
BACKUP_FORMAT = "kai-backup"
BACKUP_FORMAT_VERSION = 1
MANIFEST_NAME = "manifest.json"
DATABASE_NAME = "app.db"
MEDIA_PREFIX = "media/decks/"
REQUIRED_TABLES = {"cards", "decks", "progress", "reviews", "settings", "meta"}
MAX_ARCHIVE_ENTRIES = 20000
MAX_ARCHIVE_UNCOMPRESSED = 2 * 1024 * 1024 * 1024
MAX_MANIFEST_BYTES = 4 * 1024 * 1024
CHUNK_SIZE = 1024 * 1024
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


class BackupError(ValueError):
    """User-facing problem while creating, verifying or restoring a backup."""


# --------------------------------------------------------------------------- helpers


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(CHUNK_SIZE), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _unique_dated_path(directory: Path, prefix: str, suffix: str) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    candidate = directory / f"{prefix}-{stamp}{suffix}"
    index = 2
    while candidate.exists():
        candidate = directory / f"{prefix}-{stamp}-{index}{suffix}"
        index += 1
    return candidate


def _file_entry(path: Path) -> dict[str, Any]:
    stat = path.stat()
    return {
        "name": path.name,
        "size": int(stat.st_size),
        "created_at": int(stat.st_mtime * 1000),
        "kind": "archive" if path.suffix.lower() == ".zip" else "legacy",
    }


def _list_dated_files(directory: str | Path, pattern: re.Pattern[str]) -> list[dict[str, Any]]:
    folder = Path(directory)
    if not folder.is_dir():
        return []
    entries: list[dict[str, Any]] = []
    for path in folder.iterdir():
        if not path.is_file() or not pattern.match(path.name):
            continue
        try:
            entries.append(_file_entry(path))
        except OSError:
            continue
    entries.sort(key=lambda item: (item["created_at"], item["name"]), reverse=True)
    return entries


def list_backups(directory: str | Path) -> list[dict[str, Any]]:
    return _list_dated_files(directory, BACKUP_NAME_RE)


def _safe_arcname(name: str) -> bool:
    if not name or "\\" in name or name.startswith("/") or ":" in name:
        return False
    parts = name.split("/")
    return not any(part in ("", ".", "..") for part in parts)


def _is_media_arcname(name: str) -> bool:
    if not _safe_arcname(name) or not name.startswith(MEDIA_PREFIX):
        return False
    parts = name.split("/")
    return len(parts) >= 4 and parts[2].isdigit() and bool(parts[3])


# --------------------------------------------------------------------------- database


def verify_database_file(path: str | Path) -> str | None:
    """Return a problem description for an unusable SQLite backup, or None."""
    try:
        uri = Path(path).resolve().as_uri() + "?mode=ro"
        conn = sqlite3.connect(uri, uri=True)
    except (OSError, sqlite3.Error) as exc:
        return str(exc)
    try:
        row = conn.execute("PRAGMA integrity_check").fetchone()
        if not row or row[0] != "ok":
            return "проверка целостности не пройдена"
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        missing = sorted(REQUIRED_TABLES - tables)
        if missing:
            return "нет таблиц: " + ", ".join(missing)
        return None
    except sqlite3.Error as exc:
        return str(exc)
    finally:
        conn.close()


def restore_database_backup(conn: sqlite3.Connection, source_path: str | Path) -> None:
    """Overwrite the live database with the pages of a SQLite backup file."""
    uri = Path(source_path).resolve().as_uri() + "?mode=ro"
    source = sqlite3.connect(uri, uri=True)
    try:
        source.backup(conn)
    finally:
        source.close()


# --------------------------------------------------------------------------- create


def _collect_media(conn: sqlite3.Connection, media_dir: str | Path | None) -> list[tuple[str, Path]]:
    """Return ``(archive path, disk path)`` for audio of decks in the database."""
    if media_dir is None:
        return []
    root = Path(media_dir)
    if not root.is_dir():
        return []
    try:
        rows = conn.execute("SELECT id FROM decks").fetchall()
    except sqlite3.Error:
        rows = []
    deck_ids: set[int] = set()
    for row in rows:
        try:
            deck_ids.add(int(row[0]))
        except (TypeError, ValueError):
            continue
    root_resolved = root.resolve()
    files: list[tuple[str, Path]] = []
    for child in sorted(root.iterdir(), key=lambda item: item.name):
        if not child.is_dir() or child.is_symlink() or not child.name.isdigit():
            continue
        if int(child.name) not in deck_ids:
            continue
        for path in sorted(child.rglob("*")):
            if path.is_symlink() or not path.is_file():
                continue
            try:
                resolved = path.resolve()
                rel = path.relative_to(child)
            except (OSError, ValueError):
                continue
            if root_resolved not in resolved.parents:
                continue
            if any(part in ("", ".", "..") for part in rel.parts):
                continue
            files.append((f"{MEDIA_PREFIX}{child.name}/{rel.as_posix()}", path))
    files.sort(key=lambda item: item[0])
    return files


def create_backup(
    conn: sqlite3.Connection,
    backup_dir: str | Path,
    media_dir: str | Path | None = None,
    *,
    app_version: str = "",
) -> dict[str, Any]:
    """Write a full backup archive next to the database and return its entry."""
    folder = Path(backup_dir)
    target = _unique_dated_path(folder, "kai-backup", ".zip")
    part = target.with_name(target.name + ".part")
    try:
        with tempfile.TemporaryDirectory(prefix="kai_backup_create_") as tmp:
            db_copy = Path(tmp) / DATABASE_NAME
            dest = sqlite3.connect(str(db_copy))
            try:
                conn.backup(dest)
                try:
                    dest.execute("PRAGMA journal_mode = DELETE")
                except sqlite3.Error:
                    pass
                row = dest.execute("PRAGMA integrity_check").fetchone()
                ok = bool(row) and row[0] == "ok"
            finally:
                dest.close()
            if not ok:
                raise sqlite3.DatabaseError("backup integrity check failed")

            db_size = db_copy.stat().st_size
            db_sha = _sha256_file(db_copy)
            prepared: list[tuple[dict[str, Any], Path]] = []
            total_media = 0
            for arcname, path in _collect_media(conn, media_dir):
                size = path.stat().st_size
                digest = _sha256_file(path)
                prepared.append(({"path": arcname, "size": size, "sha256": digest}, path))
                total_media += size

            manifest = {
                "format": BACKUP_FORMAT,
                "version": BACKUP_FORMAT_VERSION,
                "created_at": datetime.now(timezone.utc)
                .replace(microsecond=0)
                .isoformat()
                .replace("+00:00", "Z"),
                "app_version": str(app_version or ""),
                "database": {"path": DATABASE_NAME, "size": db_size, "sha256": db_sha},
                "media": {
                    "count": len(prepared),
                    "size": total_media,
                    "files": [entry for entry, _path in prepared],
                },
            }
            try:
                with zipfile.ZipFile(part, "w", allowZip64=True) as archive:
                    archive.writestr(
                        MANIFEST_NAME,
                        json.dumps(manifest, ensure_ascii=False, indent=2).encode("utf-8"),
                        compress_type=zipfile.ZIP_DEFLATED,
                    )
                    archive.write(db_copy, DATABASE_NAME, compress_type=zipfile.ZIP_DEFLATED)
                    for entry, path in prepared:
                        archive.write(path, entry["path"], compress_type=zipfile.ZIP_STORED)
                os.replace(part, target)
            except Exception:
                try:
                    part.unlink()
                except OSError:
                    pass
                raise
        return _file_entry(target)
    except Exception:
        for leftover in (part, target):
            try:
                if leftover.exists():
                    leftover.unlink()
            except OSError:
                pass
        raise


# --------------------------------------------------------------------------- verify


def _inspect_zip(
    zf: zipfile.ZipFile,
) -> tuple[dict[str, tuple[int, str]], list[tuple[str, int, str]], str | None]:
    """Validate archive structure and manifest without reading file bodies.

    Returns ``(database_info, media_plan, problem)``; ``problem`` is None on
    success and a Russian description otherwise.
    """
    infos = zf.infolist()
    if not infos:
        return {}, [], "архив пустой"
    if len(infos) > MAX_ARCHIVE_ENTRIES:
        return {}, [], "слишком много файлов в архиве"
    seen: set[str] = set()
    by_name: dict[str, zipfile.ZipInfo] = {}
    total = 0
    for info in infos:
        name = info.filename
        if not _safe_arcname(name):
            return {}, [], "недопустимое имя файла в архиве"
        if name in seen:
            return {}, [], "повторяющиеся файлы в архиве"
        seen.add(name)
        if info.flag_bits & 0x1:
            return {}, [], "архив защищён паролем"
        if info.file_size < 0:
            return {}, [], "повреждённый размер файла в архиве"
        total += info.file_size
        if total > MAX_ARCHIVE_UNCOMPRESSED:
            return {}, [], "распакованный размер архива слишком большой"
        by_name[name] = info

    manifest_info = by_name.get(MANIFEST_NAME)
    if manifest_info is None:
        return {}, [], "в архиве нет manifest.json"
    if manifest_info.file_size > MAX_MANIFEST_BYTES:
        return {}, [], "слишком большой manifest.json"
    try:
        with zf.open(manifest_info) as handle:
            raw = handle.read(MAX_MANIFEST_BYTES + 1)
    except (OSError, zipfile.BadZipFile, RuntimeError) as exc:
        return {}, [], f"не удалось прочитать manifest.json: {exc}"
    if len(raw) > MAX_MANIFEST_BYTES:
        return {}, [], "слишком большой manifest.json"
    try:
        manifest = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return {}, [], "manifest.json повреждён"
    if not isinstance(manifest, dict):
        return {}, [], "manifest.json повреждён"
    if manifest.get("format") != BACKUP_FORMAT:
        return {}, [], "неизвестный формат резервной копии"
    if manifest.get("version") != BACKUP_FORMAT_VERSION:
        return {}, [], "неподдерживаемая версия резервной копии"

    db_entry = manifest.get("database")
    if not isinstance(db_entry, dict) or db_entry.get("path") != DATABASE_NAME:
        return {}, [], "в manifest.json не указана база данных"
    if DATABASE_NAME not in by_name:
        return {}, [], "в архиве нет файла базы данных"
    db_size = db_entry.get("size")
    db_digest = db_entry.get("sha256")
    if not isinstance(db_size, int) or isinstance(db_size, bool) or db_size < 0:
        return {}, [], "повреждённый манифест базы данных"
    if not isinstance(db_digest, str) or not SHA256_RE.match(db_digest):
        return {}, [], "повреждённый манифест базы данных"
    if by_name[DATABASE_NAME].file_size != db_size:
        return {}, [], "размер базы данных в архиве не совпадает с manifest.json"

    media_block = manifest.get("media")
    if not isinstance(media_block, dict):
        return {}, [], "в manifest.json не указаны медиафайлы"
    files = media_block.get("files")
    if not isinstance(files, list):
        return {}, [], "в manifest.json не указаны медиафайлы"
    expected = {MANIFEST_NAME, DATABASE_NAME}
    media_plan: list[tuple[str, int, str]] = []
    declared_size = 0
    for item in files:
        if not isinstance(item, dict):
            return {}, [], "manifest.json повреждён"
        arcname = item.get("path")
        size = item.get("size")
        digest = item.get("sha256")
        if not isinstance(arcname, str) or not _is_media_arcname(arcname):
            return {}, [], "недопустимый путь медиафайла в архиве"
        if arcname in expected:
            return {}, [], "повторяющиеся файлы в архиве"
        if not isinstance(size, int) or isinstance(size, bool) or size < 0:
            return {}, [], "повреждённый манифест медиафайлов"
        if not isinstance(digest, str) or not SHA256_RE.match(digest):
            return {}, [], "повреждённый манифест медиафайлов"
        if arcname not in by_name:
            return {}, [], "в архиве отсутствует файл из manifest.json"
        if by_name[arcname].file_size != size:
            return {}, [], "размер медиафайла в архиве не совпадает с manifest.json"
        expected.add(arcname)
        media_plan.append((arcname, size, digest))
        declared_size += size
    if seen != expected:
        return {}, [], "состав архива не совпадает с manifest.json"
    if media_block.get("count") != len(media_plan) or media_block.get("size") != declared_size:
        return {}, [], "manifest.json повреждён"
    return {DATABASE_NAME: (db_size, db_digest)}, media_plan, None


def _stream_member(
    zf: zipfile.ZipFile,
    info: zipfile.ZipInfo,
    expected_size: int,
    expected_sha: str,
    dest: Path | None = None,
) -> str | None:
    """Verify one zip member (optionally extracting it) against manifest data."""
    digest = hashlib.sha256()
    written = 0
    out = None
    try:
        if dest is not None:
            dest.parent.mkdir(parents=True, exist_ok=True)
            out = dest.open("wb")
        with zf.open(info) as src:
            while True:
                chunk = src.read(CHUNK_SIZE)
                if not chunk:
                    break
                written += len(chunk)
                if written > expected_size:
                    if out is not None:
                        out.close()
                        out = None
                        dest.unlink(missing_ok=True)
                    return "размер файла в архиве не совпадает с manifest.json"
                digest.update(chunk)
                if out is not None:
                    out.write(chunk)
    except (OSError, zipfile.BadZipFile, RuntimeError) as exc:
        if out is not None:
            try:
                out.close()
            except OSError:
                pass
        if dest is not None:
            try:
                dest.unlink(missing_ok=True)
            except OSError:
                pass
        return f"не удалось прочитать файл из архива: {exc}"
    finally:
        if out is not None:
            try:
                out.close()
            except OSError:
                pass
    if written != expected_size:
        if dest is not None:
            try:
                dest.unlink(missing_ok=True)
            except OSError:
                pass
        return "размер файла в архиве не совпадает с manifest.json"
    if digest.hexdigest() != expected_sha:
        if dest is not None:
            try:
                dest.unlink(missing_ok=True)
            except OSError:
                pass
        return "контрольная сумма файла в архиве не совпадает с manifest.json"
    return None


def _verify_archive(path: Path) -> str | None:
    try:
        zf = zipfile.ZipFile(path)
    except (OSError, zipfile.BadZipFile) as exc:
        return f"не удалось открыть архив: {exc}"
    with zf:
        db_plan, media_plan, problem = _inspect_zip(zf)
        if problem:
            return problem
        db_size, db_sha = db_plan[DATABASE_NAME]
        try:
            with tempfile.TemporaryDirectory(prefix="kai_backup_verify_") as tmp:
                db_path = Path(tmp) / DATABASE_NAME
                problem = _stream_member(zf, zf.getinfo(DATABASE_NAME), db_size, db_sha, db_path)
                if problem:
                    return problem
                sql_problem = verify_database_file(db_path)
                if sql_problem:
                    return sql_problem
        except OSError as exc:
            return str(exc)
        for arcname, size, digest in media_plan:
            problem = _stream_member(zf, zf.getinfo(arcname), size, digest)
            if problem:
                return problem
        return None


def verify_backup_file(path: str | Path) -> str | None:
    """Return a problem description for an unusable backup, or None."""
    target = Path(path)
    suffix = target.suffix.lower()
    if suffix == ".db":
        return verify_database_file(target)
    if suffix == ".zip":
        return _verify_archive(target)
    return "неизвестный формат резервной копии"


# --------------------------------------------------------------------------- restore


def _stage_archive(path: Path, work: Path) -> tuple[Path, Path, int]:
    """Verify/extract a backup archive into ``work`` and return db + media paths."""
    try:
        zf = zipfile.ZipFile(path)
    except (OSError, zipfile.BadZipFile) as exc:
        raise BackupError(f"не удалось открыть архив: {exc}") from None
    with zf:
        db_plan, media_plan, problem = _inspect_zip(zf)
        if problem:
            raise BackupError(problem)
        db_size, db_sha = db_plan[DATABASE_NAME]
        db_path = work / DATABASE_NAME
        problem = _stream_member(zf, zf.getinfo(DATABASE_NAME), db_size, db_sha, db_path)
        if problem:
            raise BackupError(problem)
        problem = verify_database_file(db_path)
        if problem:
            raise BackupError(problem)
        stage_decks = work / "media" / "decks"
        stage_decks.mkdir(parents=True, exist_ok=True)
        for arcname, size, digest in media_plan:
            rel = arcname[len(MEDIA_PREFIX):]
            target = stage_decks / rel
            problem = _stream_member(zf, zf.getinfo(arcname), size, digest, target)
            if problem:
                raise BackupError(problem)
        return db_path, stage_decks, len(media_plan)


def restore_backup(
    conn: sqlite3.Connection,
    source_path: str | Path,
    media_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Restore the database and (for ZIP archives) imported deck audio.

    Raises :class:`BackupError` for a damaged archive or *OSError* /
    *sqlite3.Error* when writing fails.  Existing media is kept untouched for
    legacy ``.db`` backups.
    """
    path = Path(source_path)
    suffix = path.suffix.lower()
    if suffix == ".db":
        restore_database_backup(conn, path)
        return {"media_restored": False, "media_files": 0}
    if suffix != ".zip":
        raise BackupError("неизвестный формат резервной копии")

    media_root = Path(media_dir) if media_dir is not None else None
    if media_root is not None:
        media_root.parent.mkdir(parents=True, exist_ok=True)
        temp_parent: str | None = str(media_root.parent)
    else:
        temp_parent = None
    with tempfile.TemporaryDirectory(
        prefix=".kai-restore-", dir=temp_parent, ignore_cleanup_errors=True
    ) as tmp:
        work = Path(tmp)
        db_path, stage_decks, media_count = _stage_archive(path, work)
        if media_root is None:
            restore_database_backup(conn, db_path)
            return {"media_restored": False, "media_files": 0}

        old_dir = work / "old-decks"
        moved_old = False
        swapped = False
        if media_root.exists():
            os.replace(media_root, old_dir)
            moved_old = True
        try:
            os.replace(stage_decks, media_root)
            swapped = True
            restore_database_backup(conn, db_path)
        except Exception:
            # Put the previous media back if the database could not be
            # replaced; the old folder lives in the temp dir until cleanup.
            if swapped:
                try:
                    os.replace(media_root, work / "failed-decks")
                except OSError:
                    shutil.rmtree(media_root, ignore_errors=True)
            if moved_old:
                try:
                    os.replace(old_dir, media_root)
                except OSError:
                    pass
            raise
        # Successful swap: the old media lives in the temp folder and is
        # removed with it when the context manager exits.
        return {"media_restored": True, "media_files": media_count}
