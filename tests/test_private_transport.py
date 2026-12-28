"""Private transport and real raster orientation acceptance."""

import asyncio
import base64
import io
import json
from time import monotonic

import httpx
import numpy as np
import pytest
import trimesh as tm
from PIL import Image

from workshop_render.geometry.glb import binary
from workshop_render.samples import fixture


def module(monkeypatch):
    monkeypatch.setenv("WORKSHOP_INTERNAL_API_KEY", "local-synthetic-token-for-worker-tests")
    from workshop_render import main

    return main


def execute(monkeypatch, scenario):
    app = module(monkeypatch)

    async def run():
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app.app),
            base_url="http://renderer",
            headers={"X-API-Key": app.API_KEY},
        ) as client:
            await scenario(app, client)

    asyncio.run(run())


def test_canonical_path_and_demo_disabled_outside_local(monkeypatch):
    monkeypatch.delenv("LOCAL_DEMO", raising=False)

    async def scenario(app, client):
        monkeypatch.setattr(app.app.state, "backend", "test", raising=False)
        assert (await client.get("/health")).json()["data"]["ready"] is True
        assert (await client.post("/health")).status_code == 405
        assert (await client.post("/api/v1/render/inspect")).status_code == 404
        assert (await client.post("/internal/inspect")).status_code == 404
        assert (await client.post("/api/render/v1/demo", json={"name": "block"})).status_code == 404
        assert (await client.post("/api/v1/render/demo", json={"name": "block"})).status_code == 404
        ambiguous = await client.post(
            "/api/render/v1/inspect",
            headers=[("X-API-Key", app.API_KEY), ("X-API-Key", "bad")],
            json={},
        )
        assert ambiguous.status_code == 401
        assert (await client.get("/api/render/v1/inspect")).status_code == 405
        monkeypatch.setenv("LOCAL_DEMO", "1")
        demo = await client.post("/api/render/v1/demo", json={"name": "block"})
        assert demo.content == fixture("block")

    execute(monkeypatch, scenario)


def test_private_probes_are_independent_of_native_readiness(monkeypatch):
    app = module(monkeypatch)
    worker = app.PinnedWorker()
    monkeypatch.setitem(app.app.state._state, "worker", worker)
    monkeypatch.setitem(app.app.state._state, "backend", None)

    async def run():
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app.app), base_url="http://renderer"
        ) as client:
            for backend, state, expected in (
                (None, "idle", 503),
                ("llvmpipe", "idle", 200),
                ("llvmpipe", "busy", 200),
                ("llvmpipe", "stalled", 503),
                ("llvmpipe", "draining", 503),
                ("llvmpipe", "draining_stalled", 503),
            ):
                app.app.state.backend = backend
                with worker.lock:
                    worker.draining = state in ("draining", "draining_stalled")
                    worker.started = (
                        monotonic() - worker.stall_timeout - 1 if state in ("stalled", "draining_stalled")
                        else monotonic() if state == "busy" else None
                    )
                live = await client.get("/health/live")
                assert live.status_code == (503 if state == "stalled" else 200)
                assert live.json() == (
                    {"code": 503, "message": "Render native worker stalled", "data": None}
                    if state == "stalled" else
                    {"code": 0, "message": "OK", "data": {"alive": True}}
                )
                for path in ("/health/ready", "/health"):
                    ready = await client.get(path)
                    assert ready.status_code == expected
                    assert ready.json()["data"] == (
                        {"ready": True, "backend": backend} if expected == 200 else None
                    )
                    assert ready.headers["Cache-Control"] == "private, no-store"
                assert live.headers["Cache-Control"] == "private, no-store"
            for path in ("/health/live", "/health/ready"):
                assert (await client.post(path)).status_code == 405
            assert (await client.get("/api/render/v1/health/live")).status_code == 404
            assert (await client.post("/api/render/v1/inspect", json={})).status_code == 401

    try:
        asyncio.run(run())
    finally:
        worker.executor.shutdown(wait=True)


@pytest.mark.parametrize("metadata", [
    '{"interactionProxy":false,"interactionProxy":true}',
    '{"interactionProxy":NaN}',
    '{"interactionProxy":1}',
    '{"url":"https://example.invalid/model.glb"}',
    '{"nodes":[{"asset":"part","id":"a"}]}',
])
def test_reject_ambiguous_or_unrecognized_json(monkeypatch, metadata):
    async def scenario(app, client):
        response = await client.post(
            "/api/render/v1/inspect", data={"options": metadata},
            files={"part": ("part.glb", fixture("block"))},
        )
        expected = 400 if "NaN" in metadata or metadata.count("interactionProxy") > 1 else 422
        assert response.status_code == (400 if expected == 400 else 200)
        assert response.json()["code"] == expected
        assert response.json()["data"] is None

    execute(monkeypatch, scenario)


