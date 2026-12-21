"""Verify the real HTTP preview entry, independently of Vite's fallback."""

from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

import httpx
import pytest

from benchmarks.browser_gateway import browser_gateway

SHELL = b"<!doctype html><title>Workshop test shell</title>"
HTML = {"Accept": "text/html, application/xhtml+xml;q=0.9"}


@contextmanager
def _api_stub():
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_GET(self):
            body = b'{"code":0}' if self.path == "/api/access" else b'{"code":404}'
            self.send_response(200 if self.path == "/api/access" else 404)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}"
        finally:
            server.shutdown()
            thread.join(timeout=5)


@pytest.fixture(scope="module")
def portal(tmp_path_factory):
    dist = tmp_path_factory.mktemp("portal")
    (dist / "index.html").write_bytes(SHELL)
    (dist / "workshop-demo.html").write_bytes(b"<title>Offline demo</title>")
    (dist / "assets").mkdir()
    (dist / "assets" / "app.js").write_bytes(b"export {}")
    with _api_stub() as api, browser_gateway(api, dist, {}) as url:
        with httpx.Client(base_url=url, trust_env=False) as client:
            yield client


@pytest.mark.parametrize(
    "path",
    [
        "/",
        "/generate/image?lang=zh-TW",
        "/generate/text",
        "/tasks/",
        "/tasks/job_01-2",
        "/models",
        "/models/assemblies",
        "/library",
        "/library/upload",
        "/editor/new?model=a-12",
        "/editor/assemblies/a-12",
        "/editor/models/m_12",
        "/registration",
        "/legacy",
    ],
)
def test_valid_page_returns_same_app_document(portal, path):
    response = portal.get(path, headers=HTML)
    assert response.status_code == 200
    assert response.content == SHELL
    assert response.headers["Content-Type"].startswith("text/html")


def test_unknown_client_route_preserves_http_not_found(portal):
    response = portal.get("/not-a-workshop-page", headers=HTML)
    assert response.status_code == 404
    assert response.content == SHELL
    assert response.headers["Vary"] == "Accept"
    assert response.headers["Cache-Control"] == "no-store"
    head = portal.head("/editor/assemblies/a-12", headers=HTML)
    assert head.status_code == 200
    assert head.content == b""
    assert int(head.headers["Content-Length"]) == len(SHELL)


def test_fallback_never_replaces_api_files_or_non_navigation(portal):
    assert portal.get("/api/access", headers=HTML).json() == {"code": 0}
    unknown_api = portal.get("/api/no-such", headers=HTML)
    assert unknown_api.status_code == 404
    assert unknown_api.json() == {"code": 404}
    assert portal.get("/assets/app.js").content == b"export {}"
    assert portal.get("/workshop-demo.html").content == b"<title>Offline demo</title>"
    for path in ("/api", "/assets/absent", "/missing.js"):
        response = portal.get(path, headers=HTML)
        assert response.status_code == 404
        assert response.content == b""
    for accept in ("application/json", "*/*", "text/html;q=0"):
        response = portal.get("/tasks", headers={"Accept": accept})
        assert response.status_code == 404
        assert response.content == b""
    response = portal.post("/tasks", headers=HTML)
    assert response.status_code == 404
    assert response.content == b""
