"""Internal-only stateless render endpoint. Run a single event loop per worker."""

import json
import logging
import os
import secrets

from fastapi import FastAPI, HTTPException, Request, Response

from .geometry import urdf
from .geometry.glb import MAX_BYTES, read, require, resized
from .geometry.proxy import optional_proxy
from .runtime import lifespan
from .samples import fixture
from .scene import render_scene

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
            return render_scene(action, opts, assets)
    except urdf.ImportIssue as exc:
        raise HTTPException(422, "URDF · " + str(exc)) from None
    except Exception as exc:
        if os.getenv("DEBUG_LOCAL") == "1":
            logging.getLogger("uvicorn.error").exception("Worker request failed")
        raise HTTPException(
            422,
            "No surface" if str(exc) == "No surface" else "Unsupported model or scene",
        ) from None
