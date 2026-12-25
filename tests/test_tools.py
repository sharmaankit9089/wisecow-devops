from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
import time
import unittest

from scripts.health_check import check
from scripts.log_analyzer import analyze


class Logs(unittest.TestCase):
    def test_combined_and_common(self):
        lines = Path("examples/access.log").read_text().splitlines()
        report = analyze(lines + ["invalid"], top=1)
        self.assertEqual(report["requests"], 3)
        self.assertEqual(report["errors_404"], 1)
        self.assertEqual(report["skipped_lines"], 1)
        self.assertEqual(report["top_pages"], {"/": 2})
        self.assertEqual(report["top_clients"], {"192.0.2.1": 2})

    def test_empty(self):
        self.assertEqual(analyze([])["errors_404"], 0)

    def test_early_timeout_and_malformed_protocol(self):
        prefix = "192.0.2.1 - - [14/Oct/2025:10:00:00 +0000] "
        report = analyze([prefix + '"-" 408 0',
                          prefix + '"GET / HTTP/..." 200 1',
                          prefix + '"GET /docs HTTP/2" 200 45'])
        self.assertEqual(report["status_counts"], {"408": 1, "200": 1})
        self.assertEqual(report["top_clients"], {"192.0.2.1": 2})
        self.assertEqual(report["top_pages"], {"/docs": 1})
        self.assertEqual(report["skipped_lines"], 1)


class Endpoint(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/slow":
            time.sleep(0.3)
            return
        if self.path == "/caf%C3%A9?q=%C3%A9&next=%2F":
            self.send_response(200)
        else:
            self.send_response(int(self.path[1:]))
        self.end_headers()


class Health(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        server = ThreadingHTTPServer(("127.0.0.1", 0), Endpoint)
        cls.url = f"http://127.0.0.1:{server.server_port}"
        Thread(target=server.serve_forever, daemon=True).start()
        cls.addClassCleanup(server.server_close)
        cls.addClassCleanup(server.shutdown)

    def test_status(self):
        for status in (200, 204, 301, 404, 503):
            with self.subTest(status=status):
                self.assertEqual(check(f"{self.url}/{status}"),
                                 (status < 300, f"HTTP {status}"))

    def test_timeout(self):
        self.assertFalse(check(self.url + "/slow", timeout=0.05)[0])

    def test_utf8_and_existing_escapes(self):
        self.assertTrue(check(self.url + "/caf\u00e9?q=\u00e9&next=%2F")[0])

    def test_invalid_url(self):
        with self.assertRaises(ValueError):
            check("file:///etc/hosts")
