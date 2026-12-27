"""Run Kai as a local web server for browser access (and Cloudflare Tunnel).

Unlike the desktop launcher (``Kai.exe`` / ``launcher.py``), this entry point
only starts the Flask application under the Waitress WSGI server and does not
open a native window.  It listens on ``127.0.0.1:8766`` by default (separate
from the desktop launcher on 8765, so both can run at once) so the app can be
published through a reverse proxy or ``cloudflared`` without exposing the port
directly to the network.

By default a separate demo database ``data/web-demo/app.db`` is used, so the
personal database ``data/app.db`` is never touched.  Pass ``--fresh`` to
recreate the demo database from the embedded seeds before starting.

Usage:
    python -X utf8 serve_web.py
    python -X utf8 serve_web.py --port 8799 --db data/tmp/web-test/app.db
    python -X utf8 serve_web.py --fresh
"""
from __future__ import annotations

import argparse
import logging
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

DEMO_DB = ROOT / "data" / "web-demo" / "app.db"
PERSONAL_DB = (ROOT / "data" / "app.db").resolve()
DEFAULT_PORT = 8766
# Multipart overhead on top of app.MAX_IMPORT_BYTES (150 MB).
MAX_REQUEST_BODY = 170 * 1024 * 1024


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Kai web server (Waitress + Flask)")
    parser.add_argument("--host", default="127.0.0.1", help="bind address (default: 127.0.0.1)")
    parser.add_argument(
        "--port",
        type=int,
        default=int(os.environ.get("KAI_WEB_PORT") or os.environ.get("KAI_PORT") or DEFAULT_PORT),
        help="port (default: 8766 or KAI_WEB_PORT / KAI_PORT)",
    )
    parser.add_argument(
        "--db",
        default=None,
        help="SQLite database path (default: data/web-demo/app.db)",
    )
    parser.add_argument("--threads", type=int, default=8, help="Waitress worker threads (default: 8)")
    parser.add_argument(
        "--fresh",
        action="store_true",
        help="recreate the database from the embedded seed decks before starting",
    )
    return parser


def ensure_not_personal_db(db_path: Path) -> None:
    if db_path.resolve() == PERSONAL_DB:
        raise SystemExit(
            "Отказано: веб-демо не должно использовать личную базу data/app.db. "
            "Укажите другой путь через --db или оставьте значение по умолчанию."
        )


def reset_database_files(db_path: Path) -> None:
    for suffix in ("", "-wal", "-shm", "-journal"):
        target = Path(str(db_path) + suffix)
        if target.is_file():
            target.unlink()


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not (1 <= args.port <= 65535):
        parser.error("--port должен быть в диапазоне 1..65535")
    if args.threads < 1:
        parser.error("--threads должен быть положительным числом")

    db_path = Path(args.db).expanduser() if args.db else DEMO_DB
    if not db_path.is_absolute():
        db_path = ROOT / db_path
    ensure_not_personal_db(db_path)

    if args.fresh:
        reset_database_files(db_path)

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
        stream=sys.stdout,
    )
    from waitress import serve

    from app import create_app

    flask_app = create_app(db_path)
    if args.host not in ("127.0.0.1", "localhost", "::1"):
        logging.getLogger("kai.web").warning(
            "Веб-демо слушает %s напрямую; для публикации в интернете используйте "
            "туннель и держите host=127.0.0.1", args.host
        )
    print(f"Kai web demo: http://{args.host}:{args.port}/", flush=True)
    print(f"Database: {db_path}", flush=True)
    print("Остановка: Ctrl+C или закройте окно запуска.", flush=True)
    try:
        serve(
            flask_app,
            host=args.host,
            port=args.port,
            threads=args.threads,
            ident="Kai",
            max_request_body_size=MAX_REQUEST_BODY,
        )
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
