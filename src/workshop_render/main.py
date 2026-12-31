"""Internal-only stateless render endpoint. Run a single event loop per worker."""

import asyncio
import json
import logging
import os
import re
import threading
from contextvars import ContextVar
from time import perf_counter
from traceback import extract_tb

from fastapi import FastAPI, HTTPException, Request
from python_multipart.exceptions import MultipartParseError
from python_multipart.multipart import parse_options_header
from starlette.datastructures import UploadFile
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.formparsers import MultiPartException, MultiPartParser
from starlette.requests import ClientDisconnect
from starlette.responses import JSONResponse, Response

from . import renderer, surface_edit
from .errors import InvalidInput, NoSurface
from .geometry import urdf
from .geometry.glb import GLB_SAFE_DIAGNOSTICS, MAX_BYTES, require
from .geometry.preview_compat import GLB_COMPAT_DIAGNOSTICS, GLBCompatibilityUnavailable
from .ingress_integrity import AssetIntegrityError, body_diagnostic, read_asset
from .internal_auth import configured_api_key, key_matches
from .protocol import MAX_SCENE_INSTANCES, PREVIEW_ACTIONS, alias, validate_options
from .runtime import lifespan
from .scene import compute
from .scheduling import PinnedWorker
from .strict_json import strict_loads

API_KEY = configured_api_key()
RENDER_ACTION_PREFIX = "/api/render/v1/"


class BoundedEgress:
    """Retain a bounded request/response permit until the ASGI send finishes."""

    def __init__(self, app):
        self.app = app
        capacity = int(os.getenv("WORKER_MAX_EGRESS", "2"))
        self.timeout = float(os.getenv("WORKER_EGRESS_TIMEOUT", "30"))
        if not 1 <= capacity <= 16 or not 0 < self.timeout <= 90:
            raise RuntimeError("Invalid render egress limits")
        self.capacity = threading.BoundedSemaphore(capacity)

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or not scope["path"].startswith(RENDER_ACTION_PREFIX):
            return await self.app(scope, receive, send)
        if not self.capacity.acquire(blocking=False):
            response = business(503, "Render worker busy", status_code=503,
                                headers={"Retry-After": "1", "Cache-Control": "private, no-store",
                                         "X-Content-Type-Options": "nosniff"})
            return await response(scope, receive, send)
        try:
            deadline = None

            async def bounded_send(message):
                nonlocal deadline
                loop = asyncio.get_running_loop()
                if deadline is None:
                    deadline = loop.time() + self.timeout
                async with asyncio.timeout_at(deadline):
                    await send(message)

            await self.app(scope, receive, bounded_send)
        finally:
            self.capacity.release()


_action_tag = ContextVar("render_action", default="unknown")

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)


@app.middleware("http")
async def no_store(request: Request, call_next):
    started = perf_counter()
    path = request.url.path
    prefix = RENDER_ACTION_PREFIX
    if path.startswith(prefix):
        action = path[len(prefix):]
        action = action if action in ACTIONS else "unknown"
    else:
        action = {
            "/health": "health",
            "/health/live": "health-live",
            "/health/ready": "health-ready",
        }.get(path, "unknown")
    token = _action_tag.set(action)
    try:
        response = await call_next(request)
        logging.getLogger("workshop_render.http").info(
            "action=%s status=%s duration_ms=%.1f",
            action, response.status_code, (perf_counter() - started) * 1000,
        )
        response.headers["Cache-Control"] = "private, no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response
    finally:
        _action_tag.reset(token)



app.add_middleware(BoundedEgress)


@app.get("/health/live")
async def liveness():
    # Never enqueue native work or read dependencies for liveness. A native
    # request that has exceeded the independent stall deadline is irrecoverable
    # by the event loop alone; fail liveness so K8s can restart the process.
    if getattr(app.state, "worker", _test_worker).stalled:
        return business(503, "Render native worker stalled", status_code=503)
    return business(data={"alive": True})


@app.get("/health")
@app.get("/health/ready")
async def health():
    backend = getattr(app.state, "backend", None)
    if backend is None or not getattr(app.state, "worker", _test_worker).ready:
        return business(503, "Render worker not ready", status_code=503)
    return business(data={"ready": True, "backend": backend})


