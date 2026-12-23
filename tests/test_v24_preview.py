"""V2.4 protected preview isometric camera and independent admission."""
import asyncio
import hashlib
import threading

import httpx
import numpy as np
import pytest
import trimesh
import vtk
from test_v2_worker import NODE, encoded, files, worker_module

from workshop_render import renderer
from workshop_render.scheduling import PinnedWorker


def test_preview_camera_is_genuinely_isometric_without_changing_editor():
    scene = trimesh.Scene()
    box = trimesh.creation.box(extents=[.3, .8, 1.5])
    box.apply_translation([1, 2, 3])
    scene.add_geometry(box)
    ren = vtk.vtkRenderer()
    iso = renderer.set_camera(ren, scene, "iso", {}, true_isometric=True)
    direction, right, up, span, center = iso
    camera = ren.GetActiveCamera()
    assert direction == pytest.approx(np.ones(3) / np.sqrt(3))
    assert up == pytest.approx([-1 / np.sqrt(6), 2 / np.sqrt(6), -1 / np.sqrt(6)])
    assert right == pytest.approx([1 / np.sqrt(2), 0, -1 / np.sqrt(2)])
    assert np.cross(right, up) == pytest.approx(direction)
    # Orthographic projection scales all three coordinate axes equally.
    assert np.linalg.norm(np.stack([right, up]), axis=0) == pytest.approx(
        np.repeat(np.sqrt(2 / 3), 3)
    )
    assert camera.GetParallelProjection()
    assert camera.GetFocalPoint() == pytest.approx([1, 2, 3])
    assert np.array(camera.GetPosition()) - np.array(camera.GetFocalPoint()) == pytest.approx(
        direction * max(10, np.linalg.norm(box.extents) * 3 + np.linalg.norm(center))
    )
    assert camera.GetParallelScale() == pytest.approx(span / 2)
    assert span == pytest.approx(np.linalg.norm(box.extents) * 1.12)
    assert center == pytest.approx([1, 2, 3])
    for name in renderer.PREVIEW_VIEWS:
        legacy = renderer.set_camera(ren, scene, name, {})
        axial = renderer.set_camera(ren, scene, name, {}, true_isometric=True)
        for expected, actual in zip(legacy, axial):
            assert actual == pytest.approx(expected)
        assert axial[3] == pytest.approx(span)
        assert axial[4] == pytest.approx(center)
    previous = renderer.set_camera(ren, scene, "iso", {})
    old = np.array([1, .7, 1.4])
    assert previous[0] == pytest.approx(old / np.linalg.norm(old))
    assert not np.allclose(previous[0], direction)


@pytest.mark.parametrize("first,second", [
    ("preview-six", "preview-views"), ("preview-views", "preview-six"),
])
def test_shared_preview_limit_does_not_require_global_pool_exhaustion(monkeypatch, first, second):
    module = worker_module(monkeypatch)
    pool = PinnedWorker(capacity=2)
    monkeypatch.setattr(module.app.state, "worker", pool, raising=False)
    started = threading.Event()
    release = threading.Event()

    def slow(*args):
        started.set()
        assert release.wait(3)
        return {"views": {}}

    async def scenario():
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=module.app), base_url="http://local",
            headers={"Authorization": "Bearer " + module.TOKEN},
        ) as client:
            monkeypatch.setattr(module, "compute", slow)
            request = asyncio.create_task(client.post(
                f"/api/v1/render/{first}", files=files(), data=encoded([NODE]),
            ))
            try:
                assert await asyncio.to_thread(started.wait, 2)
                busy = await client.post(
                    f"/api/v1/render/{second}", files=files(), data=encoded([NODE]),
                )
                assert busy.status_code == 503
                assert busy.headers["retry-after"] == "1"
                assert busy.headers["cache-control"] == "private, no-store"
            finally:
                release.set()
            assert (await request).status_code == 200

    try:
        asyncio.run(scenario())
    finally:
        release.set()
        pool.close(lambda: None)


def test_seven_preview_keeps_integrity_and_response_bounds(monkeypatch):
    module = worker_module(monkeypatch)
    monkeypatch.setenv("RENDER_REQUIRE_ASSET_INTEGRITY", "1")
    route = "/api/v1/render/preview-views"
    payload = files()["block"][1]
    part = {
        "x-render-asset-bytes": str(len(payload)),
        "x-render-asset-sha256": hashlib.sha256(payload).hexdigest(),
    }

    async def scenario():
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=module.app), base_url="http://local",
            headers={"Authorization": "Bearer " + module.TOKEN},
        ) as client:
            data = encoded(
                [NODE], interactionProxy=True, cacheScope="11111111-1111-4111-8111-111111111111",
            )
            missing = await client.post(route, files=files(), data=data)
            assert missing.json()["code"] == 422
            wrong = {**part, "x-render-asset-sha256": "0" * 64}
            mismatch = await client.post(route, files={
                "block": ("fixture.glb", payload, "application/octet-stream", wrong),
            }, data=data)
            assert mismatch.status_code == 503
            assert mismatch.headers["x-render-reject-reason"] == "asset-integrity"
            correct = ("fixture.glb", payload, "application/octet-stream", part)
            extra = await client.post(route, files={"block": correct, "extra": correct}, data=data)
            assert extra.json()["code"] == 422 and extra.json()["data"] is None
            valid = await client.post(route, files={"block": correct}, data=data)
            assert valid.json()["code"] == 0
            assert set(valid.json()["data"]["views"]) == set(renderer.PREVIEW_VIEWS_V24)
            # Bounded JSON response and no binary fallback on the seven-view route.
            monkeypatch.setitem(module.JSON_RESPONSE_LIMITS, "preview-views", 32)
            too_large = await client.post(route, files={"block": correct}, data=data)
            assert too_large.status_code == 503
            assert too_large.json()["data"] is None
            assert too_large.headers["cache-control"] == "private, no-store"
            assert (await client.get(route)).status_code == 405

    asyncio.run(scenario())
