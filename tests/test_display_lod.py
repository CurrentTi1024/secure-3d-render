"""Private persistent LOD contract, original authority, and actual scene budgets."""
import base64
import hashlib
import io
import json
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from benchmarks.bench_high_density import surface
from workshop_render.geometry import display_lod, scene_budget, urdf
from workshop_render.geometry.glb import binary
from workshop_render.geometry.proxy import count
from workshop_render.samples import fixture
from workshop_render.scene import compute


def sha(raw):
    return hashlib.sha256(raw).hexdigest()

def node(ident, asset, **extra):
    return {"id": ident, "asset": asset, "position": [0, 0, 0], "rotation": [0, 0, 0], **extra}

def unpack(result):
    assert result["status"] == "ready"
    lod = result["lod"]
    raw = base64.b64decode(lod["base64"], validate=True)
    assert len(raw) == lod["bytes"] and sha(raw) == lod["sha256"]
    desc = {k: result[k] for k in display_lod.SOURCE_FIELDS}
    desc.update(proxyFaces=lod["faces"], proxySha256=lod["sha256"])
    return raw, desc

@pytest.fixture(scope="module")
def prepared():
    raw = binary(surface(250))
    result = compute("lod-build", {"sourceSha256": sha(raw)}, {"asset": raw})
    lod, desc = unpack(result)
    assert desc["sourceFaces"] == 125_000 and desc["proxyFaces"] <= 100_000
    return raw, lod, desc

def test_noop_and_source_digest():
    source = fixture("block")
    out = compute("lod-build", {"sourceSha256": sha(source)}, {"asset": source})
    assert out["status"] == "not_needed" and out["lod"] is None
    assert out["sourceFaces"] == 12
    with pytest.raises(ValueError, match="Source digest mismatch"):
        compute("lod-build", {"sourceSha256": "0" * 64}, {"asset": source})
    with pytest.raises(ValueError, match="one GLB"):
        compute("lod-build", {"sourceSha256": sha(source)}, {"asset": source, "other":source})

def test_fallback_from_original_and_unavailable(monkeypatch):
    original = scene_budget.simplify_model
    raw = binary(surface(360))
    seen = []
    def reject_first(model, cap):
        seen.append((count(model), cap))
        if cap == 100_000:
            raise display_lod.InvalidInput("synthetic quality gate")
        return original(model, cap)
    monkeypatch.setattr(scene_budget, "simplify_model", reject_first)
    out = display_lod.build(raw, {"sourceSha256": sha(raw)})
    _, desc = unpack(out)
    assert seen == [(259_200, 100_000), (259_200, 250_000)]
    assert desc["proxyFaces"] <= 250_000
    def reject(model, cap):
        raise display_lod.InvalidInput("synthetic quality gate")
    monkeypatch.setattr(scene_budget, "simplify_model", reject)
    out = display_lod.build(raw, {"sourceSha256": sha(raw)})
    assert out["status"] == "unavailable" and out["lod"] is None

def test_persistent_scene_never_cascades_and_keeps_bounds(prepared, monkeypatch):
    raw, lod, desc = prepared
    nodes = [
        node("one", "item", rotation=[31, 42, 0], scale=[1.5, 0.5, 2]),
        node("two", "item", position=[1000, -550, 310], rotation=[5, 6, 7]),
    ]
    _, _, exact = scene_budget.display_scene(nodes, {"item": raw}, set(), {})
    def no_decimation(*args):
        pytest.fail("Persistent derivative must not be reduced again")
    monkeypatch.setattr(scene_budget, "simplify_model", no_decimation)
    opts = {"displayLods": {"item": desc}, "interactionProxy": True}
    _, _, shown = scene_budget.display_scene(nodes, {"item": lod}, set(), opts)
    assert shown["originalTriangles"] == exact["originalTriangles"] == 250_000
    assert shown["renderedTriangles"] == desc["proxyFaces"] * 2
    assert shown["approximate"] is True
    assert np.allclose(shown["dimensionsMm"], exact["dimensionsMm"], atol=1e-4)
    with pytest.raises(ValueError, match=display_lod.REBUILD_REQUIRED):
        scene_budget.display_scene(nodes, {"item": lod}, set(), opts, target=100_000)
    frame = compute("frame", {**opts, "nodes": nodes, "view": "iso"}, {"item": lod})
    image = Image.open(io.BytesIO(base64.b64decode(frame["image"])))
    image.verify()
    assert frame["approximate"] and frame["originalTriangles"] == 250_000