MAX_SCENE_BYTES = 64 * 1024**2
JSON_RESPONSE_LIMITS = {
    "frame": 12 * 1024**2, **dict.fromkeys(PREVIEW_ACTIONS, 8 * 1024**2),
    "inspect": 43 * 1024**2, "rig": 8 * 1024**2,
    "lod-build": 34 * 1024**2,
    "surface-cut-preview": 5 * 1024**2, "surface-cut-capability": 4096,
    "surface-cut-source": 5 * 1024**2,
}
BINARY_ACTIONS = frozenset({"resize", "export", "urdf", "demo", "surface-cut-derive"})
MAX_REQUEST_BYTES = 68 * 1024**2
MAX_JSON_BYTES = 8 * 1024
OPTIONS_BYTES = 256 * 1024

ACTIONS = frozenset({"inspect", "resize", "frame", "export", "demo", "urdf", "rig", "lod-build"}) | PREVIEW_ACTIONS | surface_edit.ACTIONS
_test_worker = PinnedWorker()


class StrictMultipart(MultiPartParser):
    def on_part_end(self):
        part = self._current_part
        if part.file is None:
            self.items.append((part.field_name, part.data.decode("utf-8", "strict")))
        else:
            super().on_part_end()

    def on_headers_finished(self):
        headers = {}
        for name, value in self._current_part.item_headers:
            if name in {b"content-disposition", b"content-type", b"content-transfer-encoding"}:
                if name in headers:
                    raise MultiPartException("Duplicate multipart header")
                headers[name] = value
        if b"content-transfer-encoding" in headers:
            raise MultiPartException("Unsupported multipart transfer encoding")
        disposition = headers.get(b"content-disposition", b"")
        parameters = re.findall(rb';\s*([A-Za-z0-9_-]+)\s*=\s*(?:"(?:[^"\\]|\\.)*"|[^;]*)',
                                disposition)
        names = [name.lower() for name in parameters]
        if names.count(b"name") != 1 or len(names) != len(set(names)):
            raise MultiPartException("Invalid multipart disposition")
        if b"content-type" in headers:
            _, params = parse_options_header(headers[b"content-type"])
            if params.get(b"charset", b"utf-8").lower() != b"utf-8":
                raise MultiPartException("Unsupported multipart charset")
        super().on_headers_finished()

    def on_end(self):
        self.ended = True
        super().on_end()

    async def parse(self):
        self.ended = False
        media, params = parse_options_header(self.headers["content-type"])
        boundary = params.get(b"boundary", b"")
        if (media.lower() != b"multipart/form-data" or not 1 <= len(boundary) <= 70
                or any(c < 33 or c > 126 for c in boundary)
                or params.get(b"charset", b"utf-8").lower() != b"utf-8"):
            raise MultiPartException("Invalid multipart boundary or charset")
        marker = b"\r\n--" + boundary + b"--"
        source = self.stream
        async def verify_end():
            tail = b""
            closed = False
            async for chunk in source:
                if closed:
                    tail += chunk
                else:
                    candidate = tail + chunk
                    i = candidate.find(marker)
                    if i >= 0:
                        closed = True
                        tail = candidate[i + len(marker):]
                    else:
                        tail = candidate[-(len(marker) - 1):]
                if closed and (len(tail) > 2 or not b"\r\n".startswith(tail)):
                    raise MultiPartException("Unexpected multipart trailing bytes")
                yield chunk
            if not closed or tail not in (b"", b"\r\n"):
                raise MultiPartException("Incomplete multipart body")
        self.stream = verify_end()
        form = await super().parse()
        if not self.ended:
            await form.close()
            raise MultiPartException("Incomplete multipart body")
        return form


class BodyLimitExceeded(Exception):
    """The body violates its declared bounded byte count."""


def bounded_request(request, declared, action):
    received = 0
    diagnostic = body_diagnostic(request.headers, action, declared)

    async def receive():
        nonlocal received
        message = await request.receive()
        if message["type"] == "http.request":
            chunk = message.get("body", b"")
            received += len(chunk)
            if received > declared:
                raise BodyLimitExceeded
            if diagnostic is not None:
                diagnostic.update(chunk)
            if not message.get("more_body", False):
                if received != declared:
                    raise BodyLimitExceeded
                if diagnostic is not None:
                    diagnostic.finish(received)
        return message

    return Request(request.scope, receive=receive)


