"""Bounded compatibility with optional static-material glTF extensions."""
import asyncio
import base64
import hashlib
import io
import json
import struct
import zipfile

import httpx
import numpy as np
import pytest
import trimesh
from PIL import Image
from test_urdf_glb_visual import fixture
from test_v2_worker import worker_module

from workshop_render import renderer
from workshop_render.geometry.glb import GLB_EXTENSION, GLB_EXTERNAL, inspect_glb, read


def extend(data, name="KHR_materials_specular", *, required=False, placement="material", external=False):
    size = struct.unpack_from("<I", data, 12)[0]
    meta = json.loads(data[20:20 + size])
    meta["extensionsUsed"] = [name]
    extension = {"specularFactor": .6}
    if external:
        extension["uri"] = "https://example.invalid/image"
    target = meta["materials"][0] if placement == "material" else meta["meshes"][0]["primitives"][0]
    target["extensions"] = {name: extension}
    if required:
        meta["extensionsRequired"] = [name]
    header = json.dumps(meta, separators=(",", ":")).encode()
    header += b" " * (-len(header) % 4)
    tail = data[20 + size:]
    return struct.pack("<4sIII4s", b"glTF", 2, 20 + len(header) + len(tail),
                       len(header), b"JSON") + header + tail


def archive(data):
    xml = b"""<robot name="mixed">
    <link name="base"><visual><geometry><mesh filename="package://kit/meshes/body.glb"/></geometry></visual>
    <visual><origin xyz="0.1 0 0"/><geometry><mesh filename="meshes/stand.stl"/></geometry></visual></link>
    </robot>"""
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as bundle:
        bundle.writestr("kit/robot.urdf", xml)
        bundle.writestr("kit/meshes/body.glb", data)
        bundle.writestr("kit/meshes/stand.stl", trimesh.creation.box(extents=(.1, .11, .12)).export(file_type="stl"))
    return out.getvalue()


def part(name, data):
    return (name, data, "application/octet-stream",
            {"X-Render-Asset-Bytes": str(len(data)), "X-Render-Asset-SHA256": hashlib.sha256(data).hexdigest()})


def test_core_texture_vertex_color_and_geometry_unchanged():
    core = fixture()
    extension = extend(core)
    digest = hashlib.sha256(extension).hexdigest()
    assert inspect_glb(extension, return_stats=True) == inspect_glb(core, return_stats=True)
    expected, actual = read(core), read(extension)
    assert actual.bounds == pytest.approx(expected.bounds)
    assert actual.graph.nodes_geometry == expected.graph.nodes_geometry
    for key, mesh in expected.geometry.items():
        got = actual.geometry[key]
        assert got.vertices == pytest.approx(mesh.vertices)
        np.testing.assert_array_equal(got.faces, mesh.faces)
        if mesh.visual.kind == "texture":
            np.testing.assert_array_equal(got.visual.uv, mesh.visual.uv)
            np.testing.assert_array_equal(got.visual.material.baseColorTexture, mesh.visual.material.baseColorTexture)
        else:
            np.testing.assert_array_equal(got.visual.vertex_colors, mesh.visual.vertex_colors)
    assert hashlib.sha256(extension).hexdigest() == digest


@pytest.mark.parametrize("kwargs,reason", [
    ({"required": True}, GLB_EXTENSION),
    ({"name": "KHR_draco_mesh_compression"}, GLB_EXTENSION),
    ({"placement": "primitive"}, GLB_EXTENSION),
    ({"external": True}, GLB_EXTERNAL),
])
def test_extension_rejection_is_actionable(kwargs, reason):
    with pytest.raises(ValueError, match=reason.replace(".", r"\.")):
        read(extend(fixture(), **kwargs))


def test_private_import_and_seven_view_preview_preserve_core(monkeypatch):
    main = worker_module(monkeypatch)
    monkeypatch.setenv("RENDER_REQUIRE_ASSET_INTEGRITY", "1")
    original = fixture()
    decorated = extend(original)

    async def scenario():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app),
                                     base_url="http://render", headers={"X-API-Key": main.API_KEY}) as client:
            async def call(action, filename, data, options=None):
                field = "file" if action == "rig" else "asset"
                res = await client.post("/api/render/v1/" + action, files={field: part(filename, data)},
                                        data=None if action == "rig" else {"options": json.dumps(options or {})})
                assert res.status_code == 200, res.text
                return res.json()
            for name, a, b in [("model.glb", original, decorated), ("model.zip", archive(original), archive(decorated))]:
                for raw in (a, b):
                    result = await call("rig" if name.endswith(".zip") else "inspect", name, raw)
                    assert result["code"] == 0, result
                options = {"interactionProxy": True, "nodes": [{"id": "one", "asset": "asset", "position": [0, 0, 0], "rotation": [0, 0, 0]}]}
                if name.endswith(".zip"):
                    options["rigs"] = ["asset"]
                baseline = await call("preview-views", name, a, options)
                updated = await call("preview-views", name, b, options)
                assert baseline["code"] == updated["code"] == 0, updated
                assert baseline["data"]["originalTriangles"] == updated["data"]["originalTriangles"] > 0
                assert baseline["data"]["dimensionsMm"] == updated["data"]["dimensionsMm"]
                assert tuple(updated["data"]["views"]) == renderer.PREVIEW_VIEWS_V24
                for view, raster in updated["data"]["views"].items():
                    image = Image.open(io.BytesIO(base64.b64decode(raster)))
                    assert image.mode == "RGBA" and image.size == renderer.PREVIEW_SIZE
                    np.testing.assert_array_equal(image, Image.open(io.BytesIO(base64.b64decode(baseline["data"]["views"][view]))))
            bad = extend(original, name="VENDOR_unknown_geometry", required=True)
            result = await call("inspect", "model.glb", bad)
            assert result["code"] == 422 and result["message"] == "GLB requires an extension without a supported preview decoder."
            result = await call("rig", "model.zip", archive(bad))
            assert result["code"] == 422 and "GLB requires an extension without a supported preview decoder." in result["message"]

    asyncio.run(scenario())
