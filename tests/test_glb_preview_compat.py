"""Real static codec and VTK preview compatibility regressions."""
import asyncio
import base64
import io
import json
import subprocess
from pathlib import Path

import httpx
import numpy as np
import pytest
from PIL import Image
from test_glb_optional_material import archive, extend, part
from test_urdf_glb_visual import fixture
from test_v2_worker import worker_module

from workshop_render.geometry.glb import read
from workshop_render.geometry.preview_compat import (
    GLB_COMPAT_REQUIRED,
    prepare_render_glb,
)


@pytest.fixture(scope="module")
def codecs(tmp_path_factory):
    root = tmp_path_factory.mktemp("real-codecs")
    (root / "source.glb").write_bytes(fixture())
    Image.new("RGB", (8, 8), (10, 200, 80)).save(root / "tex.webp")
    script = Path(__file__).resolve().parents[1] / "glb_compat/generate-test-fixtures.mjs"
    subprocess.run(["node", str(script), str(root / "source.glb"), str(root), str(root / "tex.webp")],
                   check=True, timeout=45)
    return {p.stem:p.read_bytes() for p in root.glob("*.glb")}


@pytest.mark.parametrize("name", ["draco", "meshopt", "texture-transform", "webp"])
def test_real_codec_geometry(codecs, name):
    original = codecs[name]
    before = read(codecs["source"])
    after = read(prepare_render_glb(original))
    np.testing.assert_allclose(after.bounds, before.bounds, atol=.002)
    assert sum(len(x.faces) for x in after.geometry.values()) == sum(len(x.faces) for x in before.geometry.values())
    if name == "webp":
        assert any(np.array_equal(np.array(m.visual.material.baseColorTexture)[0,0,:3], [10,200,80])
                   for m in after.geometry.values() if m.visual.kind=="texture") or any(
                       np.max(np.abs(np.array(m.visual.material.baseColorTexture)[0,0,:3].astype(int)-[10,200,80]))<10
                       for m in after.geometry.values() if m.visual.kind=="texture")


def test_unknown_optional_fallback_and_required_rejected():
    source=fixture()
    assert read(prepare_render_glb(extend(source, name="VENDOR_test_metadata"))).bounds == pytest.approx(read(source).bounds)
    with pytest.raises(ValueError, match=GLB_COMPAT_REQUIRED):
        prepare_render_glb(extend(source, name="VENDOR_unknown_geometry",required=True))


def test_real_codec_http_seven_views_and_urdf(monkeypatch, codecs):
    main=worker_module(monkeypatch)

    async def scenario():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app),
                                     base_url="http://render", headers={"X-API-Key":main.API_KEY}) as client:
            for name, raw in codecs.items():
                if name=="source":
                    continue
                options={"interactionProxy":True,"nodes":[{"id":"one","asset":"asset","position":[0,0,0],"rotation":[0,0,0]}]}
                response=await client.post("/api/render/v1/preview-views",files={"asset":part("model.glb",raw)},data={"options":json.dumps(options)})
                data=response.json()
                assert data["code"]==0, (name,data)
                assert len(data["data"]["views"])==7
                for raster in data["data"]["views"].values():
                    img=Image.open(io.BytesIO(base64.b64decode(raster)))
                    assert img.getchannel("A").getbbox() is not None
            response=await client.post("/api/render/v1/rig",files={"file":part("robot.zip",archive(codecs["draco"]))})
            assert response.json()["code"]==0,response.text
    asyncio.run(scenario())
