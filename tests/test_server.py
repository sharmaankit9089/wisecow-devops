"""Exercise the real HTTP handler, TLS reload and graceful shutdown."""
from contextlib import redirect_stderr
import http.client
import io
from pathlib import Path
import ssl
import subprocess
import tempfile
from threading import Event, Thread, Timer
import unittest
from unittest.mock import patch

from server import Handler, Server
from scripts.health_check import check
from scripts.log_analyzer import analyze


class WebTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = Server(("127.0.0.1", 0), Handler)
        Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.addClassCleanup(cls.server.server_close)
        cls.addClassCleanup(cls.server.shutdown)

    def request(self, path, method="GET"):
        client = http.client.HTTPConnection(*self.server.server_address, timeout=3)
        try:
            client.request(method, path)
            response = client.getresponse()
            return response.status, response.read()
        finally:
            client.close()

    @patch("server.subprocess.check_output", return_value=b"<cow> & friends")
    def test_html_escaping(self, render):
        self.assertEqual(self.request("/?test=1"),
                         (200, b"<pre>&lt;cow&gt; &amp; friends</pre>\n"))
        render.assert_called_once_with(["./wisecow.sh", "--render"], timeout=4)

    @patch("server.subprocess.check_output", return_value=b"^__^")
    def test_probe_content_and_analyze_real_access_logs(self, _render):
        url = f"http://127.0.0.1:{self.server.server_port}/"
        with redirect_stderr(io.StringIO()) as log:
            self.assertTrue(check(url + "?view=private", expect="^__^")[0])
            self.assertEqual(check(url + "healthz", expect="^__^"),
                             (False, "HTTP 200, expected text missing"))
            self.assertFalse(check(url + "missing")[0])
        self.assertNotIn("private", log.getvalue())
        report = analyze(log.getvalue().splitlines())
        self.assertEqual(report["status_counts"], {"200": 2, "404": 1})
        self.assertEqual(report["top_missing_pages"], {"/missing": 1})

    @patch("server.subprocess.check_output")
    def test_routes_skip_renderer(self, render):
        self.assertEqual(self.request("/healthz"), (200, b"ok\n"))
        self.assertEqual(self.request("/healthz", "HEAD"), (200, b""))
        self.assertEqual(self.request("/unknown")[0], 404)
        render.assert_not_called()

    @patch("server.subprocess.check_output")
    def test_failure_then_recovery(self, render):
        render.side_effect = [FileNotFoundError(), subprocess.TimeoutExpired("cow", 4),
                              subprocess.CalledProcessError(1, "cow"), b"", b"cow"]
        for _ in range(4):
            self.assertEqual(self.request("/")[0], 503)
        self.assertEqual(self.request("/")[0], 200)

    @patch("server.render_slots")
    def test_busy_renderer_keeps_liveness(self, slots):
        slots.acquire.return_value = False
        self.assertEqual(self.request("/")[0], 503)
        self.assertEqual(self.request("/healthz")[0], 200)
        slots.release.assert_not_called()

    @patch("server._load_tls_context", side_effect=["ctx1", "ctx2", ssl.SSLError("bad")])
    def test_tls_reload_and_fallback(self, loader):
        with tempfile.TemporaryDirectory() as folder:
            crt = Path(folder) / "tls.crt"
            key = Path(folder) / "tls.key"
            crt.write_text("v1")
            key.write_text("k1")
            with Server(("127.0.0.1", 0), Handler, tls_dir=folder) as server:
                self.assertEqual(server.context, "ctx1")
                self.assertEqual(server._refresh_tls(), "ctx1")
                self.assertEqual(loader.call_count, 1)
                crt.write_text("v2-updated")
                self.assertEqual(server._refresh_tls(), "ctx2")
                crt.write_text("v3-broken-write")
                self.assertEqual(server._refresh_tls(), "ctx2")

    def test_graceful_shutdown_drains_active_request(self):
        started, release = Event(), Event()
        result = {}

        def slow_render(*_args, **_kwargs):
            started.set()
            release.wait(timeout=3)
            return b"drained"

        with patch("server.subprocess.check_output", side_effect=slow_render):
            server = Server(("127.0.0.1", 0), Handler)
            serve_thread = Thread(target=server.serve_forever, daemon=True)
            serve_thread.start()

            def client_call():
                conn = http.client.HTTPConnection(*server.server_address, timeout=3)
                try:
                    conn.request("GET", "/")
                    resp = conn.getresponse()
                    result["response"] = (resp.status, resp.read())
                finally:
                    conn.close()

            client_thread = Thread(target=client_call)
            client_thread.start()
            self.assertTrue(started.wait(timeout=2))
            stop_thread = Thread(target=server.shutdown)
            stop_thread.start()
            stop_thread.join(timeout=2)
            Timer(0.1, release.set).start()
            server.server_close()
            client_thread.join(timeout=2)
            serve_thread.join(timeout=2)
        self.assertEqual(result["response"], (200, b"<pre>drained</pre>\n"))