def test_actual_body_budget_not_only_header(monkeypatch):
    monkeypatch.setenv("LOCAL_DEMO", "1")

    async def scenario(app, client):
        response = await client.post(
            "/api/render/v1/demo", content=b'{"name":"block"}',
            headers={"content-type": "application/json", "content-length": "2"},
        )
        assert response.status_code == 413
        assert response.json()["data"] is None
        response = await client.post(
            "/api/render/v1/demo", content=b'{"name":"block"}',
            headers={"content-type": "application/json", "content-length": "40"},
        )
        assert response.status_code == 413
        assert response.json()["data"] is None
        # A rejected body must release its slot; the next ordinary request succeeds.
        assert (await client.post("/api/render/v1/demo", json={"name": "block"})).status_code == 200

    execute(monkeypatch, scenario)


def test_aggregate_upload_budget_and_exact_asset_references(monkeypatch):
    async def scenario(app, client):
        data = fixture("block")
        node = {"asset": "part", "id": "a", "position": [0, 0, 0], "rotation": [0, 0, 0]}
        files = {"part": ("part.glb", data), "unused": ("other.glb", data)}
        options = {"nodes": [node], "view": "front"}
        response = await client.post(
            "/api/render/v1/frame", data={"options": json.dumps(options)}, files=files,
        )
        assert response.json()["code"] == 422
        monkeypatch.setattr(app, "MAX_SCENE_BYTES", len(data) * 2 - 1)
        options["nodes"].append({**node, "asset": "unused", "id": "b"})
        response = await client.post(
            "/api/render/v1/frame", data={"options": json.dumps(options)}, files=files,
        )
        assert response.json()["code"] == 422

    execute(monkeypatch, scenario)


@pytest.mark.parametrize("action", ["preview-six", "preview-views"])
def test_asymmetric_preview_pixels_match_world_axes(monkeypatch, action):
    # Three separated colored markers, deliberately unequal positions, visible
    # in every orthographic projection. Compare projected pixel ordering, not
    # merely different PNG checksums.
    positions = np.array([[-.9, -.5, -.2], [.8, .3, .65], [-.2, .9, -.75]])
    scene = tm.Scene()
    for axis, point in enumerate(positions):
        box = tm.creation.box(extents=[.16, .16, .16])
        rgb = np.zeros(4, dtype=np.uint8)
        rgb[axis] = 255
        rgb[3] = 255
        box.visual.vertex_colors = np.tile(rgb, (len(box.vertices), 1))
        box.apply_translation(point)
        scene.add_geometry(box, geom_name=f"marker_{axis}")
    glb = binary(scene)
    # camera right and up by each required view; image y increases downwards.
    bases = {
        "front": ((1, 0, 0), (0, 1, 0)),
        "back": ((-1, 0, 0), (0, 1, 0)),
        "right": ((0, 0, -1), (0, 1, 0)),
        "left": ((0, 0, 1), (0, 1, 0)),
        "top": ((1, 0, 0), (0, 0, -1)),
        "bottom": ((-1, 0, 0), (0, 0, -1)),
    }

    if action == "preview-views":
        bases["iso"] = (
            np.array([1, 0, -1]) / np.sqrt(2), np.array([-1, 2, -1]) / np.sqrt(6),
        )

    async def scenario(app, client):
        node = {"asset": "part", "id": "marker", "position": [0, 0, 0], "rotation": [0, 0, 0]}
        response = await client.post(
            f"/api/render/v1/{action}", data={"options": json.dumps({"nodes": [node]})},
            files={"part": ("markers.glb", glb)},
        )
        assert response.json()["code"] == 0, response.text[:1024]
        views = response.json()["data"]["views"]
        assert set(views) == set(bases)
        for view, (right, up) in bases.items():
            picture = Image.open(io.BytesIO(base64.b64decode(views[view], validate=True)))
            assert picture.size == (512, 360)
            pixels = np.asarray(picture)
            centers = []
            for channel in range(3):
                rgba = pixels.astype(np.int16)
                mask = rgba[:, :, 3] > 200
                mask &= rgba[:, :, channel] > 50
                for other in range(3):
                    if other != channel:
                        mask &= rgba[:, :, channel] > rgba[:, :, other] * 2
                ys, xs = np.where(mask)
                assert len(xs) > 30, (view, channel)
                centers.append([xs.mean(), ys.mean()])
            centers = np.asarray(centers)
            assert np.array_equal(np.argsort(centers[:, 0]), np.argsort(positions @ right)), view
            assert np.array_equal(np.argsort(-centers[:, 1]), np.argsort(positions @ up)), view

    execute(monkeypatch, scenario)


