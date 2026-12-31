"""Worker boundary checks using synthetic assets only. No HTTP listener needed."""

import base64
import json
import secrets

import httpx
import pytest


@pytest.fixture(scope="module")
def endpoint():
    import os

    os.environ.setdefault("WORKSHOP_INTERNAL_API_KEY", secrets.token_hex(32))
    from workshop_render.main import API_KEY, app
    from workshop_render.samples import fixture

    # Keep all GL calls on the same thread as the other render tests.
    return app, {"X-API-Key": API_KEY}, fixture("block")


def send(endpoint, op, **kwargs):
    import asyncio

    async def run():
        transport = httpx.ASGITransport(app=endpoint[0])
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            return await client.post("/api/render/v1/" + op, **kwargs)

    return asyncio.run(run())


@pytest.mark.parametrize("op", ["frame", "demo", "inspect", "resize", "urdf", "export", "lod-build"])
def test_private_operations(endpoint, op):
    response = send(endpoint, op, json={})
    assert response.status_code == 401
    assert response.json() == {"code": 401, "message": "Authentication required", "data": None}
    assert "no-store" in response.headers["cache-control"]
    assert response.headers["x-content-type-options"] == "nosniff"


def test_frame_contract(endpoint):
    _, auth, glb = endpoint
    node = {"asset": "a", "id": "box", "position": [0, 0, 0], "rotation": [0, 0, 0]}

    def frame(nodes, **extra):
        return send(
            endpoint,
            "frame",
            headers=auth,
            files={"a": ("part.glb", glb)},
            data={"options": json.dumps({"view": "front", "nodes": nodes, **extra})},
        )

    assert frame([node, node]).json()["code"] == 422
    assert frame([{**node, "position": [0, 1]}]).json()["code"] == 422
    from workshop_render.protocol import MAX_SCENE_INSTANCES
    at_limit = [{**node, "id": str(i)} for i in range(MAX_SCENE_INSTANCES)]
    assert frame(at_limit).json()["code"] == 0
    assert frame(at_limit + [{**node, "id": "extra"}]).json()["code"] == 422
    result = frame([node], selected="box")
    assert result.status_code == 200
    assert "no-store" in result.headers["cache-control"]
    data = result.json()["data"]
    assert set(data) == {
        "view",
        "azimuth",
        "elevation",
        "image",
        "span",
        "center",
        "right",
        "up",
        "selected",
        "selectedWorldPose",
        "background",
        "layer",
        "approximate", "originalTriangles", "renderedTriangles",
    }
    assert data["selectedWorldPose"] == {"positionMm": [0, 0, 0], "rotationDeg": [0, 0, 0]}
    assert "selectedWorldPose" not in frame([node]).json()["data"]
    for key in ["image", "layer", "background"]:
        assert base64.b64decode(data[key], validate=True).startswith(b"\x89PNG\r\n\x1a\n")
    assert frame(
        [node], span=1000, center=[0, 250, 0], points=[[0.43, 0.5], [0.57, 0.5]]
    ).json()["data"] == {"distance": 200}


def test_duplicate_upload(endpoint):
    _, auth, glb = endpoint
    response = send(
        endpoint,
        "inspect",
        headers=auth,
        files=[("a", ("part.glb", glb))] * 2,
        data={"options": "{}"},
    )
    assert response.json()["code"] == 422


def test_v1_transport_binary_and_business_boundary(endpoint, monkeypatch):
    monkeypatch.setenv("LOCAL_DEMO", "1")
    import asyncio

    async def run():
        transport = httpx.ASGITransport(app=endpoint[0])
        async with httpx.AsyncClient(
            transport=transport, base_url="http://test", headers=endpoint[1]
        ) as client:
            url = "/api/render/v1/demo"
            assert (await client.get(url)).status_code == 405
            assert (await client.post("/internal/demo", json={})).status_code == 404
            assert (await client.post("/api/render/v1/unknown", json={})).status_code == 404
            binary = await client.post(url, json={"name": "block"})
            assert binary.status_code == 200
            assert binary.headers["Content-Type"] == "model/gltf-binary"
            assert binary.content == endpoint[2]
            for invalid, code, status in [(b'{', 400, 400), (b'x' * 8193, 413, 413)]:
                response = await client.post(url, content=invalid, headers={"Content-Type": "application/json"})
                assert response.status_code == status
                assert response.headers["Cache-Control"] == "private, no-store"
                body = response.json()
                assert set(body) == {"code", "message", "data"}
                assert body["code"] == code and body["data"] is None and body["message"]

    asyncio.run(run())


def test_scene_parts_boundary(endpoint):
    from workshop_render.protocol import MAX_SCENE_INSTANCES

    _, auth, raw = endpoint
    nodes = [{"id": f"n{i}", "asset": f"g{i}", "position": [i * 100, 0, 0],
              "rotation": [0, 0, 0]} for i in range(MAX_SCENE_INSTANCES)]
    fields = [(n["asset"], ("part.glb", raw)) for n in nodes]
    opts = json.dumps({"view": "front", "nodes": nodes})
    good = send(endpoint, "frame", headers=auth, files=fields, data={"options": opts})
    assert good.status_code == 200 and good.json()["code"] == 0
    bad = send(endpoint, "frame", headers=auth,
               files=fields + [("extra", ("part.glb", raw))], data={"options": opts})
    assert bad.status_code == 400 and bad.json()["code"] == 400


def test_scene_rig_reference_count_boundary():
    from workshop_render.protocol import MAX_SCENE_INSTANCES, validate_options

    rigs = [f"r{i}" for i in range(MAX_SCENE_INSTANCES)]
    nodes = [{"id": f"n{i}", "asset": rig, "position": [0, 0, 0],
              "rotation": [0, 0, 0]} for i, rig in enumerate(rigs)]
    opts = {"nodes": nodes, "rigs": rigs, "view": "front"}
    validate_options(opts, "frame", {"front"})
    with pytest.raises(ValueError, match="Invalid rig references"):
        validate_options({**opts, "rigs": rigs + ["extra"]}, "frame", {"front"})