async def parse_payload(request, action):
    if action == "demo":
        require(request.headers.get("content-type", "").split(";")[0].strip().lower()
                == "application/json", "Expected application/json")
        opts = strict_loads(await request.body())
        require(isinstance(opts, dict) and set(opts) == {"name"})
        return opts, {}
    require(request.headers.get("content-type", "").split(";")[0].strip().lower()
            == "multipart/form-data", "Expected multipart/form-data")
    parser = StrictMultipart(request.headers, request.stream(), max_files=MAX_SCENE_INSTANCES,
                             max_fields=1, max_part_size=OPTIONS_BYTES)
    form = await parser.parse()
    try:
        if action in {"urdf", "rig"}:
            require(len(form.multi_items()) == 1 and isinstance(form.get("file"), UploadFile))
            file = form["file"]
            require(file.size and file.size <= MAX_BYTES)
            data = await read_asset(
                file, max_bytes=MAX_BYTES, action=action, part_index=0,
                request_headers=request.headers,
            )
            return {}, {"file": data}
        options = form.getlist("options")
        require(len(options) == 1 and isinstance(options[0], str), "Expected JSON options")
        opts = strict_loads(options[0])
        if action in surface_edit.ACTIONS:
            surface_edit.validate(opts, action)
            require(len(form.multi_items()) == 2 and isinstance(form.get("file"), UploadFile),
                    "Expected exactly one GLB file")
            data = await read_asset(
                form["file"], max_bytes=MAX_BYTES, action=action, part_index=0,
                request_headers=request.headers,
            )
            return opts, {"file": data}
        validate_options(opts, action, renderer.ANGLES)
        files = {}
        aggregate = 0
        for name, file in form.multi_items():
            if name == "options":
                continue
            require(
                alias(name) and name not in files and isinstance(file, UploadFile)
                and file.size and 0 < file.size <= MAX_BYTES
            )
            require(aggregate + file.size <= MAX_SCENE_BYTES, "Scene payload exceeds 64 MiB")
            data = await read_asset(
                file, max_bytes=MAX_BYTES, action=action, part_index=len(files),
                request_headers=request.headers,
            )
            aggregate += len(data)
            require(aggregate <= MAX_SCENE_BYTES, "Scene payload exceeds 64 MiB")
            files[name] = data
        require(files)
        if action == "lod-build":
            require(set(files) == {"asset"}, "Expected exactly one GLB file")
        if action in PREVIEW_ACTIONS or action in {"frame", "export"}:
            require(set(files) == {node["asset"] for node in opts["nodes"]},
                    "Uploaded assets differ from scene asset references")
        return opts, files
    finally:
        await form.close()


def business(code=0, message="OK", data=None, *, status_code=200, headers=None):
    response = JSONResponse(
        {"code": code, "message": message, "data": data},
        status_code=status_code,
        headers=headers,
    )
    logging.getLogger("workshop_render.http").info(
        "render_response action=%s transport=%s business_code=%s bytes=%s",
        _action_tag.get(), status_code, code, len(response.body),
    )
    return response


@app.exception_handler(StarletteHTTPException)
async def transport_error(_request, exc):
    messages = {
        401: "Authentication required",
        404: "Render route not found",
        405: "Method not allowed",
    }
    return business(
        exc.status_code, messages.get(exc.status_code, "Render request rejected"),
        status_code=exc.status_code, headers=exc.headers,
    )


