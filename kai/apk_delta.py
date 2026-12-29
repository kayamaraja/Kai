"""Content-defined delta patches for Kai Android APKs.

A full APK is ~200 MB because it bundles the offline web root, audio and
Chaquopy/Python.  Most of that payload is identical between consecutive
releases, so the updater downloads a much smaller patch
(``Kai-<new>-from-<old>-android.patch``) and applies it to the installed APK.

The patch is built from content-defined chunks (Gear rolling hash): the old
APK is split into chunks indexed by SHA-256; the new APK is split the same way
and every chunk that already exists in the old file becomes a copy reference,
everything else is stored as a zlib-compressed literal.  Because boundaries
depend on content, unchanged data is found even when zip offsets shift.

The format is intentionally tiny and pure-stdlib so the same module runs on
the build machine and inside Chaquopy on Android:

* 8 bytes magic ``KAIDLT01``
* uint32 little-endian header length
* UTF-8 JSON header (sizes, SHA-256 of source/target, chunk parameters, ...)
* operation stream: ``1 <Q source_offset> <I length>`` copy or
  ``2 <I length>`` literal (bytes are read from the decompressed literal
  stream)
* zlib-compressed concatenated literal bytes

Applying checks the SHA-256 of the source APK first and verifies the SHA-256
of the produced APK, so a mismatching base or a corrupted patch is rejected
before the installer ever sees the file.
"""
from __future__ import annotations

import hashlib
import json
import os
import struct
import zlib
from pathlib import Path
from typing import Any, BinaryIO, Callable

MAGIC = b"KAIDLT01"
FORMAT = 1
MIN_CHUNK = 4096
AVG_BITS = 16  # 1/65536 cut probability per byte -> ~64 KiB average chunk
MAX_CHUNK = 256 * 1024
COPY_OP = 1
DATA_OP = 2
COPY_STRUCT = struct.Struct("<BQI")
DATA_STRUCT = struct.Struct("<BI")
IO_CHUNK = 1024 * 1024
_MASK64 = (1 << 64) - 1


class DeltaError(RuntimeError):
    """Raised when a patch cannot be built or applied."""


def patch_name(target_version: str, source_version: str) -> str:
    return f"Kai-{target_version}-from-{source_version}-android.patch"


def _gear_table() -> tuple[int, ...]:
    values: list[int] = []
    state = 0x9E3779B97F4A7C15
    for _ in range(256):
        state = (state + 0x9E3779B97F4A7C15) & _MASK64
        z = state
        z = ((z ^ (z >> 30)) * 0xBF58476D1CE4E5B9) & _MASK64
        z = ((z ^ (z >> 27)) * 0x94D049BB133111EB) & _MASK64
        z ^= z >> 31
        values.append(z & _MASK64)
    return tuple(values)


GEAR = _gear_table()


def _iter_chunks(
    handle: BinaryIO,
    *,
    min_size: int = MIN_CHUNK,
    avg_bits: int = AVG_BITS,
    max_size: int = MAX_CHUNK,
):
    """Yield content-defined chunks from a binary stream."""
    mask = (1 << avg_bits) - 1
    gear = GEAR
    buf = bytearray()
    rolling = 0
    while True:
        data = handle.read(IO_CHUNK)
        if not data:
            if buf:
                yield bytes(buf)
            return
        for byte in data:
            buf.append(byte)
            rolling = ((rolling << 1) + gear[byte]) & _MASK64
            size = len(buf)
            if size >= min_size and ((rolling & mask) == 0 or size >= max_size):
                yield bytes(buf)
                buf.clear()
                rolling = 0


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(IO_CHUNK), b""):
            digest.update(chunk)
    return digest.hexdigest().upper()


