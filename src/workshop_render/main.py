"""Internal-only stateless render endpoint. Run a single event loop per worker."""

import json
import logging
import os
import secrets

from fastapi import FastAPI, HTTPException, Request
from python_multipart.exceptions import MultipartParseError
from starlette.datastructures import UploadFile
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.responses import JSONResponse, Response

from . import renderer
from .errors import InvalidInput, NoSurface
from .geometry import urdf
from .geometry.glb import MAX_BYTES, require
from .protocol import identifier, validate_options
from .runtime import lifespan
from .scene import compute
from .scheduling import PinnedWorker

TOKEN = os.environ["WORKER_TOKEN"]
if len(TOKEN) < 24:
    raise RuntimeError("Set WORKER_TOKEN (24+ characters)")


app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)


@app.middleware("http")
async def no_store(request: Request, call_next):
    response = await call_next(request)
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


@app.post("/api/render/v1/health")
async def health():
    return business(data={"ready": True, "backend": app.state.backend})


ACTIONS = frozenset({"inspect", "resize", "frame", "preview-six", "export", "demo", "urdf", "rig"})
_test_worker = PinnedWorker()


async def parse_payload(request, action):
    if action == "demo":
        opts = await request.json()
        require(isinstance(opts, dict))
        return opts, {}
    async with request.form(max_files=24, max_fields=2, max_part_size=256 * 1024) as form:
        if action in {"urdf", "rig"}:
            require(len(form.multi_items()) == 1 and isinstance(form.get("file"), UploadFile))
            file = form["file"]
            require(file.size and file.size <= MAX_BYTES)
            data = await file.read(MAX_BYTES + 1)
            require(0 < len(data) <= MAX_BYTES)
            return {}, {"file": data}
        options = form.getlist("options")
        require(len(options) == 1 and isinstance(options[0], str), "Expected JSON options")
        opts = json.loads(options[0])
        validate_options(opts, action, renderer.ANGLES)
        files = {}
        for name, file in form.multi_items():
            if name == "options":
                continue
            require(
                identifier(name) and name not in files and isinstance(file, UploadFile)
                and file.size and 0 < file.size <= MAX_BYTES
            )
            data = await file.read(MAX_BYTES + 1)
            require(0 < len(data) <= MAX_BYTES)
            files[name] = data
        require(files)
        return opts, files


def business(code=0, message="OK", data=None, *, status_code=200, headers=None):
    return JSONResponse(
        {"code": code, "message": message, "data": data},
        status_code=status_code,
        headers=headers,
    )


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


@app.post("/api/render/v1/{action}")
async def run(action: str, request: Request):
    auth = request.headers.get("authorization", "")
    if not auth.isascii() or not secrets.compare_digest(auth, "Bearer " + TOKEN):
        raise HTTPException(401, headers={"WWW-Authenticate": "Bearer"})
    if action not in ACTIONS:
        raise HTTPException(404)
    length = request.headers.get("content-length", "")
    if not (
        length.isascii() and length.isdigit() and len(length) <= 9
        and 0 < int(length) <= ((8 * 1024) if action == "demo" else (68 * 1024**2))
    ):
        return business(
            413, "Render request is too large or missing Content-Length", status_code=413,
        )
    worker = getattr(app.state, "worker", _test_worker)
    with worker.slot(preview=action == "preview-six") as slot:
        if not slot.acquired:
            return business(
                503, "Render worker busy", status_code=503, headers={"Retry-After": "1"},
            )
        try:
            opts, payloads = await parse_payload(request, action)
            result = await slot.run(compute, action, opts, payloads)
            return result if isinstance(result, Response) else business(data=result)
        except StarletteHTTPException as exc:
            # Starlette raises HTTP 400 for malformed multipart requests.
            code = 422 if exc.status_code == 400 else exc.status_code
            message = exc.detail if isinstance(exc.detail, str) else "Invalid render request"
            return business(code, message, headers=exc.headers)
        except urdf.ImportIssue as exc:
            return business(422, "URDF · " + str(exc))
        except NoSurface:
            return business(422, "No surface")
        except (InvalidInput, json.JSONDecodeError, MultipartParseError, UnicodeDecodeError):
            return business(422, "Unsupported model or scene")
        except Exception:
            logging.getLogger("uvicorn.error").exception("Render worker request failed: %s", action)
            return business(
                503, "Render worker unavailable", status_code=503, headers={"Retry-After": "1"},
            )
