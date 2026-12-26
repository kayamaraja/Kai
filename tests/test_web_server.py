"""Tests for the browser/Cloudflare web entry point (serve_web.py)."""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
TMP_ROOT = ROOT / "data" / "tmp"
TMP_ROOT.mkdir(parents=True, exist_ok=True)
tempfile.tempdir = str(TMP_ROOT)

import serve_web  # noqa: E402


class ServeWebTests(unittest.TestCase):
    def test_personal_db_is_rejected(self):
        with self.assertRaises(SystemExit):
            serve_web.ensure_not_personal_db(serve_web.PERSONAL_DB)
        with self.assertRaises(SystemExit):
            serve_web.ensure_not_personal_db(ROOT / "data" / "app.db")

    def test_demo_and_custom_dbs_are_allowed(self):
        serve_web.ensure_not_personal_db(serve_web.DEMO_DB)
        serve_web.ensure_not_personal_db(TMP_ROOT / "web-test" / "app.db")
        serve_web.ensure_not_personal_db(ROOT / "data" / "web-demo-copy" / "app.db")

    def test_main_rejects_personal_db(self):
        with self.assertRaises(SystemExit):
            serve_web.main(["--db", str(serve_web.PERSONAL_DB)])
        with self.assertRaises(SystemExit):
            serve_web.main(["--db", "data/app.db"])

    def test_reset_database_files_removes_db_and_sidecars(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            db = folder / "app.db"
            sidecars = [Path(str(db) + s) for s in ("-wal", "-shm", "-journal")]
            other = folder / "keep.db"
            db.write_bytes(b"db")
            for p in sidecars:
                p.write_bytes(b"x")
            other.write_bytes(b"other")

            serve_web.reset_database_files(db)

            self.assertFalse(db.exists())
            for p in sidecars:
                self.assertFalse(p.exists())
            self.assertTrue(other.exists())

    def test_parser_defaults_and_env(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("KAI_WEB_PORT", None)
            os.environ.pop("KAI_PORT", None)
            args = serve_web.build_parser().parse_args([])
            self.assertEqual(args.host, "127.0.0.1")
            self.assertEqual(args.port, 8765)
            self.assertEqual(args.threads, 8)
            self.assertIsNone(args.db)
            self.assertFalse(args.fresh)

        with mock.patch.dict(os.environ, {"KAI_WEB_PORT": "8899", "KAI_PORT": "8777"}, clear=False):
            self.assertEqual(serve_web.build_parser().parse_args([]).port, 8899)
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("KAI_WEB_PORT", None)
            os.environ["KAI_PORT"] = "8777"
            self.assertEqual(serve_web.build_parser().parse_args([]).port, 8777)

    def test_main_validates_port_and_threads(self):
        with self.assertRaises(SystemExit) as ctx:
            serve_web.main(["--port", "0"])
        self.assertEqual(ctx.exception.code, 2)
        with self.assertRaises(SystemExit) as ctx:
            serve_web.main(["--port", "70000"])
        self.assertEqual(ctx.exception.code, 2)
        with self.assertRaises(SystemExit) as ctx:
            serve_web.main(["--threads", "0"])
        self.assertEqual(ctx.exception.code, 2)

    def test_request_body_limit_covers_import_overhead(self):
        from app import MAX_IMPORT_BYTES

        self.assertGreater(serve_web.MAX_REQUEST_BODY, MAX_IMPORT_BYTES)


if __name__ == "__main__":
    unittest.main()
