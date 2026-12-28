"""Small synthetic regressions for the independent renderer boundary audit."""

import asyncio
import io
import json
import struct
from zipfile import ZipFile

import httpx
import numpy as np
import pytest
import trimesh as tm
from PIL import Image

from workshop_render import renderer, scene
from workshop_render.geometry import glb, scene_budget, urdf
from workshop_render.geometry.glb import DecodeBudget
from workshop_render.samples import fixture


def shared_accessor_glb(*, primitives=20, unused=30, nodes=1):
    """100 positions/3 indices repeatedly referenced, with hidden meshes."""
    vertices = np.array(
        [[0, 0, 0], [1, 1, 0], [0, 1, 1]]
        + [[float(x % 9), float((x // 9) % 9), float(x % 4)] for x in range(97)],
        dtype="<f4",
    )
    indices = np.array([0, 1, 2], dtype="<u2")
    raw = vertices.tobytes() + indices.tobytes()
    raw += b"\0" * (-len(raw) % 4)
    primitive = {"attributes": {"POSITION": 0}, "indices": 1}
    meshes = [{"primitives": [primitive] * primitives}]
    if unused:
        meshes.append({"primitives": [primitive] * unused})
    meta = {
        "asset": {"version": "2.0"},
        "scene": 0,
        "scenes": [{"nodes": list(range(nodes))}],
        "nodes": [{"mesh": 0} for _ in range(nodes)],
        "meshes": meshes,
        "buffers": [{"byteLength": len(raw)}],
        "bufferViews": [
            {"buffer": 0, "byteOffset": 0, "byteLength": vertices.nbytes},
            {"buffer": 0, "byteOffset": vertices.nbytes, "byteLength": indices.nbytes},
        ],
        "accessors": [
            {"bufferView": 0, "componentType": 5126, "count": len(vertices), "type": "VEC3"},
            {"bufferView": 1, "componentType": 5123, "count": 3, "type": "SCALAR"},
        ],
    }
    metadata = json.dumps(meta, separators=(",", ":")).encode()
    metadata += b" " * (-len(metadata) % 4)
    return (
        struct.pack("<4sIII4s", b"glTF", 2, len(metadata) + len(raw) + 28,
                    len(metadata), b"JSON")
        + metadata + struct.pack("<I4s", len(raw), b"BIN\0") + raw
    )


def private_node(name, asset="a"):
    return {"id": name, "asset": asset, "position": [0, 0, 0], "rotation": [0, 0, 0]}


def test_glb_preflight_counts_visible_and_unreferenced_decoder_allocations(monkeypatch):
    raw = shared_accessor_glb()
    budget = glb.inspect_glb(raw, return_budget=True)
    assert budget.faces == 20
    assert (budget.vertices, budget.visuals) == (2000, 20)
    assert (budget.decoded_vertices, budget.decoded_visuals) == (5000, 50)
    model = glb.read(raw)
    assert sum(len(mesh.vertices) for mesh in model.geometry.values()) == budget.decoded_vertices

    def never_decode(*_args, **_kwargs):
        pytest.fail("Preflight must reject before Trimesh allocation")

    monkeypatch.setattr(glb.tm, "load_scene", never_decode)
    monkeypatch.setattr(glb, "MAX_DECODED_VERTICES", 4000)
    with pytest.raises(ValueError, match="vertex or visual budget"):
        glb.read(raw)
    with pytest.raises(ValueError, match="vertex or visual budget"):
        glb.read_visual_mesh(raw, max_texture_pixels=32_000_000)


def test_glb_preflight_counts_repeated_node_occurrences(monkeypatch):
    raw = shared_accessor_glb(primitives=1, unused=0, nodes=5)
    budget = glb.inspect_glb(raw, return_budget=True)
    assert budget.faces == 5 and budget.vertices == 500 and budget.decoded_vertices == 100
    monkeypatch.setattr(glb, "MAX_DECODED_VERTICES", 400)
    with pytest.raises(ValueError, match="vertex or visual budget"):
        glb.inspect_glb(raw)


def test_exact_scene_budget_rejects_before_loading_any_source(monkeypatch):
    raw = shared_accessor_glb(primitives=2, unused=0)
    monkeypatch.setattr(scene, "SCENE_VERTEX_LIMIT", 300)

    def never_decode(*_args, **_kwargs):
        pytest.fail("Aggregate scene rejected before first static decode")

    monkeypatch.setattr(scene, "read", never_decode)
    with pytest.raises(ValueError, match="vertex or visual budget"):
        scene.compute("frame", {"nodes": [private_node("1"), private_node("2")],
                               "view": "front"}, {"a": raw})


def test_exact_scene_counts_hidden_decodes_and_expanded_attributes(monkeypatch):
    opts = {"nodes": [private_node("1", "a"), private_node("2", "b")], "view": "front"}
    monkeypatch.setattr(scene, "SCENE_VERTEX_LIMIT", 300)
    monkeypatch.setattr(scene, "inspect_glb",
                        lambda *a, **k: DecodeBudget(1, 0, 3, 1, 200, 30, 2000))

    def never_decode(*_args, **_kwargs):
        pytest.fail("Aggregate budget should reject before first static decode")

    monkeypatch.setattr(scene, "read", never_decode)
    with pytest.raises(ValueError, match="vertex or visual budget"):
        scene.compute("frame", opts, {"a": fixture("block"), "b": fixture("block")})




def test_distinct_native_pose_rejected_before_second_native_decode(monkeypatch):
    from workshop_render.geometry import assembly

    model = glb.read(fixture("block"))
    calls = []

    def articulate(*args, **kwargs):
        calls.append(1)
        return model, {"base": np.eye(4)}, []

    monkeypatch.setattr(assembly.urdf, "articulate", articulate)
    nodes = [private_node("1"), {**private_node("2"), "joints": {"j": 1.0}}]
    with pytest.raises(ValueError, match="triangle budget"):
        assembly.assemble(nodes, {"a": b"native"}, face_limit=20)
    assert calls == [1]


def test_shared_embedded_texture_is_bounded_per_decoded_primitive():
    mesh = tm.creation.box()
    mesh.visual = tm.visual.TextureVisuals(
        uv=np.tile([[0., 0.], [0., 1.], [1., 0.], [1., 1.]], (2, 1)),
        material=tm.visual.material.PBRMaterial(baseColorTexture=Image.new("RGB", (4, 4))),
    )
    raw = mesh.export(file_type="glb")
    size = struct.unpack_from("<I", raw, 12)[0]
    meta = json.loads(raw[20:20+size])
    assert glb.inspect_glb(raw, max_texture_pixels=16) == 16
    meta["meshes"][0]["primitives"] *= 2
    metadata = json.dumps(meta, separators=(",", ":")).encode()
    metadata += b" " * (-len(metadata) % 4)
    body = raw[20+size:]
    amplified = struct.pack("<4sIII4s", b"glTF", 2, 20+len(metadata)+len(body),
                            len(metadata), b"JSON") + metadata + body
    with pytest.raises(ValueError, match="texture budget"):
        glb.inspect_glb(amplified, max_texture_pixels=16)
    # Isolated feature profiles may declare separate measured unique and
    # expanded bounds; no caller-provided budget reaches this private loader.
    assert glb.inspect_glb(amplified, max_texture_pixels=16,
                           max_expanded_texture_pixels=32) == 32
    with pytest.raises(ValueError, match="texture budget"):
        glb.inspect_glb(amplified, max_texture_pixels=15,
                        max_expanded_texture_pixels=32)


def test_display_preflight_refuses_aggregate_before_retaining_exact_assets(monkeypatch):
    raw = shared_accessor_glb(primitives=2, unused=0)
    nodes = [private_node("1"), private_node("2")]
    opts = {"nodes": nodes, "view": "front", "interactionProxy": True}
    monkeypatch.setattr(scene_budget, "SCENE_VERTEX_LIMIT", 300)
    real = scene_budget.read
    calls = []

    def observed(*args, **kwargs):
        calls.append(1)
        assert len(calls) == 1, "must not load exact asset after failed preflight"
        return real(*args, **kwargs)

    monkeypatch.setattr(scene_budget, "read", observed)
    with pytest.raises(ValueError, match="vertex or visual budget"):
        scene.compute("frame", opts, {"a": raw})
    assert calls == [1]


def ply_fixture(index):
    return (
        "ply\nformat ascii 1.0\nelement vertex 4\nproperty float x\nproperty float y\n"
        "property float z\nelement face 2\nproperty list uchar int vertex_indices\nend_header\n"
        f"0 0 0\n1 0 0\n0 1 0\n0 0 1\n3 0 1 2\n3 0 1 {index}\n"
    ).encode()


def rig_with_ply(index):
    stream = io.BytesIO()
    with ZipFile(stream, "w") as archive:
        archive.writestr("model.urdf", '<robot name="x"><link name="base"><visual>'
                         '<geometry><mesh filename="test.ply"/></geometry></visual></link></robot>')
        archive.writestr("test.ply", ply_fixture(index))
    return stream.getvalue()


@pytest.mark.parametrize("index", [99, -99, -1])
def test_invalid_ply_rejected_before_vtk(index):
    with pytest.raises(ValueError, match="Invalid triangle connectivity"):
        urdf.articulate(rig_with_ply(index))
    # Independent defense at the last native boundary: no invalid array ever
    # reaches vtkPoints or vtkPolyDataNormals.
    bad = tm.Trimesh(vertices=np.eye(3), faces=[[0, 1, index]], process=False)
    with pytest.raises(ValueError, match="Invalid triangle connectivity"):
        renderer.actor(bad, np.eye(4))


def test_ply_valid_geometry_and_bounded_header(monkeypatch):
    model, _, _ = urdf.articulate(rig_with_ply(3))
    assert sum(len(mesh.faces) for mesh in model.geometry.values()) == 2

    def never_decode(*_args, **_kwargs):
        pytest.fail("PLY declared allocation should be refused by preflight")

    monkeypatch.setattr(tm.exchange.ply, "load_ply", never_decode)
    oversized = ply_fixture(3).replace(b"element vertex 4", b"element vertex 99999999")
    with pytest.raises(ValueError, match="vertex or visual budget"):
        urdf.decode_mesh("test.ply", oversized)


def test_oversized_json_integer_is_not_a_worker_failure(monkeypatch):
    monkeypatch.setenv("WORKSHOP_INTERNAL_API_KEY", "local-synthetic-token-for-worker-tests")
    from workshop_render import main

    async def exercise():
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=main.app), base_url="http://local",
            headers={"X-API-Key": main.API_KEY},
        ) as client:
            response = await client.post(
                "/api/render/v1/inspect",
                data={"options": '{"interactionProxy":' + "9" * 4301 + "}" },
                files={"a": ("a.glb", fixture("block"))},
            )
            assert response.status_code == 400
            assert response.json()["code"] == 400
            assert "retry-after" not in response.headers

    asyncio.run(exercise())
