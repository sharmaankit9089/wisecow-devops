"""Concurrent HTTP transport for the Wisecow shell renderer."""
import html
import os
import ssl
import subprocess
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import BoundedSemaphore


# Leave capacity for health checks when the renderer is saturated.
render_slots = BoundedSemaphore(4)


class Handler(BaseHTTPRequestHandler):
    timeout = 5

    def handle(self):
        try:
            super().handle()
        except (ssl.SSLError, ConnectionResetError, BrokenPipeError) as exc:
            # TLS negotiation runs in this worker. A client can reject the cert.
            self.log_error("Connection closed: %s", exc)

    def log_request(self, code="-", size="-"):
        # Keep normal access logs useful for the analyzer without storing queries.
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


class Server(ThreadingHTTPServer):
    context = None

    def get_request(self):
        sock, address = super().get_request()
        if self.context:
            sock = self.context.wrap_socket(
                sock, server_side=True, do_handshake_on_connect=False
            )
        return sock, address


if __name__ == "__main__":
    with Server(("0.0.0.0", 4499), Handler) as server:
        if directory := os.getenv("TLS_DIR"):
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.minimum_version = ssl.TLSVersion.TLSv1_2
            context.load_cert_chain(f"{directory}/tls.crt", f"{directory}/tls.key")
            server.context = context
        server.serve_forever()
