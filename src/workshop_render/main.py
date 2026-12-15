"""Internal-only stateless render endpoint. Run a single event loop per worker."""

import json
import logging
import os
import secrets
from contextlib import asynccontextmanager
from pathlib import Path

import numpy as np
from fastapi import FastAPI, HTTPException, Request, Response

from . import renderer, urdf
from .glb import MAX_BYTES, binary, posed, read, require, resized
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


@asynccontextmanager
async def lifespan(app):
    requested = configure_device()
    # Warm the same persistent GL context used by /internal/frame.
    renderer.render(read(fixture("block")), {"view": "front"})
    window = renderer.window
    driver = next(
        (
            s.partition(":")[2].strip()
            for s in window.ReportCapabilities().splitlines()
            if "OpenGL renderer string:" in s
        ),
        "unknown",
    )
    software = "llvmpipe" in driver.lower()
    if requested == "cpu" and (
        not software or window.GetClassName() != "vtkOSOpenGLRenderWindow"
    ):
        raise RuntimeError(f"CPU mode requires OSMesa llvmpipe, got {driver}")
    app.state.backend = "llvmpipe" if software else "auto"
    logging.getLogger("uvicorn.error").info(
        "Render backend: %s, %s", window.GetClassName(), driver
    )
    yield


app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)


@app.get("/health")
async def health():
    return {"ready": True, "backend": app.state.backend}


@app.post("/internal/{action}")
async def run(action: str, request: Request):
    if not secrets.compare_digest(
        request.headers.get("authorization", ""), "Bearer " + TOKEN
    ):
        raise HTTPException(403)
    if not 0 < int(request.headers.get("content-length", "0")) <= 68 * 1024**2:
        raise HTTPException(413)
    try:
        if action == "demo":
            name = (await request.json())["name"]
            require(name in ["chamber", "arm", "block"])
            return Response(fixture(name), media_type="model/gltf-binary")
        async with request.form(max_files=24, max_fields=2) as form:
            if action == "urdf":
                require(len(form.getlist("file")) == 1)
                upload = form["file"]
                require(upload.size and upload.size <= MAX_BYTES)
                return Response(
                    urdf.convert(await upload.read()),
                    media_type="model/gltf-binary",
                    headers={"Cache-Control": "no-store"},
                )
            opts = json.loads(form["options"])
            assets = {}
            for k, f in form.multi_items():
                if k != "options":
                    require(f.size <= MAX_BYTES)
                    assets[k] = read(await f.read())
            require(assets)
            model = next(iter(assets.values()))
            if action == "inspect":
                return {"dimensions": (model.extents * 1000).round(4).tolist()}
            if action == "resize":
                return Response(
                    resized(model, opts["dimensions"]), media_type="model/gltf-binary"
                )
            parts = [(n, assets[n["asset"]]) for n in opts["nodes"]]
            require(
                0 < len(parts) <= 24
                and sum(
                    sum(
                        len(s.geometry[s.graph[g][1]].faces)
                        for g in s.graph.nodes_geometry
                    )
                    for _, s in parts
                )
                <= 1_500_000
            )
            scene = posed(parts)
            require(np.isfinite(scene.bounds).all())
            if action == "export":
                return Response(binary(scene), media_type="model/gltf-binary")
            require(action == "frame")
            return renderer.render(scene, opts)
    except Exception as exc:
        if os.getenv("DEBUG_LOCAL") == "1":
            logging.getLogger("uvicorn.error").exception("Worker request failed")
        raise HTTPException(
            422,
            "No surface" if str(exc) == "No surface" else "Unsupported model or scene",
        ) from None
