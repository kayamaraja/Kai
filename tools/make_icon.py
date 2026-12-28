"""Build static/icon/kai.ico and Android launcher icons from static/icon/kai.svg.

Uses Playwright + Microsoft Edge to rasterize the SVG at each target size, then
packs the PNG files into a single Windows icon and refreshes the Android
mipmap launcher PNGs. Run with the project venv:

    .venv\\Scripts\\python.exe -X utf8 tools\\make_icon.py
"""
from __future__ import annotations

import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ICON_DIR = ROOT / "static" / "icon"
SVG_PATH = ICON_DIR / "kai.svg"
ICO_PATH = ICON_DIR / "kai.ico"
PREVIEW_PATH = ICON_DIR / "kai-256.png"
ANDROID_RES = ROOT / "mobile" / "android" / "app" / "src" / "main" / "res"
SIZES = [16, 24, 32, 48, 64, 128, 256]
ANDROID_ICONS = {
    "mipmap-mdpi": 48,
    "mipmap-hdpi": 72,
    "mipmap-xhdpi": 96,
    "mipmap-xxhdpi": 144,
    "mipmap-xxxhdpi": 192,
}


def render_sizes(edge: str) -> dict[int, bytes]:
    from playwright.sync_api import sync_playwright

    svg_text = SVG_PATH.read_text(encoding="utf-8")
    images: dict[int, bytes] = {}
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=edge, headless=True)
        try:
            wanted = sorted(set(SIZES) | set(ANDROID_ICONS.values()))
            for size in wanted:
                page = browser.new_page(viewport={"width": size, "height": size}, device_scale_factor=1)
                page.set_content(
                    "<!doctype html><html><head><style>"
                    "html,body{margin:0;padding:0;background:transparent;width:100%;height:100%;overflow:hidden}"
                    "svg{display:block;width:100vw;height:100vh}"
                    "</style></head><body>" + svg_text + "</body></html>"
                )
                page.wait_for_timeout(60)
                images[size] = page.screenshot(omit_background=True, type="png")
                page.close()
        finally:
            browser.close()
    return images


def pack_ico(images: dict[int, bytes]) -> bytes:
    sizes = sorted(images)
    header = struct.pack("<HHH", 0, 1, len(sizes))
    offset = 6 + 16 * len(sizes)
    entries = []
    blobs = []
    for size in sizes:
        data = images[size]
        dim = 0 if size >= 256 else size
        entries.append(struct.pack("<BBBBHHII", dim, dim, 0, 0, 1, 32, len(data), offset))
        blobs.append(data)
        offset += len(data)
    return header + b"".join(entries) + b"".join(blobs)


def find_edge() -> str:
    import os

    candidates = [
        Path(os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)")) / "Microsoft" / "Edge" / "Application" / "msedge.exe",
        Path(os.environ.get("PROGRAMFILES", r"C:\Program Files")) / "Microsoft" / "Edge" / "Application" / "msedge.exe",
        Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "Edge" / "Application" / "msedge.exe",
    ]
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    raise SystemExit("Microsoft Edge not found")


def main() -> int:
    images = render_sizes(find_edge())
    ICO_PATH.write_bytes(pack_ico({size: images[size] for size in SIZES}))
    PREVIEW_PATH.write_bytes(images[256])
    print(f"Wrote {ICO_PATH} ({ICO_PATH.stat().st_size} bytes, sizes: {', '.join(str(s) for s in sorted(SIZES))})")
    print(f"Wrote {PREVIEW_PATH}")
    for folder, size in ANDROID_ICONS.items():
        target = ANDROID_RES / folder / "ic_launcher.png"
        if target.parent.is_dir():
            target.write_bytes(images[size])
            print(f"Wrote {target} ({size}x{size})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