def make_patch(
    source_apk: str | Path,
    target_apk: str | Path,
    patch_path: str | Path,
    *,
    source_version: str = "",
    target_version: str = "",
    progress: Callable[[int, int], None] | None = None,
) -> dict[str, Any]:
    """Create a delta patch that turns ``source_apk`` into ``target_apk``."""
    source_apk = Path(source_apk)
    target_apk = Path(target_apk)
    patch_path = Path(patch_path)
    if not source_apk.is_file():
        raise DeltaError(f"Исходный APK не найден: {source_apk}")
    if not target_apk.is_file():
        raise DeltaError(f"Целевой APK не найден: {target_apk}")

    source_size = source_apk.stat().st_size
    target_size = target_apk.stat().st_size
    source_sha = sha256_file(source_apk)
    target_sha = sha256_file(target_apk)
    total_work = max(1, source_size + target_size)
    if progress is not None:
        progress(0, total_work)

    # Index the source APK by SHA-256 of each content-defined chunk.
    index: dict[bytes, list[tuple[int, int]]] = {}
    processed = 0
    with source_apk.open("rb") as handle:
        for chunk in _iter_chunks(handle):
            key = hashlib.sha256(chunk).digest()[:16]
            index.setdefault(key, []).append((processed, len(chunk)))
            processed += len(chunk)
            if progress is not None:
                progress(source_size + min(processed, source_size), total_work)
    if processed != source_size:
        raise DeltaError("Не удалось прочитать исходный APK целиком.")

    operations: list[tuple[int, int, int]] = []  # (op, offset/0, length)
    literal_hasher = hashlib.sha256()
    pending_data = 0

    def flush_data() -> None:
        nonlocal pending_data
        if pending_data:
            operations.append((DATA_OP, 0, pending_data))
            pending_data = 0

    patch_path.parent.mkdir(parents=True, exist_ok=True)
    base = patch_path.name
    literals_tmp = patch_path.with_name(base + ".lit.tmp")
    literals_z_tmp = patch_path.with_name(base + ".litz.tmp")
    ops_tmp = patch_path.with_name(base + ".ops.tmp")
    final_tmp = patch_path.with_name(base + ".tmp")
    temporaries = (literals_tmp, literals_z_tmp, ops_tmp, final_tmp)
    try:
        with target_apk.open("rb") as src, source_apk.open("rb") as verify, literals_tmp.open("wb") as lit_out:
            processed = 0
            for chunk in _iter_chunks(src):
                key = hashlib.sha256(chunk).digest()[:16]
                matched_offset = -1
                for offset, length in index.get(key, ()):
                    if length != len(chunk):
                        continue
                    verify.seek(offset)
                    if verify.read(length) == chunk:
                        matched_offset = offset
                        break
                if matched_offset >= 0:
                    flush_data()
                    if operations and operations[-1][0] == COPY_OP:
                        prev_op, prev_off, prev_len = operations[-1]
                        if prev_off + prev_len == matched_offset:
                            operations[-1] = (COPY_OP, prev_off, prev_len + len(chunk))
                        else:
                            operations.append((COPY_OP, matched_offset, len(chunk)))
                    else:
                        operations.append((COPY_OP, matched_offset, len(chunk)))
                else:
                    lit_out.write(chunk)
                    literal_hasher.update(chunk)
                    pending_data += len(chunk)
                processed += len(chunk)
                if progress is not None:
                    progress(source_size + min(processed, target_size), total_work)
            flush_data()
            if processed != target_size:
                raise DeltaError("Не удалось прочитать целевой APK целиком.")

            ops_bytes = 0
            with ops_tmp.open("wb") as ops_out:
                for op, offset, length in operations:
                    if op == COPY_OP:
                        ops_out.write(COPY_STRUCT.pack(COPY_OP, offset, length))
                        ops_bytes += COPY_STRUCT.size
                    else:
                        ops_out.write(DATA_STRUCT.pack(DATA_OP, length))
                        ops_bytes += DATA_STRUCT.size

        literal_size = literals_tmp.stat().st_size
        literal_zsize = 0
        compressor = zlib.compressobj(9)
        with literals_tmp.open("rb") as lit_in, literals_z_tmp.open("wb") as zout:
            while True:
                block = lit_in.read(IO_CHUNK)
                if not block:
                    break
                packed = compressor.compress(block)
                if packed:
                    zout.write(packed)
                    literal_zsize += len(packed)
            tail = compressor.flush()
            if tail:
                zout.write(tail)
                literal_zsize += len(tail)

        header = {
            "format": FORMAT,
            "source_version": str(source_version),
            "target_version": str(target_version),
            "source_size": source_size,
            "source_sha256": source_sha.lower(),
            "target_size": target_size,
            "target_sha256": target_sha.lower(),
            "chunk": {"min": MIN_CHUNK, "avg_bits": AVG_BITS, "max": MAX_CHUNK},
            "ops_count": len(operations),
            "ops_bytes": ops_bytes,
            "literals_size": literal_size,
            "literals_sha256": literal_hasher.hexdigest(),
            "literals_zsize": literal_zsize,
        }
        header_bytes = json.dumps(header, ensure_ascii=False, sort_keys=True).encode("utf-8")
        with final_tmp.open("wb") as out:
            out.write(MAGIC)
            out.write(struct.pack("<I", len(header_bytes)))
            out.write(header_bytes)
            for part_path in (ops_tmp, literals_z_tmp):
                with part_path.open("rb") as part_in:
                    while True:
                        block = part_in.read(IO_CHUNK)
                        if not block:
                            break
                        out.write(block)
        os.replace(final_tmp, patch_path)
        if progress is not None:
            progress(total_work, total_work)
        patch_size = patch_path.stat().st_size
        header["patch_size"] = patch_size
        header["savings"] = round(1.0 - patch_size / max(1, target_size), 4)
        return header
    finally:
        for leftover in temporaries:
            try:
                leftover.unlink()
            except OSError:
                pass


