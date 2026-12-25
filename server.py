"""Concurrent HTTP/HTTPS transport for the Wisecow shell renderer."""
import html
import os
import signal
import ssl
import subprocess
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import BoundedSemaphore, Lock, Thread


# Leave capacity for health checks when the renderer is saturated.
render_slots = BoundedSemaphore(4)


class Handler(BaseHTTPRequestHandler):
    timeout = 5

    def handle(self):
        try:
            super().handle()
        except (ssl.SSLError, ConnectionResetError, BrokenPipeError) as exc:
            # TLS negotiation runs in this worker; clients may reject the cert.
            self.log_error("Connection closed: %s", exc)

    def log_request(self, code="-", size="-"):
        # Omit query strings from normal access logs.
        path = getattr(self, "path", "-").partition("?")[0]
        self.log_message('"%s %s %s" %s %s', self.command or "-", path,
                         self.request_version, code, size)

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        path = self.path.partition("?")[0]
        if path == "/healthz":
            body = b"ok\n"
            content_type = "text/plain"
        elif path == "/":
            if not render_slots.acquire(blocking=False):
                self.send_error(503, "Renderer busy")
                return
            try:
                cow = subprocess.check_output(
                    ["./wisecow.sh", "--render"], timeout=4
                ).decode(errors="replace")
            except (OSError, subprocess.SubprocessError) as exc:
                self.log_error("Render failed: %s", exc)
                self.send_error(503)
                return
            finally:
                render_slots.release()
            if not cow.strip():
                self.send_error(503, "Empty renderer output")
                return
            body = f"<pre>{html.escape(cow)}</pre>\n".encode()
            content_type = "text/html"
        else:
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Type", f"{content_type}; charset=utf-8")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)


def _load_tls_context(cert_path, key_path):
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(cert_path, key_path)
    return context


class Server(ThreadingHTTPServer):
    daemon_threads = False

    def __init__(self, server_address, handler_class, tls_dir=None):
        self.tls_dir = tls_dir
        self._tls_lock = Lock()
        self._tls_stamp = None
        self.context = None
        if tls_dir:
            self._refresh_tls(initial=True)
        super().__init__(server_address, handler_class)

    def _refresh_tls(self, initial=False):
        cert_path = os.path.join(self.tls_dir, "tls.crt")
        key_path = os.path.join(self.tls_dir, "tls.key")
        try:
            cert_stat = os.stat(cert_path)
            key_stat = os.stat(key_path)
            stamp = (
                cert_stat.st_ino, cert_stat.st_mtime_ns, cert_stat.st_size,
                key_stat.st_ino, key_stat.st_mtime_ns, key_stat.st_size,
            )
            with self._tls_lock:
                if stamp == self._tls_stamp:
                    return self.context
                self.context = _load_tls_context(cert_path, key_path)
                self._tls_stamp = stamp
                return self.context
        except (OSError, ssl.SSLError):
            if initial:
                raise
            # Keep serving the last valid context during an in-flight Secret swap.
            return self.context

    def get_request(self):
        sock, address = super().get_request()
        if self.tls_dir:
            context = self._refresh_tls()
            sock = context.wrap_socket(
                sock, server_side=True, do_handshake_on_connect=False
            )
        return sock, address


def main():
    with Server(("0.0.0.0", 4499), Handler, tls_dir=os.getenv("TLS_DIR")) as server:
        # Stop accepting new connections from a helper thread so active requests drain.
        signal.signal(
            signal.SIGTERM,
            lambda _signum, _frame: Thread(target=server.shutdown, daemon=True).start(),
        )
        server.serve_forever()


if __name__ == "__main__":
    main()
