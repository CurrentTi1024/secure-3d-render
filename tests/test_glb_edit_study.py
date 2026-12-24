"""Fast, geometry-only feasibility tests; no Render route or external storage."""

import hashlib
import json
import struct

import numpy as np
import pytest
import trimesh as tm

from workshop_render.errors import InvalidInput
from workshop_render.geometry.glb_edit_study import (
    _closed_oriented,
    _encode,
    _json,
    _volume,
    edit_glb,
)


def box(center=(0, 0, 0), extents=(2, 2, 2), material=None):
    mesh = tm.creation.box(extents=extents)
    return _encode(mesh.vertices + np.array(center), mesh.faces, material)


def cut(source, mode, lo, hi):
    return edit_glb(source, mode=mode, cutter_min_m=lo, cutter_max_m=hi)


def rewrite_json(data, change):
    n = struct.unpack_from("<I", data, 12)[0]
    doc = json.loads(data[20 : 20 + n])
    change(doc)
    raw = json.dumps(doc, separators=(",", ":")).encode()
    raw += b" " * ((-len(raw)) % 4)
    tail = data[20 + n :]
    return (
        struct.pack("<4sIII4s", b"glTF", 2, 20 + len(raw) + len(tail), len(raw), b"JSON")
        + raw
        + tail
    )


def read_single(data):
    scene = tm.load_scene(
        file_obj=__import__("io").BytesIO(data),
        file_type="glb",
        process=False,
        allow_remote=False,
    )
    transform, key = scene.graph[scene.graph.nodes_geometry[0]]
    v = tm.transform_points(scene.geometry[key].vertices, transform)
    f = scene.geometry[key].faces
    return v, f


def test_rectangular_surface_window_removes_actual_intersection_not_entire_triangle():
    source = box()
    edited = cut(source, "surface_window", [-0.5, -0.5, 0.9], [0.5, 0.5, 1.1])
    assert edited.original_faces == 12
    assert edited.result_faces > 12
    assert edited.source_area_m2 == pytest.approx(24)
    assert edited.result_area_m2 == pytest.approx(23, abs=1e-6)
    assert edited.result_volume_m3 is None  # not pretending the cut is a solid
    assert edited.original_sha256 == hashlib.sha256(source).hexdigest()
    assert edited.derived_sha256 != edited.original_sha256
    assert edited.data == cut(source, "surface_window", [-0.5, -0.5, 0.9], [0.5, 0.5, 1.1]).data
    v, f = read_single(edited.data)
    assert not _closed_oriented(f)
    # No centroids of triangles lie inside the removed interior.
    centers = v[f].mean(axis=1)
    assert not np.any(
        np.all((centers > [-0.5, -0.5, 0.9]) & (centers < [0.5, 0.5, 1.1]), axis=1)
    )


@pytest.mark.parametrize(
    ("lo", "hi", "remaining", "area"),
    [
        ([-0.5, -0.5, -0.5], [0.5, 0.5, 0.5], 7.0, 30.0),  # internal cavity
        ([-0.5, -0.5, -1.5], [0.5, 0.5, 1.5], 6.0, 30.0),  # through-hole
        ([-0.5, -0.5, 0.5], [0.5, 0.5, 1.5], 7.5, 26.0),  # blind recess
        ([-1.5, -1.5, -1.5], [0, 1.5, 1.5], 4.0, 16.0),  # remove half
    ],
)
def test_closed_analytic_boolean(lo, hi, remaining, area):
    result = cut(box(), "solid_box", lo, hi)
    assert result.source_volume_m3 == pytest.approx(8)
    assert result.result_volume_m3 == pytest.approx(remaining)
    assert result.result_area_m2 == pytest.approx(area, abs=1e-6)
    v, f = read_single(result.data)
    assert _closed_oriented(f)
    assert _volume(v, f) == pytest.approx(remaining)
    assert result.data == cut(box(), "solid_box", lo, hi).data


def test_authored_origin_and_anchor_delta_and_uniform_pbr_preserved():
    material = {
        "name": "blue",
        "pbrMetallicRoughness": {
            "baseColorFactor": [0.1, 0.2, 0.9, 1],
            "metallicFactor": 0.3,
            "roughnessFactor": 0.4,
        },
        "doubleSided": True,
        "alphaMode": "OPAQUE",
    }
    source = box(center=(3, 4, 5), material=material)
    result = cut(source, "solid_box", [1.5, 2.5, 3.5], [3, 5.5, 6.5])
    v, _ = read_single(result.data)
    assert v.min(axis=0).tolist() == pytest.approx([3, 3, 4])
    assert v.max(axis=0).tolist() == pytest.approx([4, 5, 6])
    assert result.original_anchor_m == pytest.approx((3, 3, 5))
    assert result.result_anchor_m == pytest.approx((3.5, 3, 5))
    assert _json(result.data)["materials"] == [material]