@pytest.mark.parametrize("key,value", [("sourceFaces",125001),("sourceAnchorM",[1,2,3]),("proxyFaces",99999),("proxySha256","0"*64)])
def test_persisted_descriptor_tamper_is_rejected(prepared, key, value):
    _, lod, desc = prepared
    with pytest.raises(ValueError, match=display_lod.BAD_LOD):
        display_lod.preflight(lod, {**desc, key:value})

def test_exact_apis_reject_display_derivative_even_without_options(prepared, monkeypatch):
    raw, lod, desc = prepared
    nodes = [node("one", "asset")]
    for action, opts in [
        ("export", {"nodes": nodes}),
        ("inspect", {}),
        ("resize", {"dimensions": [1000,1000,1000]}),
        ("frame", {"nodes": nodes, "view":"iso"}),
        ("frame", {"nodes": nodes, "view":"iso", "points":[[.5,.5]], "span":1000, "center":[0,0,0]}),
        ("preview-views", {"nodes": nodes, "displayLods":{"asset":desc}}),
        ("lod-build", {"sourceSha256":sha(lod)}),
    ]:
        with pytest.raises(ValueError, match=display_lod.FORBIDDEN):
            compute(action, opts, {"asset": lod})
    from workshop_render import surface_edit
    monkeypatch.setattr(surface_edit, "enabled", lambda: True)
    with pytest.raises(ValueError, match=display_lod.FORBIDDEN):
        surface_edit.compute_private("surface-cut-capability",
            {"algorithm": surface_edit.ALGORITHM, "sourceSha256":sha(lod)}, {"file":lod})
    assert compute("inspect", {}, {"asset": raw})["dimensions"]

def test_private_http_lod_build_and_frame(prepared, monkeypatch):
    from test_private_transport import execute
    raw, _, _ = prepared
    def files(data):
        return {"asset": ("asset.glb", data, "model/gltf-binary", {
            "X-Render-Asset-Bytes":str(len(data)), "X-Render-Asset-SHA256":sha(data)})}
    monkeypatch.setenv("RENDER_REQUIRE_ASSET_INTEGRITY", "1")
    async def scenario(app, client):
        response = await client.post("/api/render/v1/lod-build",
            data={"options":json.dumps({"sourceSha256":sha(raw)})}, files=files(raw))
        assert response.status_code == 200 and response.json()["code"] == 0, response.text[:400]
        lod, desc = unpack(response.json()["data"])
        opts = {"nodes":[node("one","asset")], "view":"iso","interactionProxy":True,"displayLods":{"asset":desc}}
        shown = await client.post("/api/render/v1/frame",data={"options": json.dumps(opts)},files=files(lod))
        assert shown.json()["code"] == 0 and shown.json()["data"]["approximate"] is True, shown.text[:400]
        exact = await client.post("/api/render/v1/export", data={"options":json.dumps({"nodes":opts["nodes"]})}, files=files(lod))
        assert exact.json()["code"] == 422 and exact.json()["message"] == display_lod.FORBIDDEN
    execute(monkeypatch, scenario)


def test_public_native_urdf_mixed_with_persistent_lod(prepared):
    raw, proxy, desc = prepared
    rig = Path("benchmarks/fixtures/go2_description.zip").read_bytes()
    native, links, controls = urdf.articulate(rig)
    assert links and controls
    slider = controls[0]
    pose = {slider["name"]: float(slider["upper"])}
    nodes = [
        node("part", "asset", position=[1000, 0, 0]),
        node("robot", "rig", joints=pose),
    ]
    opts = {"displayLods":{"asset":desc}, "interactionProxy":True}
    parts, _, report = scene_budget.display_scene(nodes, {"asset":proxy,"rig":rig}, {"rig"}, opts)
    assert report["originalTriangles"] == desc["sourceFaces"] + count(native)
    assert report["renderedTriangles"] == desc["proxyFaces"] + count(native)
    exact_rig, moved_links, _ = urdf.articulate(rig, pose)
    assert count(exact_rig) == count(native) and set(moved_links) == set(links)
    rendered_rig = next(m for n,m in parts if n["id"] == "robot")
    assert count(rendered_rig) == count(exact_rig)
    assert np.allclose(rendered_rig.bounds, exact_rig.bounds)
    frame = compute("frame", {**opts,"nodes":nodes,"rigs":["rig"],"view":"iso"}, {"asset":proxy,"rig":rig})
    Image.open(io.BytesIO(base64.b64decode(frame["image"]))).verify()
    with pytest.raises(urdf.ImportIssue):
        urdf.decode_glb_visual(proxy)
    assert sha(raw) == desc["sourceSha256"]


