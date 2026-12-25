import gzip
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from threading import Thread
import unittest

from tests.test_tools import Endpoint


def cli(script, *args, input_text=None):
    return subprocess.run([sys.executable, f"scripts/{script}.py", *args],
                          input=input_text, capture_output=True, text=True, timeout=15)


class ToolTests(unittest.TestCase):
    def test_gzip_multiple_files_stdin_and_text_output(self):
        sample = Path("examples/access.log").read_text()
        extra = sample.splitlines()[0].replace(" 200 ", " 503 ") + "\n"
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "example.log.GZ"
            with gzip.open(path, "wt") as log:
                log.write(sample)
            result = cli("log_analyzer", str(path), "-", input_text=extra)
            text_result = cli("log_analyzer", "--format", "text", str(path))
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report["top_missing_pages"], {"/missing": 1})
        self.assertEqual(report["errors_5xx"], 1)
        self.assertEqual(report["server_error_percent"], 25.0)
        self.assertEqual(text_result.returncode, 0, text_result.stderr)
        self.assertIn("404 errors: 1", text_result.stdout)
        self.assertIn("Top missing pages: /missing=1", text_result.stdout)

    def test_bad_gzip(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "broken.gz"
            path.write_bytes(b"invalid gzip")
            result = cli("log_analyzer", str(path))
        self.assertEqual(result.returncode, 2)
        self.assertNotIn("Traceback", result.stderr)

    def test_invalid_arguments(self):
        for url in ("http://bad host/", "http://localhost:99999",
                    "http://localhost:0", "http://user:pass@localhost/"):
            with self.subTest(url=url):
                result = cli("health_check", url)
                self.assertEqual(result.returncode, 2)
                self.assertNotIn("Traceback", result.stderr)

    def test_mixed_availability_and_log_file(self):
        class Alternating(Endpoint):
            codes = iter((200, 503))

            def do_GET(self):
                self.send_response(next(self.codes))
                self.end_headers()

        with tempfile.TemporaryDirectory() as folder:
            log_path = Path(folder) / "health.log"
            with ThreadingHTTPServer(("127.0.0.1", 0), Alternating) as server:
                Thread(target=server.serve_forever, daemon=True).start()
                try:
                    result = cli("health_check", f"http://127.0.0.1:{server.server_port}",
                                 "--count", "2", "--interval", "0",
                                 "--log", str(log_path), "--json")
                finally:
                    server.shutdown()
            logged = log_path.read_text(encoding="utf-8")
        self.assertEqual(result.returncode, 1, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report["availability_percent"], 50)
        self.assertEqual([s["status"] for s in report["samples"]], ["UP", "DOWN"])
        self.assertIn("UP | HTTP 200", logged)
        self.assertIn("DOWN | HTTP 503", logged)
