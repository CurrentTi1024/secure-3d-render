"""Functional and bounded-overload verification using synthetic assets."""
import asyncio
import base64
import io
import json
import threading

import httpx
import numpy as np
import pytest
from PIL import Image

from workshop_render import renderer
from workshop_render.geometry.glb import posed, read
from workshop_render.samples import fixture
from workshop_render.scheduling import PinnedWorker

NODE = {"id": "scene", "asset": "block", "position": [0, 0, 0], "rotation": [0, 0, 0]}


def encoded(nodes, **extra):
    return {"options": json.dumps({"nodes": nodes, **extra})}


def files():
    return {"block": ("synthetic.glb", fixture("block"))}


def worker_module(monkeypatch):
    monkeypatch.setenv("WORKSHOP_INTERNAL_API_KEY", "local-synthetic-token-for-worker-tests")
    from workshop_render import main

    return main


@pytest.mark.parametrize("action,expected_views", [
    ("preview-six", renderer.PREVIEW_VIEWS),
    ("preview-views", renderer.PREVIEW_VIEWS_V24),
])
def test_preview_set_is_image_only(monkeypatch, action, expected_views):
    module = worker_module(monkeypatch)

    async def scenario():
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=module.app), base_url="http://local"
        ) as client:
            denied = await client.post(f"/api/render/v1/{action}", json={})
            assert denied.status_code == 401
            headers = {"X-API-Key": module.API_KEY}
            other = {**NODE, "id": "scene_0", "position": [650, 400, 460]}
            response = await client.post(
                f"/api/render/v1/{action}", files=files(), headers=headers,
                data=encoded([NODE, other], interactionProxy=True,
                             **({"selected": "scene"} if action == "preview-six" else {})),
            )
            assert response.status_code == 200, response.text
            assert "no-store" in response.headers["cache-control"]
            output = response.json()["data"]
            assert set(output) == {
                "views", "approximate", "originalTriangles", "renderedTriangles", "dimensionsMm",
            }
            assert output["approximate"] is False
            assert output["originalTriangles"] == output["renderedTriangles"] > 0
            assert tuple(output["views"]) == expected_views
            frames = []
            for raster in output["views"].values():
                png = base64.b64decode(raster, validate=True)
                image = Image.open(io.BytesIO(png))
                assert image.format == "PNG" and image.size == renderer.PREVIEW_SIZE
                assert image.mode == "RGBA"
                alpha = np.asarray(image)[:, :, 3]
                assert alpha[0, 0] == 0 and (alpha == 255).any()
                frames.append(png)
            assert len(set(frames)) == len(expected_views)
            # Reusing the same GL context for low-resolution previews must not resize editor frames.
            frame = await client.post(
                "/api/render/v1/frame", files=files(), headers=headers, data=encoded([{**NODE, "parentId": "", "linkId": ""}], view="bottom"),
            )
            full = Image.open(io.BytesIO(base64.b64decode(frame.json()["data"]["image"])))
            assert full.size == (renderer.W, renderer.H)

    asyncio.run(scenario())


@pytest.mark.parametrize("options", [
    {"view": "orbit", "azimuth": 0, "elevation": 90},
    {"view": "front", "points": [[.3, 1.01]]},
    {"view": "front", "points": [[.3, .5]] * 3},
    {"view": "front", "points": [[True, .5]]},
    {"view": "front", "span": 1000},
    {"view": "front", "selected": "missing-instance"},
])
def test_reject_invalid_view_options(monkeypatch, options):
    module = worker_module(monkeypatch)

    async def scenario():
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=module.app), base_url="http://local"
        ) as client:
            response = await client.post(
                "/api/render/v1/frame", files=files(), data=encoded([NODE], **options),
                headers={"X-API-Key": module.API_KEY},
            )
            assert response.json()["code"] == 422
            assert response.json()["data"] is None

    asyncio.run(scenario())


def test_shared_meshes_and_ambiguous_labels():
    model = read(fixture("block"))
    scene = posed([
        ({**NODE, "id": "world"}, model),
        ({**NODE, "id": "world_0", "position": [0, 0, 500]}, model),
    ])
    assert len(scene.geometry) == 1
    assert len(scene.graph.nodes_geometry) == 2
    assert set(scene.metadata["owners"].values()) == {"world", "world_0"}
    frame = renderer.render(scene, {"view": "front", "points": [[.5, .5]]})
    assert frame["selected"] == "world_0"


def test_admission_rejects_parallel_preview_and_keeps_health_available(monkeypatch):
    module = worker_module(monkeypatch)
    pool = PinnedWorker(capacity=1)
    monkeypatch.setattr(module.app.state, "worker", pool, raising=False)
    monkeypatch.setattr(module.app.state, "backend", "test", raising=False)
    started = threading.Event()
    release = threading.Event()

    def slow(action, opts, payloads):
        started.set()
        assert release.wait(3)
        return {"views": {}}

    fixture_files = files()
    monkeypatch.setattr(module, "compute", slow)

    async def scenario():
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=module.app), base_url="http://local",
            headers={"X-API-Key": module.API_KEY},
        ) as client:
            pending = asyncio.create_task(
                client.post("/api/render/v1/preview-six", files=fixture_files, data=encoded([NODE]))
            )
            try:
                assert await asyncio.to_thread(started.wait, 2)
                for path, field in (("/health/live", "alive"), ("/health/ready", "ready"),
                                    ("/health", "ready")):
                    health = await asyncio.wait_for(client.get(path), timeout=.7)
                    assert health.status_code == 200
                    assert health.json()["data"][field]
                busy = await client.post(
                    "/api/render/v1/frame", files=fixture_files, data=encoded([NODE], view="front"),
                )
                assert busy.status_code == 503
                assert busy.json()["code"] == 503
                assert busy.headers["retry-after"] == "1"
                assert "no-store" in busy.headers["cache-control"]
            finally:
                release.set()
            assert (await pending).status_code == 200
            assert (await client.post(
                "/api/render/v1/preview-six", files=fixture_files, data=encoded([NODE])
            )).status_code == 200

    try:
        asyncio.run(scenario())
    finally:
        pool.close(lambda: None)


def test_disconnected_caller_holds_native_slot_until_completion():
    pool = PinnedWorker(capacity=1)
    started, release, complete = threading.Event(), threading.Event(), threading.Event()

    def native_work():
        started.set()
        assert release.wait(3)
        complete.set()

    async def wait_for_call():
        with pool.slot() as slot:
            assert slot.acquired
            await slot.run(native_work)

    async def scenario():
        job = asyncio.create_task(wait_for_call())
        assert await asyncio.to_thread(started.wait, 2)
        job.cancel()
        with pytest.raises(asyncio.CancelledError):
            await job
        with pool.slot() as next_job:
            assert not next_job.acquired
        release.set()
        assert await asyncio.to_thread(complete.wait, 2)
        await pool.run_lifecycle(lambda: None)
        with pool.slot() as next_job:
            assert next_job.acquired

    try:
        asyncio.run(scenario())
    finally:
        release.set()
        pool.close(lambda: None)