def test_non_box_open_surface_can_be_clipped_without_fake_solid():
    # Tetrahedron with one face removed; slope gives nonzero 3D extents.
    v = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1]], dtype=float)
    f = np.array([[0, 2, 1], [0, 1, 3], [1, 2, 3]], dtype=np.int64)
    source = _encode(v, f, None)
    result = cut(source, "surface_window", [0.1, 0.1, 0.1], [0.6, 0.6, 0.6])
    assert 0 < result.result_area_m2 < result.source_area_m2
    assert result.result_volume_m3 is None
    with pytest.raises(InvalidInput, match="watertight"):
        cut(source, "solid_box", [0.1, 0.1, 0.1], [0.6, 0.6, 0.6])


def test_closed_non_box_surface_solid_mode_rejected_not_hollowed_incorrectly():
    m = tm.creation.icosahedron()
    source = _encode(m.vertices, m.faces, None)
    with pytest.raises(InvalidInput, match="axis-aligned boxes"):
        cut(source, "solid_box", [-0.2, -0.2, -0.2], [0.2, 0.2, 0.2])


@pytest.mark.parametrize(
    ("mode", "lo", "hi", "msg"),
    [
        ("surface_window", [-0.5, -0.5, -0.5], [0.5, 0.5, 0.5], "positive surface area"),
        ("surface_window", [-0.5, -0.5, 1], [0.5, 0.5, 2], "positive surface area"),  # tangent
        ("surface_window", [-2, -2, -2], [2, 2, 2], "whole model"),
        ("solid_box", [1, -0.5, -0.5], [2, 0.5, 0.5], "positive solid volume"),
        ("solid_box", [-2, -2, -2], [2, 2, 2], "whole model"),
        ("solid_box", [0, 0, 0], [0, 1, 1], "Invalid cutter"),
        ("solid_box", [0, 0, float("nan")], [1, 1, 1], "finite numeric triples"),
        ("solid_box", [False, 0, 0], [1, 1, 1], "finite numeric triples"),
        ("solid_box", [-1, -1, -1], [1 - 1e-5, 1, 1], "feature below study"),
    ],
)
def test_reversible_rejections(mode, lo, hi, msg):
    source = box()
    source_sha = hashlib.sha256(source).hexdigest()
    with pytest.raises(InvalidInput, match=msg):
        cut(source, mode, lo, hi)
    assert hashlib.sha256(source).hexdigest() == source_sha


@pytest.mark.parametrize("attribute", ["NORMAL", "TEXCOORD_0", "COLOR_0", "TANGENT"])
def test_no_silent_attribute_loss(attribute):
    source = rewrite_json(
        box(), lambda d: d["meshes"][0]["primitives"][0]["attributes"].update({attribute: 0})
    )
    with pytest.raises(InvalidInput, match="attributes unsupported"):
        cut(source, "surface_window", [-0.5, -0.5, 0.9], [0.5, 0.5, 1.1])


def test_reject_unsupported_material_and_multi_instance_and_urdf():
    source = box(
        material={
            "alphaMode": "BLEND",
            "pbrMetallicRoughness": {"baseColorFactor": [1, 1, 1, 0.5]},
        }
    )
    with pytest.raises(InvalidInput, match="Unsupported material"):
        cut(source, "surface_window", [-0.5, -0.5, 0.9], [0.5, 0.5, 1.1])

    def duplicate(d):
        d["nodes"].append({"mesh": 0})
        d["scenes"][0]["nodes"].append(1)

    source = rewrite_json(box(), duplicate)
    with pytest.raises(InvalidInput, match="one geometry instance"):
        cut(source, "surface_window", [-0.5, -0.5, 0.9], [0.5, 0.5, 1.1])
    with pytest.raises(InvalidInput):
        cut(
            b"<robot name='untouched'></robot>",
            "solid_box",
            [-0.5, -0.5, -0.5],
            [0.5, 0.5, 0.5],
        )


def test_derived_uses_existing_render_glb_reader_and_reports_reanchor_delta():
    from workshop_render.geometry.glb import read

    source = box(center=(3, 4, 5))
    result = cut(source, "solid_box", [1.5, 2.5, 3.5], [3, 5.5, 6.5])
    scene = read(result.data)
    np.testing.assert_allclose(scene.bounds, [[-0.5, 0, -1], [0.5, 2, 1]])
    # Existing reader rebases source & result. A future caller must apply this
    # transformed delta to maintain the original in-assembly instance location.
    delta = np.array(result.result_anchor_m) - result.original_anchor_m
    np.testing.assert_allclose(delta, [0.5, 0, 0])


def test_spherical_surface_window_works_without_claiming_boolean_solid():
    m = tm.creation.icosphere(subdivisions=1)
    source = _encode(m.vertices, m.faces, None)
    result = cut(source, "surface_window", [-0.6, -0.6, 0.5], [0.6, 0.6, 1.2])
    assert 0 < result.result_area_m2 < result.source_area_m2
    assert result.result_volume_m3 is None