def _read_header(handle: BinaryIO) -> tuple[dict[str, Any], bytes]:
    magic = handle.read(len(MAGIC))
    if magic != MAGIC:
        raise DeltaError("Файл не является патчем Kai.")
    raw_len = handle.read(4)
    if len(raw_len) != 4:
        raise DeltaError("Повреждённый заголовок патча.")
    (header_len,) = struct.unpack("<I", raw_len)
    if header_len <= 0 or header_len > 1024 * 1024:
        raise DeltaError("Повреждённый заголовок патча.")
    raw_header = handle.read(header_len)
    if len(raw_header) != header_len:
        raise DeltaError("Повреждённый заголовок патча.")
    try:
        header = json.loads(raw_header.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise DeltaError("Повреждённый заголовок патча.") from None
    if not isinstance(header, dict) or header.get("format") != FORMAT:
        raise DeltaError("Неподдерживаемая версия патча.")
    ops = handle.read(int(header.get("ops_bytes") or 0))
    if len(ops) != int(header.get("ops_bytes") or 0):
        raise DeltaError("Повреждённый список операций патча.")
    return header, ops


def apply_patch(
    source_apk: str | Path,
    patch_path: str | Path,
    output_apk: str | Path,
    *,
    progress: Callable[[int, int], None] | None = None,
) -> dict[str, Any]:
    """Apply ``patch_path`` to ``source_apk`` and write ``output_apk``.

    The source file is fully verified against the patch header before output
    is written; the result is written to a ``.part`` file, verified by size and
    SHA-256 and only then renamed to ``output_apk``.
    """
    source_apk = Path(source_apk)
    patch_path = Path(patch_path)
    output_apk = Path(output_apk)
    if not source_apk.is_file():
        raise DeltaError("Установленный APK не найден для применения патча.")
    if not patch_path.is_file():
        raise DeltaError("Файл патча не найден.")
    with patch_path.open("rb") as handle:
        header, ops = _read_header(handle)
        literal_offset = handle.tell()

    source_size = int(header.get("source_size") or 0)
    target_size = int(header.get("target_size") or 0)
    if source_apk.stat().st_size != source_size:
        raise DeltaError("Размер установленного APK не совпадает с патчем.")
    if sha256_file(source_apk).lower() != str(header.get("source_sha256") or "").lower():
        raise DeltaError("Установленный APK не совпадает с базовой версией патча.")

    output_apk.parent.mkdir(parents=True, exist_ok=True)
    part = output_apk.with_name(output_apk.name + ".part")
    digest = hashlib.sha256()
    literal_digest = hashlib.sha256()
    written = 0
    literal_written = 0
    try:
        with patch_path.open("rb") as patch_file, source_apk.open("rb") as src, part.open("wb") as dst:
            patch_file.seek(literal_offset)
            decompressor = zlib.decompressobj()
            literal_buffer = bytearray()

            def ensure_literal(need: int) -> None:
                nonlocal literal_written
                while len(literal_buffer) < need:
                    if decompressor.unconsumed_tail:
                        raw = decompressor.unconsumed_tail
                    else:
                        raw = patch_file.read(IO_CHUNK)
                    if not raw:
                        if decompressor.eof and len(literal_buffer) < need:
                            raise DeltaError("Патч обрывается на литеральных данных.")
                        raise DeltaError("Повреждённые литеральные данные патча.")
                    out = decompressor.decompress(raw, max(need - len(literal_buffer), 4096))
                    if out:
                        literal_buffer.extend(out)
                        literal_digest.update(out)
                        literal_written += len(out)
                    if len(literal_buffer) >= need:
                        break
                    if decompressor.eof and len(literal_buffer) < need:
                        raise DeltaError("Патч обрывается на литеральных данных.")

            pos = 0
            for op, offset, length in _iter_ops(ops):
                if op == COPY_OP:
                    if offset + length > source_size:
                        raise DeltaError("Патч ссылается за пределы исходного APK.")
                    src.seek(offset)
                    remaining = length
                    while remaining > 0:
                        block = src.read(min(IO_CHUNK, remaining))
                        if not block:
                            raise DeltaError("Не удалось прочитать исходный APK.")
                        dst.write(block)
                        digest.update(block)
                        remaining -= len(block)
                        written += len(block)
                        if progress is not None:
                            progress(min(written, target_size), target_size)
                elif op == DATA_OP:
                    remaining = length
                    while remaining > 0:
                        ensure_literal(1)
                        take = min(remaining, len(literal_buffer), IO_CHUNK)
                        block = bytes(literal_buffer[:take])
                        del literal_buffer[:take]
                        dst.write(block)
                        digest.update(block)
                        remaining -= take
                        written += take
                        if progress is not None:
                            progress(min(written, target_size), target_size)
                else:
                    raise DeltaError("Неизвестная операция в патче.")
        if written != target_size:
            raise DeltaError("Размер результата не совпадает с ожидаемым.")
        if digest.hexdigest().lower() != str(header.get("target_sha256") or "").lower():
            raise DeltaError("SHA-256 результата применения патча не совпадает.")
        if literal_written != int(header.get("literals_size") or 0):
            raise DeltaError("Размер литеральных данных патча не совпадает.")
        if literal_digest.hexdigest().lower() != str(header.get("literals_sha256") or "").lower():
            raise DeltaError("Контрольная сумма литеральных данных патча не совпадает.")
        os.replace(part, output_apk)
        if progress is not None:
            progress(target_size, target_size)
        return {
            "target_size": target_size,
            "target_sha256": digest.hexdigest().upper(),
            "patch_size": patch_path.stat().st_size,
        }
    except Exception:
        try:
            part.unlink()
        except OSError:
            pass
        raise


def _iter_ops(ops: bytes):
    pos = 0
    size = len(ops)
    while pos < size:
        op = ops[pos]
        if op == COPY_OP:
            if pos + COPY_STRUCT.size > size:
                raise DeltaError("Повреждённый список операций патча.")
            _, offset, length = COPY_STRUCT.unpack_from(ops, pos)
            pos += COPY_STRUCT.size
            yield COPY_OP, offset, length
        elif op == DATA_OP:
            if pos + DATA_STRUCT.size > size:
                raise DeltaError("Повреждённый список операций патча.")
            _, length = DATA_STRUCT.unpack_from(ops, pos)
            pos += DATA_STRUCT.size
            yield DATA_OP, 0, length
        else:
            raise DeltaError("Неизвестная операция в патче.")
