import http.client
import json
import logging
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

import app
import product


class DesktopTest(unittest.TestCase):
    def test_packaged_data_does_not_follow_extraction_directory(self):
        with tempfile.TemporaryDirectory() as temp:
            with patch.object(product.sys, "frozen", True, create=True), \
                    patch.dict(product.os.environ, LOCALAPPDATA=temp):
                self.assertEqual(product.data_dir(), Path(temp) / "MusicTag")
        self.assertEqual(product.data_dir(), Path(__file__).resolve().parents[1])

    def test_startup_error_and_browser_fallback(self):
        with patch("app.webbrowser.open", side_effect=OSError("browser")), \
                patch("builtins.print") as display:
            app.open_browser("http://127.0.0.1:8000")
            self.assertIn("手动", str(display.call_args))
        with self.assertRaisesRegex(ValueError, "端口"):
            app.port_number("65536")

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.logfile = Path(self.temp.name) / "music-tag.log"
        handler = app.configure_log(self.logfile)
        self.addCleanup(handler.close)
        self.addCleanup(app.log.removeHandler, handler)
        self.server = app.LocalServer(("127.0.0.1", 0), app.Handler)
        self.addCleanup(self.server.server_close)
        worker = threading.Thread(target=self.server.serve_forever, args=(0.02,))
        worker.start()
        self.addCleanup(worker.join)
        self.addCleanup(self.server.shutdown)

    def request(self, path, payload=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=3)
        try:
            if payload is None:
                conn.request("GET", path)
            else:
                conn.request("POST", path, payload, {"Content-Type": "application/json"})
            response = conn.getresponse()
            return response.status, response.read()
        finally:
            conn.close()

    def test_version_and_static_allowlist(self):
        status, body = self.request("/")
        self.assertEqual(status, 200)
        self.assertIn(product.VERSION, body.decode())
        self.assertIn(b"/favicon.ico", body)
        for name in product.WEB_FILES:
            self.assertEqual(self.request("/" + name)[0], 200)
        self.assertEqual(self.request("/product.py")[0], 404)
        self.assertEqual(self.request("/music-tag.log")[0], 404)

    def test_errors_are_actionable_and_private(self):
        for bad in (b"[1]", b"{", b'{"path":"private/name.mp3"}'):
            self.assertIn("error", json.loads(self.request("/api/apply", bad)[1]))
        with patch("app.api_pick_folder", side_effect=RuntimeError("private/name.mp3")):
            error = json.loads(self.request("/api/pick_folder", b"{}")[1])["error"]
            self.assertIn("粘贴", error)
        with patch("app.api_scan", side_effect=PermissionError("private/name.mp3")):
            error = json.loads(self.request("/api/scan", b"{}")[1])["error"]
            self.assertIn("权限", error)
        with patch("app.api_scan", side_effect=RuntimeError("private/name.mp3")):
            error = json.loads(self.request("/api/scan", b"{}")[1])["error"]
            self.assertIn("日志", error)
        self.request("/private/name.mp3?token=confidential")
        log = self.logfile.read_text(encoding="utf-8")
        self.assertIn("RuntimeError", log)
        self.assertIn("scan", log)
        self.assertNotIn("private", log + error)
        self.assertNotIn("confidential", log)

    def test_failed_results_are_logged_without_file_details(self):
        result = {"status": "fail", "path": "private/name.mp3", "msg": "private response"}
        with patch("app.dispatch", return_value=result):
            self.assertEqual(json.loads(self.request("/api/apply", b"{}")[1]), result)
        text = self.logfile.read_text(encoding="utf-8")
        self.assertIn("apply", text)
        self.assertIn("fail", text)
        self.assertNotIn("private", text)
        self.assertEqual(app.log.level, logging.INFO)
