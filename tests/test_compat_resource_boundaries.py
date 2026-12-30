"""Regression for the shared import/export compatibility budget."""

import asyncio
import base64
import io
import struct
from copy import deepcopy

import httpx
import numpy as np
import pytest
from PIL import Image
from test_glb_optional_material import part
from test_urdf_glb_visual import XML, rig
from test_v2_worker import encoded, worker_module

from workshop_render.geometry.compose_glb import compose_instances
from workshop_render.geometry.glb import inspect_glb, read
from workshop_render.geometry.preview_compat import (
    MAX_GLTF_TABLE_ENTRIES,
    _pack,
    _parse,
    needs_material_preserving_resize,
    prepare_render_glb,
)
from workshop_render.samples import fixture


def with_attachment_tables(count):
    # Valid unreferenced accessors/views can be produced by CAD export paths.
    # They use existing valid binary ranges and do not expand visible geometry.
    document, data = _parse(fixture("block"))
    for name in ("bufferViews", "accessors"):
        table = document[name]
        table.extend(deepcopy(table[0]) for _ in range(count - len(table)))
    return _pack(document, data)


@pytest.mark.parametrize("count", [4097, MAX_GLTF_TABLE_ENTRIES])
def test_exact_compose_reimports_compatible_large_tables(count):
    source = with_attachment_tables(count)
    prepared = prepare_render_glb(source, preserve_uv=True)
    assert inspect_glb(prepared, return_stats=True)[0] == 12
    result = compose_instances([("a", prepared, np.eye(4), "part")])
    doc, _ = _parse(result)
    for key in ("bufferViews", "accessors"):
        assert len(doc[key]) == count
    restored = read(prepare_render_glb(result, preserve_uv=True))
    original = read(prepared)
    assert restored.extents == pytest.approx(original.extents)
    assert restored.to_geometry().volume == pytest.approx(original.to_geometry().volume)


def test_aggregate_scene_table_budget_preserved_before_copy():
    a = with_attachment_tables(MAX_GLTF_TABLE_ENTRIES // 2)
    b = with_attachment_tables(MAX_GLTF_TABLE_ENTRIES // 2 + 1)
    with pytest.raises(ValueError, match="Scene vertex or visual budget exceeded"):
        compose_instances([("a", a, np.eye(4), "part_a"), ("b", b, np.eye(4), "part_b")])


@pytest.mark.parametrize("with_extension", [False, True])
def test_inert_extras_do_not_masquerade_as_resource_declarations(with_extension):
    doc, data = _parse(fixture("block"))
    extras = {"uri": "https://example.invalid/authoring-reference",
              "extensions": "CAD exporter metadata", "sparse": True, "targets": []}
    doc["nodes"][0]["extras"] = extras
    if with_extension:
        doc["extensionsUsed"] = ["FB_ngon_encoding"]
        doc["extensionsRequired"] = ["FB_ngon_encoding"]
        doc["meshes"][0]["primitives"][0]["extensions"] = {"FB_ngon_encoding": {}}
    source = _pack(doc, data)
    prepared = prepare_render_glb(source, preserve_uv=True)
    assert _parse(prepared)[0]["nodes"][0]["extras"] == extras
    assert read(prepared).extents == pytest.approx(read(fixture("block")).extents)
    # Actual external buffer is still a resource and rejected.
    doc["buffers"][0]["uri"] = extras["uri"]
    with pytest.raises(ValueError, match="external resources"):
        read(prepare_render_glb(_pack(doc, data)))


def with_chunk(source, kind, payload):
    return (source[:8] + struct.pack("<I", len(source) + 8 + len(payload))
            + source[12:] + struct.pack("<I4s", len(payload), kind) + payload)


def test_unknown_glb_chunk_is_inert_but_original_resize_metadata_is_preserved():
    source = fixture("block")
    modified = with_chunk(source, b"CADX", b"attachment data!")
    # Unknown chunks never enter native readers; exact source calibration
    # opts into existing source-preserving logical resize behavior.
    raw = prepare_render_glb(modified, preserve_uv=True)
    assert read(raw).extents == pytest.approx(read(source).extents)
    assert not _parse(raw)[1] == b""
    assert needs_material_preserving_resize(modified)
    assert not needs_material_preserving_resize(source)
    for invalid in (with_chunk(source, b"CADX", b"unaligned"),
                    with_chunk(source, b"BIN\0", b"dupe"),
                    with_chunk(source, b"JSON", b"dupe"),
                    modified[:-1]):
        with pytest.raises(ValueError):
            prepare_render_glb(invalid)


def test_long_native_identifiers_mirrored_visual_private_http(monkeypatch):
    module = worker_module(monkeypatch)
    link = "link_" + "l" * 250
    joint = "joint_" + "j" * 249
    xml = (XML.replace(b"arm_link", link.encode())
           .replace(b"hinge", joint.encode()).replace(b'scale="2 3 4"', b'scale="-2 3 4"'))
    source = rig(xml=xml)
    robot = {
        "id": "robot", "asset": "robot", "position": [0, 0, 0],
        "rotation": [0, 0, 0], "joints": {joint: .4},
    }
    tool = {"id": "tool", "asset": "tool", "position": [0, 100, 0], "rotation": [0, 0, 0],
            "parentId": "robot", "linkId": link}
    files = {
        "robot": part("robot.zip", source),
        "tool": part("tool.glb", fixture("block")),
    }

    async def scenario():
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=module.app), base_url="http://local",
            headers={"X-API-Key": module.API_KEY},
        ) as client:
            response = await client.post(
                "/api/render/v1/rig", files={"file": part("robot.zip", source)},
            )
            result = response.json()
            assert result["code"] == 0, result
            assert link in result["data"]["links"]
            assert result["data"]["controls"][0]["name"] == joint
            for action, options in (
                ("preview-views", encoded([robot, tool], rigs=["robot"])),
                ("frame", encoded([robot, tool], rigs=["robot"], view="iso")),
            ):
                response = await client.post(
                    "/api/render/v1/" + action, files=files, data=options,
                )
                result = response.json()
                assert result["code"] == 0, result
                rasters = (result["data"]["views"] if action == "preview-views"
                           else {"image": result["data"]["image"]})
                if action == "preview-views":
                    assert tuple(rasters) == (
                        "iso", "front", "back", "left", "right", "top", "bottom",
                    )
                for raster in rasters.values():
                    png = Image.open(io.BytesIO(base64.b64decode(raster)))
                    assert png.format == "PNG"
                    assert png.getchannel("A").getbbox()
            response = await client.post(
                "/api/render/v1/export", files=files,
                data=encoded([robot, tool], rigs=["robot"]),
            )
            assert response.status_code == 200
            saved = read(response.content)
            assert len(saved.graph.nodes_geometry) == 4
            assert sum(len(mesh.faces) for mesh in saved.geometry.values()) == 48
            # Native identifiers keep their own envelope; ordinary scene
            # aliases remain short. Over-limit links/joints are still rejected.
            for invalid in (
                {**robot, "id": "x" * 65},
                {**robot, "joints": {joint + "x": .4}},
            ):
                response = await client.post(
                    "/api/render/v1/frame", files={"robot": files["robot"]},
                    data=encoded([invalid], rigs=["robot"], view="iso"),
                )
                assert response.json()["code"] == 422

    asyncio.run(scenario())
