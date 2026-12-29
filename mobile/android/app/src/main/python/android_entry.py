"""Android bootstrap: run the Kai Flask app locally inside the APK.

Java's MainActivity extracts ``webroot.zip`` (templates + static files) into
the app's private files directory, then calls :func:`start`.  This module
starts the unchanged Kai Flask backend on an ephemeral localhost port with
``KAI_BASE_DIR`` pointing at the extracted files and ``KAI_OFFLINE=1`` (the
learning features never call external services; only the update panel talks to
GitHub when the user checks for or downloads an update).  The WebView inside
the app loads ``http://127.0.0.1:<port>/``; the phone needs no internet
connection for lessons.
"""
from __future__ import annotations

import logging
import os
import threading

_server = None
_thread = None
_lock = threading.Lock()


def start(base_dir: str, db_path: str, version: str = "dev", apk_path: str = "") -> int:
    """Create the app database if needed and serve the Flask app on 127.0.0.1.

    ``apk_path`` is the installed base APK (``ApplicationInfo.sourceDir``)
    used as the source for delta updates.  Returns the chosen port.  Calling
    it again stops any previous server.
    """
    stop()
    os.environ["KAI_BASE_DIR"] = str(base_dir)
    os.environ["KAI_DB"] = str(db_path)
    os.environ["KAI_OFFLINE"] = "1"
    os.environ["KAI_PLATFORM"] = "android"
    os.environ["KAI_VERSION"] = str(version)
    if apk_path:
        os.environ["KAI_ANDROID_APK_PATH"] = str(apk_path)
    else:
        os.environ.pop("KAI_ANDROID_APK_PATH", None)

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    logging.getLogger("werkzeug").setLevel(logging.WARNING)

    from werkzeug.serving import make_server

    from kai import app as kai_app

    flask_app = kai_app.create_app(str(db_path))
    server = make_server("127.0.0.1", 0, flask_app, threaded=True)
    port = int(server.server_port)
    thread = threading.Thread(
        target=server.serve_forever,
        kwargs={"poll_interval": 0.25},
        name="kai-http",
        daemon=True,
    )
    with _lock:
        global _server, _thread
        _server = server
        _thread = thread
    thread.start()
    logging.getLogger("kai.android").info(
        "Kai %s local server on http://127.0.0.1:%s/ (base=%s, db=%s)",
        version, port, base_dir, db_path,
    )
    return port


def stop() -> None:
    """Stop the local HTTP server (called when the activity is destroyed)."""
    with _lock:
        global _server, _thread
        server = _server
        _thread = None
        _server = None
    if server is None:
        return
    try:
        server.shutdown()
    except Exception:  # noqa: BLE001 - shutdown must never crash Java cleanup
        pass
    try:
        server.server_close()
    except Exception:  # noqa: BLE001
        pass
