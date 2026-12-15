"""Internal-only stateless render endpoint. Run a single event loop per worker."""

import json
import logging
import os
import secrets

import numpy as np
from fastapi import FastAPI, HTTPException, Request, Response

from fixtures import fixture
from models import MAX_BYTES, binary, posed, read, require, resized
from renderer import render

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
TOKEN = os.environ["WORKER_TOKEN"]
if len(TOKEN) < 24:
    raise RuntimeError("Set WORKER_TOKEN (24+ characters)")


@app.get("/health")
async def health():
    return {"ready": True}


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
            return render(scene, opts)
    except Exception as exc:
        if os.getenv("DEBUG_LOCAL") == "1":
            logging.exception("Worker request failed")
        raise HTTPException(
            422,
            "No surface" if str(exc) == "No surface" else "Unsupported model or scene",
        ) from None
