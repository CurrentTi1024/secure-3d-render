"""Internal-only stateless render endpoint. Run a single event loop per worker."""

import json
import logging
import os
import secrets
from contextlib import asynccontextmanager
from pathlib import Path

import numpy as np
from fastapi import FastAPI, HTTPException, Request, Response

from . import renderer
from .geometry import urdf
from .geometry.assembly import assemble
from .geometry.glb import MAX_BYTES, binary, posed, read, require, resized
from .geometry.proxy import optional_proxy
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


@app.middleware("http")
async def no_store(request: Request, call_next):
    response = await call_next(request)
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


@app.get("/health")
async def health():
    return {"ready": True, "backend": app.state.backend}


@app.post("/internal/{action}")
async def run(action: str, request: Request):
    auth = request.headers.get("authorization", "")
    if not auth.isascii() or not secrets.compare_digest(auth, "Bearer " + TOKEN):
        raise HTTPException(403)
    if action not in {"inspect", "resize", "frame", "export", "demo", "urdf", "rig"}:
        raise HTTPException(404)
    length = request.headers.get("content-length", "")
    if not (
        length.isascii()
        and length.isdigit()
        and len(length) <= 9
        and 0 < int(length) <= 68 * 1024**2
    ):
        raise HTTPException(413)
    try:
        if action == "demo":
            name = (await request.json())["name"]
            require(name in ["chamber", "arm", "block"])
            return Response(fixture(name), media_type="model/gltf-binary")
        async with request.form(max_files=24, max_fields=2) as form:
            if action in ("urdf", "rig"):
                require(len(form.getlist("file")) == 1)
                upload = form["file"]
                require(upload.size and upload.size <= MAX_BYTES)
                if action == "rig":
                    _, links, sliders = urdf.articulate(await upload.read())
                    return {"links": list(links), "controls": sliders}
                return Response(
                    urdf.convert(await upload.read()),
                    media_type="model/gltf-binary",
                    headers={"Cache-Control": "no-store"},
                )
            require(len(form.getlist("options")) == 1)
            opts = json.loads(form["options"])
            assets = {}
            for k, f in form.multi_items():
                if k != "options":
                    require(k not in assets and 0 < f.size <= MAX_BYTES)
                    data = await f.read()
                    assets[k] = data if k in opts.get("rigs", []) else read(data)
            require(assets)
            model = next(iter(assets.values()))
            if action == "inspect":
                info = {"dimensions": (model.extents * 1000).round(4).tolist()}
                if opts.get("interactionProxy") is True and len(assets) == 1:
                    info.update(optional_proxy(model, form[next(iter(assets))].size))
                return info
            if action == "resize":
                return Response(
                    resized(model, opts["dimensions"]), media_type="model/gltf-binary"
                )
            nodes = opts["nodes"]
            require(0 < len(nodes) <= 24 and len({n["id"] for n in nodes}) == len(nodes))
            for n in nodes:
                require(isinstance(n["id"], str) and 0 < len(n["id"]) <= 64)
                for key in ("position", "rotation"):
                    vec = np.asarray(n[key])
                    require(
                        vec.shape == (3,) and vec.dtype.kind in "iuf" and np.isfinite(vec).all()
                    )
            parts = assemble(nodes, assets)
            require(
                sum(
                    sum(len(s.geometry[s.graph[g][1]].faces) for g in s.graph.nodes_geometry)
                    for _, s in parts
                )
                <= 1_500_000
            )
            scene = posed(parts)
            require(np.isfinite(scene.bounds).all())
            if action == "export":
                return Response(binary(scene), media_type="model/gltf-binary")
            require(action == "frame")
            result = renderer.render(scene, opts)
            for node, _ in parts:
                if node.get("parentId") and node["id"] == result.get("selected"):
                    for axis in ("right", "up"):
                        result["local" + axis.title()] = (
                            node["basis"].T @ result[axis]
                        ).tolist()
            return result
    except urdf.ImportIssue as exc:
        raise HTTPException(422,"URDF · "+str(exc)) from None
    except Exception as exc:
        if os.getenv("DEBUG_LOCAL") == "1":
            logging.getLogger("uvicorn.error").exception("Worker request failed")
        raise HTTPException(
            422,
            "No surface" if str(exc) == "No surface" else "Unsupported model or scene",
        ) from None
