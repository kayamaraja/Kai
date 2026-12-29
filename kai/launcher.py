"""Kai launcher: local Flask server + native pywebview window (WebView2).

What it does
------------
1. Starts the local Flask server (127.0.0.1:<port>) in a background thread.
2. Opens a native window titled "Kai" using pywebview with the Edge WebView2
   engine (own window and icon, no browser chrome, no msedge.exe process).
3. Keeps the server alive while the window is open and shuts it down when the
   window closes.
4. Works both from source (``python -m kai`` / ``python -m kai.launcher``)
   and from the single-file PyInstaller ``Kai.exe``.

Launch by double-clicking ``Kai.exe`` (or run ``python -m kai`` from the
sources). Logs go to ``data/launcher.log``.
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import threading
import time
import urllib.parse
import urllib.request
import webbrowser
from pathlib import Path

ROOT = (
    Path(sys.executable).resolve().parent
    if getattr(sys, "frozen", False)
    else Path(__file__).resolve().parent.parent
)
DATA_DIR = ROOT / "data"
TMP_DIR = DATA_DIR / "tmp"
WEBVIEW_PROFILE = DATA_DIR / "webview2-profile"
ICON_PATH = ROOT / "static" / "icon" / "kai.ico"
LOG_FILE = DATA_DIR / "launcher.log"
MAX_LOG_BYTES = 2_000_000
DB_PATH = Path(os.environ.get("KAI_DB") or os.environ.get("HANZIDRAW_DB") or (DATA_DIR / "app.db"))
DEFAULT_PORT = int(os.environ.get("KAI_PORT") or os.environ.get("HANZIDRAW_PORT") or "8765")
HOST = "127.0.0.1"

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

log = logging.getLogger("kai.launcher")


def setup_logging() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    TMP_DIR.mkdir(parents=True, exist_ok=True)
    # Keep WebView2/helper temporary files inside data/tmp as well.
    os.environ["TEMP"] = str(TMP_DIR)
    os.environ["TMP"] = str(TMP_DIR)
    # Keep the launcher log bounded: rotate it once at startup when it grows.
    try:
        if LOG_FILE.is_file() and LOG_FILE.stat().st_size >= MAX_LOG_BYTES:
            backup = LOG_FILE.with_name(LOG_FILE.name + ".1")
            if backup.exists():
                backup.unlink()
            LOG_FILE.replace(backup)
    except OSError:
        pass
    stream = open(LOG_FILE, "a", encoding="utf-8", buffering=1)
    # Windowed Kai.exe has no console streams; send everything to the log file.
    if sys.stdout is None:
        sys.stdout = stream
    if sys.stderr is None:
        sys.stderr = stream
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    file_handler = logging.StreamHandler(stream)
    file_handler.setFormatter(fmt)
    root.addHandler(file_handler)
    log.info(
        "--- Kai launcher start (pid=%s, frozen=%s) ---",
        os.getpid(),
        bool(getattr(sys, "frozen", False)),
    )


def server_is_up(port: int) -> bool:
    try:
        with urllib.request.urlopen(f"http://{HOST}:{port}/api/overview", timeout=1.5) as response:
            if response.status != 200:
                return False
            payload = json.loads(response.read().decode("utf-8"))
            return isinstance(payload, dict) and "total_cards" in payload
    except Exception:  # noqa: BLE001 - any network/HTTP error means "not our server"
        return False


def wait_until_ready(port: int, timeout: float = 15.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if server_is_up(port):
            return True
        time.sleep(0.15)
    return False


def run_server_in_thread(port_preference: int):
    from werkzeug.serving import make_server

    from kai.app import create_app

    logging.getLogger("werkzeug").setLevel(logging.INFO)
    flask_app = create_app(DB_PATH)
    try:
        server = make_server(HOST, port_preference, flask_app, threaded=True)
    except OSError:
        log.warning("Port %s is busy, picking a free port", port_preference)
        server = make_server(HOST, 0, flask_app, threaded=True)
    port = int(server.server_port)
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.25}, daemon=True)
    thread.start()
    log.info("Flask server started on http://%s:%s/ (db=%s)", HOST, port, DB_PATH)
    return server, port


def webview_debug_port() -> int | None:
    raw = (os.environ.get("KAI_WEBVIEW_DEBUG_PORT") or "").strip()
    if not raw:
        return None
    try:
        port = int(raw)
    except ValueError:
        log.warning("Ignoring invalid KAI_WEBVIEW_DEBUG_PORT=%r", raw)
        return None
    if 1 <= port <= 65535:
        return port
    log.warning("Ignoring out-of-range KAI_WEBVIEW_DEBUG_PORT=%r", raw)
    return None


class LauncherApi:
    """Methods exposed to the page as ``window.pywebview.api``."""

    def __init__(self) -> None:
        self._window = None

    def attach(self, window) -> None:
        self._window = window

    def quit_for_update(self) -> bool:
        """Close the window so the update script can replace files and relaunch Kai."""
        window = self._window
        if window is None:
            return False
        log.info("Update install requested from UI; closing window for restart")
        try:
            window.destroy()
        except Exception:  # noqa: BLE001
            log.exception("Cannot close window for update")
            return False
        return True

    def open_external(self, url: str) -> bool:
        """Open an http(s) link (for example the GitHub release) in the system browser."""
        parsed = urllib.parse.urlparse(str(url or ""))
        if parsed.scheme not in ("http", "https"):
            return False
        try:
            webbrowser.open(str(url))
            return True
        except Exception:  # noqa: BLE001
            log.exception("Cannot open external URL %r", url)
            return False


def run_webview(url: str) -> None:
    import webview

    debug_port = webview_debug_port()
    if debug_port is not None:
        webview.settings["REMOTE_DEBUGGING_PORT"] = debug_port
    WEBVIEW_PROFILE.mkdir(parents=True, exist_ok=True)
    api = LauncherApi()
    window = webview.create_window(
        "Kai",
        url,
        width=1320,
        height=920,
        min_size=(360, 480),
        resizable=True,
        background_color="#1e1e1e",
        text_select=True,
        js_api=api,
    )
    api.attach(window)
    start_kwargs: dict[str, object] = {
        "gui": "edgechromium",
        "private_mode": False,
        "storage_path": str(WEBVIEW_PROFILE),
    }
    if ICON_PATH.is_file():
        start_kwargs["icon"] = str(ICON_PATH)
    log.info(
        "Opening pywebview window: url=%s profile=%s icon=%s debug_port=%s",
        url,
        WEBVIEW_PROFILE,
        ICON_PATH.is_file(),
        debug_port,
    )
    webview.start(**start_kwargs)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Kai launcher")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    args = parser.parse_args(argv)

    setup_logging()
    server = None
    if server_is_up(args.port):
        log.info("Server already running on port %s", args.port)
        port = args.port
    else:
        server, port = run_server_in_thread(args.port)
        if not wait_until_ready(port):
            log.warning("Server did not answer on port %s before the window opened", port)
    url = f"http://{HOST}:{port}/"
    log.info("Serving at %s", url)

    exit_code = 0
    try:
        run_webview(url)
    except Exception:  # noqa: BLE001
        log.exception("pywebview window failed")
        exit_code = 1
    finally:
        if server is not None:
            log.info("App window closed; stopping server")
            server.shutdown()
            server.server_close()
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
