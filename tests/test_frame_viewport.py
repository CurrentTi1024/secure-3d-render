"""Exercise real VTK HTTP endpoint with variable viewport dimensions."""
import asyncio
import base64
import io
import json

import httpx
import numpy as np
from PIL import Image

from workshop_render.samples import fixture


def test_real_raster_viewport_pick_measure(monkeypatch):
    monkeypatch.setenv("WORKSHOP_INTERNAL_API_KEY", "local-synthetic-token-for-worker-tests")
    from workshop_render import main

    raw = fixture("block")
    base = {
        "nodes": [{"id": "box", "asset": "a", "position": [0, 0, 0], "rotation": [0, 0, 0]}],
        "view": "front",
        "selected": "box",
    }

    async def exercise():
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=main.app),
            base_url="http://renderer",
            headers={"X-API-Key": main.API_KEY},
        ) as client:
            async def request(opts):
                return await client.post("/api/render/v1/frame",
                    data={"options": json.dumps(opts)}, files={"a": ("a.glb", raw)})
            for size in ([1200, 500], [400, 1000], [700, 700], [1000, 700]):
                response = await request({**base, "viewport": size})
                assert response.json()["code"] == 0, response.text
                frame = response.json()["data"]
                for key in ("image", "background", "layer"):
                    picture = Image.open(io.BytesIO(base64.b64decode(frame[key])))
                    assert list(picture.size) == size
                    if key != "background":
                        alpha = np.asarray(picture)[:, :, 3]
                        assert alpha.max() > 0
                        assert not (alpha[0].any() or alpha[-1].any() or
                                    alpha[:, 0].any() or alpha[:, -1].any()), size
                camera = {**base, "viewport": size, "span": frame["span"], "center": frame["center"]}
                picked = (await request({**camera, "points": [[.5, .5]]})).json()
                assert picked["data"]["selected"] == "box", picked
                assert picked["data"]["image"] == frame["image"]
                # Ten rendered pixels on either side of centre; physical spacing
                # uses the *vertical* span divided by the actual raster height.
                measured = (await request({**camera, "points": [
                    [(size[0]//2 - 9.5) / size[0], .5],
                    [(size[0]//2 + 10.5) / size[0], .5],
                ]})).json()
                assert measured["code"] == 0, measured
                expected = 20 * frame["span"] / size[1]
                assert abs(measured["data"]["distance"] - expected) < .02
            for size in ([0, 500], [1200, 700], [1601, 100], [400.0, 500], [True, 500]):
                result = await request({**base, "viewport": size})
                assert result.json()["code"] == 422
    asyncio.run(exercise())
