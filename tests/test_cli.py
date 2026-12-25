import gzip
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from tests.test_tools import Endpoint
from http.server import ThreadingHTTPServer
from threading import Thread


def cli(script, *args):
    return subprocess.run([sys.executable, f"scripts/{script}.py", *args],
                          capture_output=True, text=True, timeout=15)


class ToolTests(unittest.TestCase):
    def test_gzip_and_error_rates(self):
        sample = Path("examples/access.log").read_text()
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "example.log.gz"
            with gzip.open(path, "wt") as log:
                log.write(sample)
                log.write(sample.splitlines()[0].replace(" 200 ", " 503 "))
            result = cli("log_analyzer", path)
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report["top_missing_pages"], {"/missing": 1})
        self.assertEqual(report["errors_5xx"], 1)
        self.assertEqual(report["server_error_percent"], 25)

    def test_bad_gzip(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "broken.gz"
            path.write_bytes(b"invalid gzip")
            result = cli("log_analyzer", path)
        self.assertEqual(result.returncode, 2)
        self.assertNotIn("Traceback", result.stderr)

    def test_invalid_arguments(self):
        for url in ("http://bad host/", "http://localhost:99999",
                    "http://localhost:0", "http://user:pass@localhost/"):
            with self.subTest(url=url):
                result = cli("health_check", url)
                self.assertEqual(result.returncode, 2)
                self.assertNotIn("Traceback", result.stderr)

    def test_mixed_availability(self):
        class Alternating(Endpoint):
            codes = iter((200, 503))

            def do_GET(self):
                self.send_response(next(self.codes))
                self.end_headers()

        with ThreadingHTTPServer(("127.0.0.1", 0), Alternating) as server:
            Thread(target=server.serve_forever, daemon=True).start()
            try:
                result = cli("health_check", f"http://127.0.0.1:{server.server_port}",
                             "--count", "2", "--interval", "0", "--json")
            finally:
                server.shutdown()
        self.assertEqual(result.returncode, 1, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report["availability_percent"], 50)
        self.assertEqual([s["status"] for s in report["samples"]], ["UP", "DOWN"])
