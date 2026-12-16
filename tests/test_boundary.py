"""Worker boundary checks using synthetic assets only. No HTTP listener needed."""

import base64
import json
import secrets

import httpx
import pytest


@pytest.fixture(scope="module")
def endpoint():
    import os

    os.environ.setdefault("WORKER_TOKEN", secrets.token_hex(32))
    from workshop_render.main import TOKEN, app
    from workshop_render.samples import fixture

    # Keep all GL calls on the same thread as the other render tests.
    return app, {"Authorization": "Bearer " + TOKEN}, fixture("block")


def send(endpoint, op, **kwargs):
    import asyncio

    async def run():
        transport = httpx.ASGITransport(app=endpoint[0])
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            return await client.post("/internal/" + op, **kwargs)

    return asyncio.run(run())


@pytest.mark.parametrize("op", ["frame", "demo", "inspect", "resize", "urdf", "export"])
def test_private_operations(endpoint, op):
    response = send(endpoint, op, json={})
    assert response.status_code == 403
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

    assert frame([node, node]).status_code == 422
    assert frame([{**node, "position": [0, 1]}]).status_code == 422
    assert frame([{**node, "id": str(i)} for i in range(25)]).status_code == 422
    result = frame([node], selected="box")
    assert result.status_code == 200
    assert "no-store" in result.headers["cache-control"]
    data = result.json()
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
        "background",
        "layer",
    }
    for key in ["image", "layer", "background"]:
        assert base64.b64decode(data[key], validate=True).startswith(b"\x89PNG\r\n\x1a\n")
    assert frame(
        [node], span=1000, center=[0, 250, 0], points=[[0.43, 0.5], [0.57, 0.5]]
    ).json() == {"distance": 200}


def test_duplicate_upload(endpoint):
    _, auth, glb = endpoint
    response = send(
        endpoint,
        "inspect",
        headers=auth,
        files=[("a", ("part.glb", glb))] * 2,
        data={"options": "{}"},
    )
    assert response.status_code == 422
