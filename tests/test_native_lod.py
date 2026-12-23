"""Native display LOD must leave exact source, FK and measurement paths alone."""

import base64
import hashlib
import io
import json
from zipfile import ZIP_DEFLATED, ZipFile

import numpy as np
import pytest
import trimesh as tm
from PIL import Image
from test_scene_budget import node
from test_v23_private import execute

from benchmarks.bench_high_density import surface
from workshop_render.geometry import native_lod, scene_budget, urdf
from workshop_render.geometry.glb import binary, inspect_glb
from workshop_render.samples import fixture
from workshop_render.scene import compute

SCOPE = "11111111-1111-4111-8111-111111111111"
OTHER_SCOPE = "22222222-2222-4222-8222-222222222222"
XML = """<robot name="native_lod_fixture">
<link name="base"><visual><geometry><box size=".12 .12 .12"/></geometry></visual></link>
<link name="arm"><visual><origin xyz=".1 0 0"/><geometry><mesh filename="surface.glb"/></geometry></visual></link>
<link name="tip"><visual><geometry><box size=".2 .03 .1"/></geometry></visual></link>
<joint name="hinge" type="revolute"><parent link="base"/><child link="arm"/>
<origin xyz=".1 0 0"/><axis xyz="0 0 1"/><limit lower="-1" upper="1"/></joint>
<joint name="finger" type="revolute"><parent link="arm"/><child link="tip"/>
<origin xyz=".2 0 0"/><axis xyz="0 0 -1"/><limit lower="-.5" upper=".5"/>
<mimic joint="hinge" multiplier=".5" offset="0"/></joint></robot>"""


def rig(grid=80, color=None, textured=False):
    scene = surface(grid)
    mesh = next(iter(scene.geometry.values()))
    if color is not None:
        mesh.visual.vertex_colors = np.tile(color, (len(mesh.vertices), 1)).astype(np.uint8)
    if textured:
        uv = mesh.vertices[:, :2].copy()
        tex = Image.fromarray(np.arange(16 * 16 * 3, dtype=np.uint8).reshape(16, 16, 3))
        mesh.visual = tm.visual.TextureVisuals(
            uv=uv,
            material=tm.visual.material.PBRMaterial(baseColorTexture=tex, alphaMode="OPAQUE"),
        )
    archive = io.BytesIO()
    with ZipFile(archive, "w", compression=ZIP_DEFLATED) as bundle:
        bundle.writestr("robot.urdf", XML)
        bundle.writestr("surface.glb", binary(scene))
    return archive.getvalue()


@pytest.fixture(autouse=True)
def reset(monkeypatch):
    monkeypatch.delenv("URDF_DISPLAY_LOD", raising=False)
    scene_budget.clear_cache()
    yield
    scene_budget.clear_cache()


def options(angle=0, scope=SCOPE):
    return {
        "nodes": [
            node("robot", "native", joints={"hinge": angle}, scale=[1.2, .9, 1.1]),
            node("child", "block", parentId="robot", linkId="tip", rotation=[8, 9, 10]),
        ],
        "rigs": ["native"], "view": "iso", "cacheScope": scope, "interactionProxy": True,
    }


def test_default_refuses_native_proxy_and_opt_in_preserves_exact_pose(monkeypatch):
    raw = rig(color=[25, 170, 210, 255])
    source = hashlib.sha256(raw).digest()
    payloads = {"native": raw, "block": fixture("block")}
    opts = options(.65)
    exact_parts, exact, exact_report = scene_budget.display_scene(
        opts["nodes"], payloads, {"native"}, opts, target=20_000,
    )
    with pytest.raises(ValueError, match="Protected model minimum"):
        scene_budget.display_scene(opts["nodes"], payloads, {"native"}, opts, target=9500)
    monkeypatch.setenv("URDF_DISPLAY_LOD", "1")
    parts, proxy, report = scene_budget.display_scene(
        opts["nodes"], payloads, {"native"}, opts, target=9500,
    )
    assert report["approximate"] and report["renderedTriangles"] <= 9500
    assert report["originalTriangles"] == exact_report["originalTriangles"]
    assert report["dimensionsMm"] == pytest.approx(exact_report["dimensionsMm"], abs=1e-4)
    assert proxy.metadata["owners"] == exact.metadata["owners"]
    assert proxy.metadata["links"] == exact.metadata["links"]
    assert np.array_equal(parts[1][0]["world"], exact_parts[1][0]["world"])
    assert np.array_equal(parts[1][0]["basis"], exact_parts[1][0]["basis"])
    original_rig, reduced_rig = exact_parts[0][1], parts[0][1]
    for name in original_rig.graph.nodes_geometry:
        t0, k0 = original_rig.graph[name]
        t1, k1 = reduced_rig.graph[name]
        assert np.array_equal(t0, t1)
        a, b = original_rig.geometry[k0], reduced_rig.geometry[k1]
        if name.startswith("arm_"):
            assert len(b.faces) < len(a.faces)
            assert np.array_equal(b.visual.vertex_colors, np.tile([25, 170, 210, 255], (len(b.vertices), 1)))
        else:
            assert np.array_equal(a.faces, b.faces)
            assert np.array_equal(a.vertices, b.vertices)
    assert hashlib.sha256(payloads["native"]).digest() == source


