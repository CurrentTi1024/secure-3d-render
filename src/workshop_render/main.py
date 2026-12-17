"""Internal-only stateless render endpoint. Run a single event loop per worker."""

import json
import logging
import os
import secrets

from fastapi import FastAPI, HTTPException, Request
from python_multipart.exceptions import MultipartParseError
from starlette.datastructures import UploadFile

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


@app.get("/health")
async def health():
    return {"ready": True, "backend": app.state.backend}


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


@app.post("/internal/{action}")
async def run(action: str, request: Request):
    auth = request.headers.get("authorization", "")
    if not auth.isascii() or not secrets.compare_digest(auth, "Bearer " + TOKEN):
        raise HTTPException(403)
    if action not in ACTIONS:
        raise HTTPException(404)
    length = request.headers.get("content-length", "")
    if not (
        length.isascii() and length.isdigit() and len(length) <= 9
        and 0 < int(length) <= ((8 * 1024) if action == "demo" else (68 * 1024**2))
    ):
        raise HTTPException(413)
    worker = getattr(app.state, "worker", _test_worker)
    with worker.slot(preview=action == "preview-six") as slot:
        if not slot.acquired:
            raise HTTPException(503, "Render worker busy", headers={"Retry-After": "1"})
        try:
            opts, payloads = await parse_payload(request, action)
            return await slot.run(compute, action, opts, payloads)
        except HTTPException:
            raise
        except urdf.ImportIssue as exc:
            raise HTTPException(422, "URDF · " + str(exc)) from None
        except NoSurface:
            raise HTTPException(422, "No surface") from None
        except (InvalidInput, json.JSONDecodeError, MultipartParseError):
            raise HTTPException(422, "Unsupported model or scene") from None
        except Exception:
            logging.getLogger("uvicorn.error").exception("Render worker request failed: %s", action)
            raise HTTPException(
                503, "Render worker unavailable", headers={"Retry-After": "1"}
            ) from None
