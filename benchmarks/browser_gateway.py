"""Test-only same-origin gateway: static UI plus fixed, server-side fixture identity."""

from __future__ import annotations

from contextlib import contextmanager, suppress
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from mimetypes import guess_type
from pathlib import Path
from re import compile as compile_pattern
from threading import Thread
from urllib.parse import urlsplit

import httpx

MAX_REQUEST_BYTES = 33 * 1024 * 1024

# Mirrors the standalone frontend route table. Keep these in sync with its
# production static host and the HTTP matrix in tests/test_browser_gateway.py.
PAGES = (
    "/",
    "/generate/image",
    "/generate/text",
    "/tasks",
    "/models",
    "/models/assemblies",
    "/library",
    "/library/upload",
    "/editor/new",
    "/registration",
    "/legacy",
)
DETAIL_PAGE = compile_pattern(r"/(?:tasks|editor/(?:assemblies|models))/[A-Za-z0-9_-]{1,128}")


def _accepts_html(accept: str) -> bool:
    for entry in accept.split(","):
        media, *params = entry.lower().split(";")
        if media.strip() != "text/html":
            continue
        quality = next((p.strip()[2:] for p in params if p.strip().startswith("q=")), "1")
        try:
            if 0 < float(quality) <= 1:
                return True
        except ValueError:
            continue
    return False


def _document_status(path: str, accept: str) -> int | None:
    if not _accepts_html(accept):
        return None
    parts = path.strip("/").split("/")
    if parts[0] in {"assets", "api"} or any("." in part for part in parts):
        return None
    canonical = path.removesuffix("/") or "/"
    return 200 if canonical in PAGES or DETAIL_PAGE.fullmatch(canonical) else 404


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
                if self.command != "HEAD":
                    with suppress(
                        ConnectionAbortedError, ConnectionResetError, BrokenPipeError
                    ):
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

            def do_HEAD(self):
                self.do_GET()

            def do_GET(self):
                path = urlsplit(self.path).path
                if path.startswith("/api/"):
                    self.proxy()
                    return
                target = (root / (path.lstrip("/") or "index.html")).resolve()
                if not target.is_relative_to(root):
                    self.respond(404, b"", {})
                    return
                status = 200
                headers = {"X-Content-Type-Options": "nosniff"}
                if not target.is_file():
                    status = _document_status(path, self.headers.get("Accept", ""))
                    if status is None:
                        self.respond(404, b"", {"Vary": "Accept"})
                        return
                    target = root / "index.html"
                    headers["Vary"] = "Accept"
                    headers["Cache-Control"] = "no-store"
                headers["Content-Type"] = (
                    guess_type(target.name)[0] or "application/octet-stream"
                )
                self.respond(
                    status,
                    target.read_bytes(),
                    headers,
                )

        with ThreadingHTTPServer(("127.0.0.1", port), Handler) as server:
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                yield f"http://127.0.0.1:{server.server_port}"
            finally:
                server.shutdown()
                thread.join(timeout=5)