def test_texture_retained_exact_and_scoped_cache_across_pose(monkeypatch):
    monkeypatch.setenv("URDF_DISPLAY_LOD", "1")
    raw = rig(textured=True)
    payloads = {"native": raw, "block": fixture("block")}
    exact, _, _ = urdf.articulate(raw)
    opts = options(0)
    parts, _, first = scene_budget.display_scene(opts["nodes"], payloads, {"native"}, opts, target=9500)
    assert first["approximate"]
    original = exact.geometry[exact.graph["arm_0"][1]]
    after = parts[0][1].geometry[parts[0][1].graph["arm_0"][1]]
    assert len(after.faces) < len(original.faces)
    assert native_lod._material_fingerprint(after.visual.material) == native_lod._material_fingerprint(original.visual.material)
    lookup = {tuple(v): tuple(u) for v, u in zip(original.vertices, original.visual.uv, strict=True)}
    assert all(lookup[tuple(v)] == tuple(u) for v, u in zip(after.vertices, after.visual.uv, strict=True))
    assert native_lod._cache_bytes <= native_lod.CACHE_BYTES
    assert len(native_lod._cache) == 1

    def no_decimation(*args):
        raise AssertionError("Expected scope-local cached index selection")

    monkeypatch.setattr(native_lod, "reduced_faces", no_decimation)
    moved = options(.5)
    _, _, second = scene_budget.display_scene(moved["nodes"], payloads, {"native"}, moved, target=9500)
    assert first["renderedTriangles"] == second["renderedTriangles"]
    assert first["dimensionsMm"] != second["dimensionsMm"]
    other = options(.5, OTHER_SCOPE)
    with pytest.raises(AssertionError, match="scope-local"):
        scene_budget.display_scene(other["nodes"], payloads, {"native"}, other, target=9500)
    with pytest.raises(ValueError, match="Joint outside"):
        bad = options(5)
        scene_budget.display_scene(bad["nodes"], payloads, {"native"}, bad, target=9500)


def test_enabled_native_stays_exact_if_static_can_absorb_budget(monkeypatch):
    monkeypatch.setenv("URDF_DISPLAY_LOD", "1")
    raw = rig()
    static = binary(surface(80))
    nodes = [node("a", "rig"), node("b", "static")]
    def forbidden(*args):
        raise AssertionError("Native should remain exact if static reduction suffices")
    monkeypatch.setattr(native_lod, "reduced_faces", forbidden)
    parts, _, report = scene_budget.display_scene(
        nodes, {"rig": raw, "static": static}, {"rig"}, {}, target=20_000,
    )
    assert report["approximate"] and report["renderedTriangles"] <= 20_000
    native = parts[0][1]
    assert sum(len(native.geometry[native.graph[g][1]].faces) for g in native.graph.nodes_geometry) == 12824


def test_alpha_protected_and_floor_counted_per_occurrence(monkeypatch):
    monkeypatch.setenv("URDF_DISPLAY_LOD", "1")
    raw = rig(color=[200, 100, 25, 90])
    stats = scene_budget.native_stats(raw, include_parts=True)
    assert sum(p.floor for p in stats.native_parts) == stats.triangles
    nodes = [node("a", "rig"), node("b", "rig")]
    with pytest.raises(ValueError, match="Protected model minimum"):
        scene_budget.display_scene(nodes, {"rig": raw}, {"rig"}, {}, target=stats.triangles * 2 - 1)
    raw = rig(color=[200, 100, 25, 255])
    stats = scene_budget.native_stats(raw, include_parts=True)
    floor = sum(p.floor for p in stats.native_parts)
    with pytest.raises(ValueError, match="Protected model minimum"):
        scene_budget.display_scene(nodes, {"rig": raw}, {"rig"}, {}, target=floor * 2 - 1)


