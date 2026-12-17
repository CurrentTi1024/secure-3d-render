"""Test-only same-origin gateway: static UI plus fixed, server-side fixture identity."""

from __future__ import annotations

from contextlib import contextmanager, suppress
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from mimetypes import guess_type
from pathlib import Path
from threading import Thread
from urllib.parse import urlsplit

import httpx

MAX_REQUEST_BYTES = 33 * 1024 * 1024


@contextmanager
def browser_gateway(api_url: str, static_dir: Path, fixture_headers: dict, *, port: int = 0):
    root = static_dir.resolve(strict=True)
    if not (root / "index.html").is_file():
        raise RuntimeError("Build the frontend before running browser acceptance.")
    if urlsplit(api_url).hostname != "127.0.0.1":
        raise ValueError("The test API must listen on loopback.")

    with httpx.Client(base_url=api_url, timeout=60, trust_env=False) as client:

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def respond(self, code, body, headers):
                self.send_response(code)
                self.send_header("Content-Length", str(len(body)))
                for key, value in headers.items():
                    self.send_header(key, value)
                self.end_headers()
                with suppress(ConnectionAbortedError, ConnectionResetError, BrokenPipeError):
                    self.wfile.write(body)

            def proxy(self):
                path = urlsplit(self.path)
                if not path.path.startswith("/api/"):
                    self.respond(404, b"", {})
                    return
                size = self.headers.get("Content-Length", "0")
                if not size.isascii() or not size.isdecimal() or int(size) > MAX_REQUEST_BYTES:
                    self.respond(413, b"", {})
                    return
                headers = dict(fixture_headers)
                for key in ("Content-Type", "X-Workshop"):
                    if key in self.headers:
                        headers[key] = self.headers[key]
                route = path.path + (("?" + path.query) if path.query else "")
                response = client.request(
                    self.command, route, headers=headers, content=self.rfile.read(int(size))
                )
                public = {
                    k: response.headers[k]
                    for k in (
                        "Content-Type",
                        "Cache-Control",
                        "X-Content-Type-Options",
                        "Retry-After",
                    )
                    if k in response.headers
                }
                self.respond(response.status_code, response.content, public)

            def do_POST(self):
                self.proxy()

            def do_GET(self):
                path = urlsplit(self.path).path
                if path.startswith("/api/"):
                    self.proxy()
                    return
                target = (root / (path.lstrip("/") or "index.html")).resolve()
                if not target.is_relative_to(root) or not target.is_file():
                    self.respond(404, b"", {})
                    return
                self.respond(
                    200,
                    target.read_bytes(),
                    {
                        "Content-Type": guess_type(target.name)[0]
                        or "application/octet-stream",
                        "X-Content-Type-Options": "nosniff",
                    },
                )

        with ThreadingHTTPServer(("127.0.0.1", port), Handler) as server:
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                yield f"http://127.0.0.1:{server.server_port}"
            finally:
                server.shutdown()
                thread.join(timeout=5)