@pytest.mark.parametrize("force_fallback", [False, True])
def test_catalog_preview_supersampling_is_bounded_and_keeps_editor_dimensions(monkeypatch, force_fallback):
    from workshop_render import renderer

    if force_fallback:
        monkeypatch.setattr(renderer, "PREVIEW_WIRE_LIMIT", 1)
    scene = tm.Scene(tm.creation.icosphere(subdivisions=2))
    glb = binary(scene)
    node = {"asset": "part", "id": "part", "position": [0, 0, 0], "rotation": [0, 0, 0]}

    async def scenario(app, client):
        files = {"part": ("sphere.glb", glb)}
        options = {"nodes": [node], "catalogQuality": True}
        response = await client.post("/api/render/v1/preview-views",
                                     data={"options": json.dumps(options)}, files=files)
        assert response.json()["code"] == 0, response.text[:1024]
        views = response.json()["data"]["views"]
        assert len(views) == 7
        assert sum(map(len, views.values())) < 8 * 1024**2
        for value in views.values():
            picture = Image.open(io.BytesIO(base64.b64decode(value, validate=True)))
            assert picture.size == (renderer.PREVIEW_SIZE if force_fallback else renderer.SEVEN_PREVIEW_SIZE)
            alpha = np.asarray(picture)[:, :, 3]
            assert alpha[0, 0] == 0 and np.any(alpha == 255)
            assert np.any((alpha > 0) & (alpha < 255)), "Edges should be antialiased."
        for route in ("preview-six", "frame"):
            invalid = await client.post(f"/api/render/v1/{route}",
                                        data={"options": json.dumps(options)}, files=files)
            assert invalid.json()["code"] == 422
        frame = await client.post("/api/render/v1/frame",
                                  data={"options": json.dumps({"nodes": [node], "view": "iso"})},
                                  files=files)
        image = Image.open(io.BytesIO(base64.b64decode(frame.json()["data"]["image"])))
        assert image.size == (1000, 700)

    execute(monkeypatch, scenario)



def test_stalled_native_future_fails_live_at_deadline_without_releasing_work(monkeypatch):
    import threading

    from workshop_render import scheduling

    app = module(monkeypatch)
    now = [100.0]
    monkeypatch.setattr(scheduling, "monotonic", lambda: now[0])
    worker = app.PinnedWorker(capacity=1)
    monkeypatch.setitem(app.app.state._state, "worker", worker)
    monkeypatch.setitem(app.app.state._state, "backend", "llvmpipe")
    began = threading.Event()
    finish = threading.Event()

    def pinned_operation():
        began.set()
        assert finish.wait(timeout=5)
        return "finished"

    async def run():
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app.app), base_url="http://renderer"
        ) as client:
            with worker.slot() as slot:
                assert slot.acquired
                task = asyncio.create_task(slot.run(pinned_operation))
                try:
                    assert await asyncio.to_thread(began.wait, 2)
                    # Ordinary compute timeout alone is not evidence of a stall.
                    now[0] = 100 + worker.stall_timeout - .001
                    assert (await client.get("/health/live")).status_code == 200
                    assert (await client.get("/health/ready")).status_code == 200
                    now[0] = 100 + worker.stall_timeout
                    assert (await client.get("/health/live")).status_code == 503
                    assert (await client.get("/health/ready")).status_code == 503
                    # Do not release the native permit from HTTP probe.
                    assert not worker.capacity.acquire(blocking=False)
                    with worker.slot() as rejected:
                        assert not rejected.acquired
                finally:
                    finish.set()
                    assert await asyncio.wait_for(task, timeout=2) == "finished"
            assert (await client.get("/health/live")).status_code == 200
            assert (await client.get("/health/ready")).status_code == 200
            with worker.slot() as next_slot:
                assert next_slot.acquired

    try:
        asyncio.run(run())
    finally:
        finish.set()
        worker.executor.shutdown(wait=True)
