"""Build static/vendor/hanzi-writer-medians.json from hanzi-writer-data 2.0.

The recognizer reranks HanziLookup candidates by comparing drawn strokes with
Hanzi Writer median strokes.  Shipping every median in one compact file makes
that check deterministic and fully offline (no per-candidate requests and no
CDN dependency on Android).

Source: https://registry.npmjs.org/hanzi-writer-data/-/hanzi-writer-data-2.0.0.tgz
Data: Make Me a Hanzi / hanzi-writer-data (Arphic Public License, see
static/vendor/LICENSE-APL-hanzi-data.txt).
"""
from __future__ import annotations

import argparse
import json
import tarfile
import tempfile
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VENDOR = ROOT / "static" / "vendor"
MMAH = VENDOR / "mmah.json"
OUTPUT = VENDOR / "hanzi-writer-medians.json"
TARBALL_URL = "https://registry.npmjs.org/hanzi-writer-data/-/hanzi-writer-data-2.0.0.tgz"
UA = "Kai/1.0 (local study app)"


def load_supported() -> set[str]:
    data = json.loads(MMAH.read_text(encoding="utf-8"))
    return {
        entry[0]
        for entry in data["chars"]
        if isinstance(entry, list) and entry and isinstance(entry[0], str)
    }


def collect_medians(tarball: Path, supported: set[str]) -> dict[str, list]:
    medians: dict[str, list] = {}
    with tarfile.open(tarball, "r:gz") as archive:
        for member in archive.getmembers():
            if not member.isfile() or not member.name.startswith("package/"):
                continue
            name = member.name.rsplit("/", 1)[-1]
            if not name.endswith(".json"):
                continue
            char = name[: -len(".json")]
            if len(char) != 1 or char not in supported:
                continue
            handle = archive.extractfile(member)
            payload = json.loads(handle.read().decode("utf-8"))
            strokes = payload.get("medians")
            if not isinstance(strokes, list) or not strokes:
                raise ValueError(f"unexpected payload for {char!r}")
            medians[char] = strokes
    return medians


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tarball", type=Path, help="local hanzi-writer-data-2.0.0.tgz")
    args = parser.parse_args()
    supported = load_supported()
    temp_path: Path | None = None
    if args.tarball:
        tarball = args.tarball
    else:
        with tempfile.NamedTemporaryFile(suffix=".tgz", delete=False) as temp_file:
            temp_path = Path(temp_file.name)
        tarball = temp_path
        request = urllib.request.Request(TARBALL_URL, headers={"User-Agent": UA})
        with urllib.request.urlopen(request, timeout=60) as response, tarball.open("wb") as out:
            while True:
                chunk = response.read(1 << 16)
                if not chunk:
                    break
                out.write(chunk)
    try:
        medians = collect_medians(tarball, supported)
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)
    missing = sorted(supported - set(medians))
    if missing:
        raise SystemExit(f"missing medians for {len(missing)} mmah characters: {''.join(missing[:20])}")
    ordered = {char: medians[char] for char in sorted(medians)}
    raw = json.dumps(ordered, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    OUTPUT.write_bytes(raw)
    print(f"Wrote {OUTPUT.relative_to(ROOT)}: {len(ordered)} characters, {len(raw):,} bytes")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