def test_stl_zero_words_only_are_reducible():
    mesh = next(iter(surface(80).geometry.values()))
    mesh.face_attributes["stl"] = np.zeros(len(mesh.faces), dtype=np.uint16)
    assert native_lod.can_reduce(mesh)
    faces = native_lod.reduced_faces(mesh, 9500)
    result = native_lod._candidate(mesh, faces)
    assert len(result.face_attributes["stl"]) == len(result.faces)
    assert not result.face_attributes["stl"].any()
    assert len(mesh.face_attributes["stl"]) == len(mesh.faces)
    mesh.face_attributes["stl"][1] = 1
    assert not native_lod.can_reduce(mesh)
    mesh.face_attributes["other"] = np.zeros(len(mesh.faces))
    assert not native_lod.can_reduce(mesh)


def test_degenerate_vendor_visual_is_protected_before_allocation():
    mesh = next(iter(surface(80).geometry.values()))
    assert native_lod.can_reduce(mesh)
    mesh.faces[0, 1] = mesh.faces[0, 0]
    assert not native_lod.can_reduce(mesh)


def test_cache_byte_and_entry_limits(monkeypatch):
    monkeypatch.setattr(native_lod, "CACHE_BYTES", 24)
    monkeypatch.setattr(native_lod, "CACHE_ENTRIES", 2)
    native_lod._remember("a", b"a" * 12)
    native_lod._remember("b", b"b" * 12)
    native_lod._remember("c", b"c" * 12)
    assert list(native_lod._cache) == ["b", "c"]
    assert native_lod._cache_bytes == 24
    native_lod._remember("c", b"c" * 8)
    assert native_lod._cache_bytes == 20
    native_lod._remember("x", b"x" * 28)
    assert list(native_lod._cache) == ["b", "c"]


def test_proxy_failure_rejects_and_exact_paths_unchanged(monkeypatch):
    monkeypatch.setenv("URDF_DISPLAY_LOD", "1")
    raw = rig()
    payloads = {"native": raw, "block": fixture("block")}
    opts = options(.65)
    monkeypatch.setattr(native_lod, "reduced_faces", lambda *a: None)
    with pytest.raises(ValueError, match="Could not reduce"):
        scene_budget.display_scene(opts["nodes"], payloads, {"native"}, opts, target=9500)
    exact_opts = {k: v for k, v in opts.items() if k not in ("interactionProxy", "cacheScope")}
    export = compute("export", exact_opts, payloads)
    assert inspect_glb(export.body, return_stats=True)[0] > 12_800
    with pytest.raises(ValueError, match="Display proxy cannot be used"):
        compute("frame", {**opts, "points": [[.5, .5]]}, payloads)
    with pytest.raises(ValueError, match="Display proxy cannot be used"):
        compute("export", {**exact_opts, "interactionProxy": True}, payloads)


def test_private_http_preview_and_pick_contract(monkeypatch):
    monkeypatch.setenv("URDF_DISPLAY_LOD", "1")
    monkeypatch.setattr(scene_budget, "DISPLAY_FACE_LIMIT", 9500)
    payloads = {"native": rig(), "block": fixture("block")}

    async def scenario(app, client):
        opts = options(.6)
        files = {k: (k + (".zip" if k == "native" else ".glb"), v) for k, v in payloads.items()}
        response = await client.post("/api/v1/render/frame", data={"options": json.dumps(opts)}, files=files)
        result = response.json()
        assert result["code"] == 0, result
        assert result["data"]["approximate"] is True
        assert result["data"]["renderedTriangles"] <= 9500
        image = Image.open(io.BytesIO(base64.b64decode(result["data"]["image"])))
        assert image.size == (1000, 700)
        rejected = await client.post(
            "/api/v1/render/frame",
            data={"options": json.dumps({**opts, "points": [[.5,.5]]})}, files=files,
        )
        assert rejected.json()["code"] == 422
        assert rejected.json()["data"] is None
        response = await client.post("/api/v1/render/preview-six", data={"options":json.dumps(opts)}, files=files)
        data = response.json()["data"]
        assert data["approximate"] and set(data["views"]) == {"front","back","left","right","top","bottom"}
        for encoded in data["views"].values():
            assert Image.open(io.BytesIO(base64.b64decode(encoded))).size == (512,360)

    execute(monkeypatch, scenario)

