"""Internal-only stateless render endpoint. Run a single event loop per worker."""

import asyncio
import json
import logging
import os
import secrets
from contextlib import asynccontextmanager
from pathlib import Path

import numpy as np
from fastapi import FastAPI, HTTPException, Request, Response
from starlette.datastructures import UploadFile

from . import renderer, urdf
from .assembly import assemble
from .glb import MAX_BYTES, binary, posed, read, require, resized
from .protocol import identifier, validate_options
from .proxy import optional_proxy
from .scheduling import PinnedWorker
from .samples import fixture

TOKEN = os.environ["WORKER_TOKEN"]
if len(TOKEN) < 24:
    raise RuntimeError("Set WORKER_TOKEN (24+ characters)")


def configure_device():
    default = "cpu" if os.getenv("LOCAL_DEMO") == "1" else "auto"
    device = os.getenv("RENDER_DEVICE", default).lower()
    if device not in {"cpu", "auto"}:
        raise RuntimeError("RENDER_DEVICE must be cpu or auto")
    if device == "cpu":
        if os.name == "nt":
            directory = Path(__file__).resolve().parents[2] / ".local" / "mesa"
            if (directory / "osmesa.dll").is_file():
                os.environ["PATH"] = str(directory) + os.pathsep + os.environ["PATH"]
        os.environ.update(
            VTK_DEFAULT_OPENGL_WINDOW="vtkOSOpenGLRenderWindow",
            GALLIUM_DRIVER="llvmpipe",
            LIBGL_ALWAYS_SOFTWARE="1",
        )
        os.environ.setdefault("LP_NUM_THREADS", "1")
        os.environ.setdefault("VTK_SMP_MAX_THREADS", "1")
    return device


def warm_worker(requested):
    renderer.render(read(fixture("block")), {"view": "front"})
    window = renderer.current_window()
    driver = next(
        (
            row.partition(":")[2].strip()
            for row in window.ReportCapabilities().splitlines()
            if "OpenGL renderer string:" in row
        ),
        "unknown",
    )
    software = "llvmpipe" in driver.lower()
    if requested == "cpu" and (
        not software or window.GetClassName() != "vtkOSOpenGLRenderWindow"
    ):
        raise RuntimeError(f"CPU mode requires OSMesa llvmpipe, got {driver}")
    logging.getLogger("uvicorn.error").info(
        "Render backend: %s, %s", window.GetClassName(), driver
    )
    return "llvmpipe" if software else "auto"


@asynccontextmanager
async def lifespan(app):
    requested = configure_device()
    worker = PinnedWorker()
    app.state.worker = worker
    try:
        app.state.backend = await worker.run_lifecycle(warm_worker, requested)
        yield
    finally:
        await asyncio.to_thread(worker.close, renderer.close_window)
        del app.state.worker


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


def compute(action, opts, payloads):
    """Runs only on the worker's pinned compute thread."""
    if action == "demo":
        require(opts.get("name") in ("chamber", "arm", "block"))
        return Response(fixture(opts["name"]), media_type="model/gltf-binary")
    if action in {"rig", "urdf"}:
        upload = payloads["file"]
        if action == "rig":
            _, links, sliders = urdf.articulate(upload)
            return {"links": list(links), "controls": sliders}
        return Response(urdf.convert(upload), media_type="model/gltf-binary")
    validate_options(opts, action, renderer.ANGLES)
    rigs = set(opts.get("rigs", []))
    require(not rigs.difference(payloads), "Missing rig upload")
    assets = {key: data if key in rigs else read(data) for key, data in payloads.items()}
    if action == "inspect":
        require(len(assets) == 1 and not rigs, "Expected a static asset")
        asset, model = next(iter(assets.items()))
        info = {"dimensions": (model.extents * 1000).round(4).tolist()}
        if opts.get("interactionProxy") is True:
            info.update(optional_proxy(model, len(payloads[asset])))
        return info
    if action == "resize":
        require(len(assets) == 1 and not rigs, "Expected a static asset")
        return Response(
            resized(next(iter(assets.values())), opts["dimensions"]),
            media_type="model/gltf-binary",
        )
    parts = assemble(opts["nodes"], assets)
    scene = posed(parts)
    require(np.isfinite(scene.bounds).all())
    if action == "export":
        return Response(binary(scene), media_type="model/gltf-binary")
    if action == "preview-six":
        return {"views": renderer.render_preview_set(scene)}
    result = renderer.render(scene, opts)
    for node, _ in parts:
        if node.get("parentId") and node["id"] == result.get("selected"):
            for axis in ("right", "up"):
                result["local" + axis.title()] = (node["basis"].T @ result[axis]).tolist()
    return result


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
        except Exception as exc:
            if os.getenv("DEBUG_LOCAL") == "1":
                logging.getLogger("uvicorn.error").exception("Worker request failed")
            raise HTTPException(
                422, "No surface" if str(exc) == "No surface" else "Unsupported model or scene"
            ) from None
