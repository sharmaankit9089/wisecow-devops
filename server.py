"""Concurrent HTTP transport for the Wisecow shell renderer."""
import html
import os
import ssl
import subprocess
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit


class Handler(BaseHTTPRequestHandler):
    timeout = 5

    def do_GET(self):
        path = urlsplit(self.path).path
        if path == "/healthz":
            body = b"ok\n"
        elif path == "/":
            try:
                cow = subprocess.check_output(
                    ["./wisecow.sh", "--render"], timeout=4
                ).decode(errors="replace")
            except subprocess.SubprocessError:
                self.send_error(503)
                return
            body = f"<pre>{html.escape(cow)}</pre>\n".encode()
        else:
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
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