@app.post(RENDER_ACTION_PREFIX + "{action}")
async def run(action: str, request: Request):
    if not key_matches(request.headers.getlist("x-api-key"), API_KEY):
        raise HTTPException(401)
    if action not in ACTIONS or (
        action == "demo" and os.getenv("LOCAL_DEMO") != "1"
    ) or (action in surface_edit.ACTIONS and not surface_edit.enabled()):
        raise HTTPException(404)
    if (request.scope.get("query_string") or len(request.headers.getlist("content-type")) != 1
            or len(request.headers.getlist("content-encoding")) > 1):
        return business(400, "Invalid render request metadata", status_code=400)
    lengths = request.headers.getlist("content-length")
    length = lengths[0] if len(lengths) == 1 else ""
    limit = (MAX_JSON_BYTES if action == "demo" else
             MAX_BYTES + 32 * 1024 if action in surface_edit.ACTIONS or action == "lod-build" else MAX_REQUEST_BYTES)
    if not (
        length.isascii() and length.isdigit() and len(length) <= 9
        and 0 < int(length) <= limit
        and not request.headers.getlist("transfer-encoding")
        and request.headers.get("content-encoding", "identity").lower() == "identity"
    ):
        return business(
            413, "Render request is too large or missing Content-Length", status_code=413,
        )
    worker = getattr(app.state, "worker", _test_worker)
    with worker.slot(preview=action in PREVIEW_ACTIONS or action in {"surface-cut-preview","surface-cut-source"}) as slot:
        if not slot.acquired:
            return business(
                503, "Render worker busy", status_code=503, headers={"Retry-After": "1"},
            )
        try:
            # Cap actual streamed bytes as well as the declared size. No body is
            # consumed before authentication and admission. Disconnected/slow
            # clients cannot keep a pre-compute permit indefinitely.
            bounded = bounded_request(request, int(length), action)
            async with asyncio.timeout(30):
                opts, payloads = await parse_payload(bounded, action)
            try:
                async with asyncio.timeout(worker.compute_timeout):
                    operation = surface_edit.compute_private if action in surface_edit.ACTIONS else compute
                    result = await slot.run(operation, action, opts, payloads)
            except TimeoutError:
                return business(503, "Render compute timed out", status_code=503)
            if action in BINARY_ACTIONS:
                if (
                    isinstance(result, Response)
                    and result.media_type == "model/gltf-binary"
                    and 0 < len(result.body) <= MAX_BYTES
                ):
                    return result
            elif isinstance(result, dict):
                response = business(data=result)
                if len(response.body) <= JSON_RESPONSE_LIMITS[action]:
                    return response
            # A malformed internal result is an infrastructure error, never a
            # successful business response or an unrestricted geometry payload.
            return business(503, "Invalid or oversized render response", status_code=503)
        except AssetIntegrityError:
            return business(
                503, "Asset transfer integrity check failed", status_code=503,
                headers={"Retry-After": "1", "X-Render-Reject-Reason": "asset-integrity"},
            )
        except BodyLimitExceeded:
            return business(413, "Render request body exceeds its declared limit", status_code=413)
        except TimeoutError:
            return business(408, "Render request body timed out", status_code=408)
        except ClientDisconnect:
            return business(400, "Render request disconnected", status_code=400)
        except StarletteHTTPException as exc:
            # Starlette raises HTTP 400 for malformed multipart requests.
            return business(exc.status_code, "Invalid render request",
                            status_code=exc.status_code, headers=exc.headers)
        except urdf.ImportIssue as exc:
            return business(422, "URDF · " + str(exc))
        except NoSurface:
            return business(422, "No surface")
        except surface_edit.SurfaceChildUnavailable:
            return business(503, "Surface cut worker timed out or unavailable", status_code=503,
                            headers={"Retry-After": "1"})
        except GLBCompatibilityUnavailable:
            return business(503, "GLB preview decoder is temporarily unavailable.", status_code=503,
                            headers={"Retry-After": "1"})
        except InvalidInput as exc:
            # The public error intentionally hides model details. Record only
            # code-owned function names/line numbers, never exception text or
            # request identifiers (which can include sensitive model details).
            frames = extract_tb(exc.__traceback__)
            locations = [
                f"{os.path.basename(frame.filename)}:{frame.name}:{frame.lineno}"
                for frame in frames
                if "workshop_render" in frame.filename.replace("\\", "/").split("/")
            ][-5:]
            logging.getLogger("workshop_render.http").info(
                "render_validation action=%s cause=%s locations=%s",
                action, type(exc.__cause__).__name__ if exc.__cause__ else "none",
                ",".join(locations),
            )
            detail = str(exc)
            if detail in GLB_SAFE_DIAGNOSTICS | GLB_COMPAT_DIAGNOSTICS or detail in {
                "Scene triangle budget exceeded",
                "Scene texture pixel budget exceeded",
                "Scene vertex or visual budget exceeded",
                "Derived GLB exceeds 32 MiB limit",
                "Triangle budget exceeded",
                "Original scene exceeds display capacity; isolate a subset",
                "Protected model minimum exceeds display capacity; isolate a subset",
                "Display proxy cannot be used for pick, measurement or export",
                "Topology-preserving display reduction could not reach its safe budget",
                "Display proxy would change model bounds beyond tolerance",
                "Display proxy sampled surface drift exceeds tolerance",
                "Display model bounds changed beyond tolerance",
                "Display triangle budget exceeded",
                "Display LOD rebuild required",
                "Invalid display LOD metadata",
                "Invalid surface cut options",
                "Invalid surface cut digest",
                "Invalid surface cut box",
                "Invalid surface review view",
                "Surface preview PNG pair exceeds limit",
                "Source digest mismatch",
                "Preview digest changed; preview again",
                "Unsupported surface edit or cut removes no positive area",
            }:
                return business(422, detail)
            return business(422, "Unsupported model or scene")
        except (json.JSONDecodeError, MultipartParseError, MultiPartException,
                UnicodeDecodeError, RecursionError):
            return business(400, "Malformed render request", status_code=400)
        except Exception:
            logging.getLogger("uvicorn.error").error("Render worker request failed: %s", action)
            return business(
                503, "Render worker unavailable", status_code=503, headers={"Retry-After": "1"},
            )