def test_display_lod_count_tracks_scene_count_without_relaxing_geometry(prepared):
    from workshop_render import renderer
    from workshop_render.protocol import MAX_SCENE_INSTANCES, validate_options

    _, lod, desc = prepared
    nodes = [node(f"n{i}", f"src{i}") for i in range(MAX_SCENE_INSTANCES)]
    metadata = {n["asset"]: desc for n in nodes}
    opts = {"nodes": nodes, "view": "iso", "interactionProxy": True, "displayLods": metadata}
    # Count and geometry are distinct limits. A full descriptor set is legal
    # at 24; the independent real 10M-source guard is exercised below.
    validate_options(opts, "frame", renderer.ANGLES)
    display_lod.validate_scene_options(opts)
    with pytest.raises(ValueError, match="Invalid scene node count"):
        validate_options({**opts, "nodes":[*nodes, node("overflow","src0")]}, "frame", renderer.ANGLES)
    with pytest.raises(ValueError, match=display_lod.BAD_LOD):
        display_lod.validate_scene_options(
            {**opts, "displayLods": {**metadata, "extra": desc}}
        )


def test_private_persisted_lod_keeps_original_ten_million_guard(monkeypatch):
    """Real derivative + private HTTP: count limit is not an original face waiver."""
    from test_private_transport import execute

    source = binary(surface(500))
    src_digest = sha(source)

    def files(raw):
        return {"asset": ("asset.glb", raw, "model/gltf-binary", {
            "X-Render-Asset-Bytes": str(len(raw)),
            "X-Render-Asset-SHA256": sha(raw),
        })}

    monkeypatch.setenv("RENDER_REQUIRE_ASSET_INTEGRITY", "1")

    async def scenario(app, client):
        built = await client.post("/api/render/v1/lod-build",
            data={"options": json.dumps({"sourceSha256": src_digest})}, files=files(source))
        assert built.status_code == 200 and built.json()["code"] == 0, built.text[:400]
        proxy, desc = unpack(built.json()["data"])
        assert desc["sourceFaces"] == 500_000 and desc["proxyFaces"] <= 100_000

        def opts(n, persisted):
            data = {"nodes": [node(f"n{i}", "asset", position=[1200*i, 0, 0])
                              for i in range(n)], "view": "iso", "interactionProxy": True}
            if persisted:
                data["displayLods"] = {"asset": desc}
            return data

        for persisted, payload in ((False, source), (True, proxy)):
            rejected = await client.post("/api/render/v1/frame",
                data={"options":json.dumps(opts(20, persisted))}, files=files(payload))
            assert rejected.json()["code"] == 422
            assert rejected.json()["message"] == "Original scene exceeds display capacity; isolate a subset"
        exact = await client.post("/api/render/v1/export",
            data={"options":json.dumps({"nodes": opts(6, False)["nodes"]})}, files=files(proxy))
        assert exact.json()["code"] == 422 and exact.json()["message"] == display_lod.FORBIDDEN

        # Capacity rejection cannot poison the authorized worker or lose source provenance.
        shown = await client.post("/api/render/v1/frame",
            data={"options":json.dumps(opts(6, True))}, files=files(proxy))
        assert shown.json()["code"] == 0, shown.text[:400]
        data = shown.json()["data"]
        assert data["originalTriangles"] == 3_000_000
        assert data["renderedTriangles"] == desc["proxyFaces"] * 6
        assert data["approximate"] is True
        with Image.open(io.BytesIO(base64.b64decode(data["image"], validate=True))) as image:
            assert image.format == "PNG" and image.size == (1000, 700)
            image.verify()
        assert sha(source) == src_digest == desc["sourceSha256"]

    execute(monkeypatch, scenario)
