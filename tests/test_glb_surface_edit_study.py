"""Multi-primitive textured/color window clipping and node-instance regressions."""

import hashlib
import io

import numpy as np
import pytest
from PIL import Image

from workshop_render.errors import InvalidInput
from workshop_render.geometry.glb import read
from workshop_render.geometry.glb_edit_study import _json
from workshop_render.geometry.glb_surface_edit_study import (
    _bin,
    _image_bytes,
    _primitive_arrays,
    _Writer,
    edit_surface_glb,
)


def fixture(shared=False, bad_attr=False, color_integer=False):
    # Two squares, parallel in local XY; first uses a real image and affine
    # UV/vertex color fields, second another opaque uniform PBR material.
    meta = {
        "asset": {"version": "2.0"},
        "scene": 0,
        "scenes": [{"nodes": [0, 1] if shared else [0]}],
        "nodes": [{"mesh": 0}, {"mesh": 0, "translation": [3, 0, 2]}]
        if shared
        else [{"mesh": 0}],
        "meshes": [
            {
                "name": "two primitives",
                "extras": {"generatedShape": "fixture"},
                "primitives": [],
            }
        ],
        "materials": [
            {"name": "checker", "pbrMetallicRoughness": {"baseColorTexture": {"index": 0}}},
            {"name": "blue", "pbrMetallicRoughness": {"baseColorFactor": [0.1, 0.2, 0.9, 1]}},
        ],
        "images": [{"mimeType": "image/png"}],
        "textures": [{"source": 0}],
        "samplers": [{"magFilter": 9729}],
    }
    writer = _Writer(meta)
    img = Image.new("RGB", (8, 8), (255, 0, 0))
    img.paste((0, 255, 0), (4, 0, 8, 4))
    img.paste((0, 0, 255), (0, 4, 4, 8))
    img.paste((255, 255, 0), (4, 4, 8, 8))
    stream = io.BytesIO()
    img.save(stream, format="PNG")
    original_pixels = stream.getvalue()
    meta["images"][0]["bufferView"] = writer.view(original_pixels)
    p = np.asarray([[-1, -1, 0], [1, -1, 0], [1, 1, 0], [-1, 1, 0]], dtype=float)
    faces = np.array([[0, 1, 2], [0, 2, 3]], dtype=np.int64)
    uv = (p[:, :2] + 1) / 2
    normals = np.asarray([[0, 0, 1], [0, 0.6, 0.8], [0.6, 0, 0.8], [0, 0, 1]], dtype=float)
    attrs = {
        "POSITION": writer.accessor(p, position=True),
        "NORMAL": writer.accessor(normals),
        "TEXCOORD_0": writer.accessor(uv),
    }
    if color_integer:
        colors = (np.column_stack([uv, np.ones(4) * 0.25, np.ones(4)]) * 255).astype("uint8")
        attrs["COLOR_0"] = len(meta["accessors"])
        meta["accessors"].append(
            {
                "bufferView": writer.view(colors.tobytes(), 34962),
                "componentType": 5121,
                "normalized": True,
                "count": 4,
                "type": "VEC4",
            }
        )
    else:
        attrs["COLOR_0"] = writer.accessor(np.column_stack([uv, np.ones(4) * 0.25, np.ones(4)]))
    if bad_attr:
        attrs["TANGENT"] = writer.accessor(np.tile([1, 0, 0, 1], (4, 1)))
    meta["meshes"][0]["primitives"].append(
        {
            "attributes": attrs,
            "indices": writer.accessor(faces, index=True),
            "material": 0,
            "mode": 4,
        }
    )
    meta["meshes"][0]["primitives"].append(
        {
            "attributes": {"POSITION": writer.accessor(p + [0, 0, 1], position=True)},
            "indices": writer.accessor(faces, index=True),
            "material": 1,
        }
    )
    return writer.finish(), original_pixels


def cut(data, lo=(-0.5, -0.5, -0.1), hi=(0.5, 0.5, 0.1)):
    return edit_surface_glb(data, cutter_min_m=list(lo), cutter_max_m=list(hi))


@pytest.mark.parametrize("color_integer", [False, True])
def test_texture_bytes_material_bindings_and_barycentric_attributes_preserved(color_integer):
    data, image = fixture(color_integer=color_integer)
    out = cut(data)
    assert out.original_faces == 4 and out.result_faces > 4
    assert out.source_area_m2 == pytest.approx(8)
    assert out.result_area_m2 == pytest.approx(7, abs=1e-6)
    assert out.edited_primitives == 1 and out.unchanged_primitives == 1
    assert out.removed_primitives == 0
    assert out.original_sha256 == hashlib.sha256(data).hexdigest()
    assert out.data == cut(data).data
    doc = _json(out.data)
    assert doc["materials"] == _json(data)["materials"]
    assert [p["material"] for p in doc["meshes"][0]["primitives"]] == [0, 1]
    assert _image_bytes(doc, _bin(out.data), doc["images"][0]) == image
    assert out.image_sha256 == (hashlib.sha256(image).hexdigest(),)
    a, f = _primitive_arrays(doc, _bin(out.data), doc["meshes"][0]["primitives"][0])
    assert len(a["POSITION"]) > 4
    np.testing.assert_allclose(a["TEXCOORD_0"], (a["POSITION"][:, :2] + 1) / 2, atol=1e-7)
    np.testing.assert_allclose(a["COLOR_0"][:, :2], a["TEXCOORD_0"], atol=1e-7)
    np.testing.assert_allclose(
        a["COLOR_0"][:, 2], 63 / 255 if color_integer else 0.25, atol=1e-7
    )
    np.testing.assert_allclose(np.linalg.norm(a["NORMAL"], axis=1), 1, atol=1e-7)
    # No unreferenced source geometry buffer views remain.
    used = {a["bufferView"] for a in doc["accessors"]} | {
        i["bufferView"] for i in doc["images"]
    }
    assert used == set(range(len(doc["bufferViews"])))
    assert len(read(out.data).graph.nodes_geometry) == 2


def test_shared_mesh_occurrences_edited_independently_and_transforms_preserved():
    data, _ = fixture(shared=True)
    out = cut(data)
    doc = _json(out.data)
    assert len(doc["meshes"]) == 2
    assert doc["nodes"][0]["mesh"] != doc["nodes"][1]["mesh"]
    assert doc["nodes"][1]["translation"] == [3, 0, 2]
    assert out.source_area_m2 == pytest.approx(16)
    assert out.result_area_m2 == pytest.approx(15)
    assert out.edited_primitives == 1 and out.unchanged_primitives == 3
    for p in doc["meshes"][doc["nodes"][1]["mesh"]]["primitives"]:
        assert len(_primitive_arrays(doc, _bin(out.data), p)[1]) == 2


def test_completely_removed_primitive_does_not_drop_sibling():
    # Two instances preserve 3D extents when the first primitive is removed.
    data, _ = fixture(shared=True)
    result = cut(data, [-1.1, -1.1, -0.1], [1.1, 1.1, 0.1])
    assert result.removed_primitives == 1 and result.unchanged_primitives == 3
    assert result.result_faces == 6
    assert result.result_area_m2 == pytest.approx(12)
    assert [p["material"] for p in _json(result.data)["meshes"][0]["primitives"]] == [1]


def test_unsupported_tangent_rejected_instead_of_losing_attribute():
    data, _ = fixture(bad_attr=True)
    with pytest.raises(InvalidInput, match="Unsupported attribute.*TANGENT"):
        cut(data)


@pytest.mark.parametrize(
    "lo,hi,msg",
    [
        ([-0.5, -0.5, 0], [0.5, 0.5, 0.1], "positive surface area"),
        ([5, 5, 5], [6, 6, 6], "positive surface area"),
        ([-2, -2, -2], [2, 2, 2], "whole model"),
    ],
)
def test_touch_disjoint_and_complete_removal_fail_closed(lo, hi, msg):
    data, _ = fixture()
    with pytest.raises(InvalidInput, match=msg):
        cut(data, lo, hi)


def test_vectorized_classifier_bypasses_inside_outside_and_touch(monkeypatch):
    import workshop_render.geometry.glb_surface_edit_study as study

    positions = np.array(
        [
            [2, 2, 0],
            [3, 2, 0],
            [2, 3, 0],  # outside
            [-0.2, -0.2, 0],
            [0.2, -0.2, 0],
            [0, 0.2, 0],  # inside
            [-1, 0, 0],
            [1, 0, 0],
            [0, 1, 0],  # boundary
            [-0.4, -0.4, 0.5],
            [0.4, -0.4, 0.5],
            [0, 0.4, 0.5],  # exactly touching Z upper
        ],
        dtype=float,
    )
    normals = np.tile([0.0, 0.0, 1.0], (len(positions), 1))
    faces = np.arange(len(positions)).reshape(-1, 3)
    calls = []
    real_cut = study._cut_triangle

    def counted(tri, lo, hi):
        calls.append(tri.copy())
        return real_cut(tri, lo, hi)

    monkeypatch.setattr(study, "_cut_triangle", counted)
    out, inds, a0, a1, changed = study._clip_primitive(
        {"POSITION": positions, "NORMAL": normals},
        faces,
        positions,
        np.array([-0.5, -0.5, -0.5]),
        np.array([0.5, 0.5, 0.5]),
        [0],
        100,
    )
    assert len(calls) == 1
    np.testing.assert_array_equal(calls[0], positions[faces[2]])
    np.testing.assert_array_equal(out["POSITION"][inds[0]], positions[faces[0]])
    np.testing.assert_array_equal(out["POSITION"][inds[1]], positions[faces[3]])
    assert changed and 0 < a1 < a0


def test_boundary_candidate_budget_rejects_before_expensive_clipping(monkeypatch):
    import workshop_render.geometry.glb_surface_edit_study as study

    data, _ = fixture(shared=True)
    monkeypatch.setattr(study, "MAX_BOUNDARY_FACES", 1)

    def fail(*args):
        pytest.fail("Expensive clip called despite exceeded boundary budget")

    monkeypatch.setattr(study, "_cut_triangle", fail)
    with pytest.raises(InvalidInput, match="boundary clipping budget exceeded"):
        cut(data)


def test_experiment_limit_never_implicitly_exceeds_conservative_default():
    data, _ = fixture()
    with pytest.raises(InvalidInput, match="Invalid experimental source face limit"):
        edit_surface_glb(
            data,
            cutter_min_m=[-0.5, -0.5, -0.1],
            cutter_max_m=[0.5, 0.5, 0.1],
            experimental_face_limit=1_000_001,
        )
    with pytest.raises(InvalidInput, match="Triangle budget exceeded"):
        edit_surface_glb(
            data,
            cutter_min_m=[-0.5, -0.5, -0.1],
            cutter_max_m=[0.5, 0.5, 0.1],
            experimental_face_limit=1,
        )


def test_real_large_boundary_budget_with_overlapping_triangles(monkeypatch):
    import workshop_render.geometry.glb_surface_edit_study as study

    p = np.array([[-1, 0, 0], [1, 0, 0], [0, 1, 0]], dtype=float)
    faces = np.tile([0, 1, 2], (study.MAX_BOUNDARY_FACES + 1, 1))
    monkeypatch.setattr(
        study, "_cut_triangle", lambda *args: pytest.fail("Boundary budget not enforced")
    )
    with pytest.raises(InvalidInput, match="boundary clipping budget exceeded"):
        study._clip_primitive(
            {"POSITION": p},
            faces,
            p,
            np.array([-0.5, -0.5, -0.5]),
            np.array([0.5, 0.5, 0.5]),
            [0],
            100_000,
        )


def test_capability_reports_exact_authored_bounds_for_shared_transformed_instances():
    from workshop_render.geometry.glb_surface_edit_study import inspect_surface_source

    data, _ = fixture(shared=True, color_integer=True)
    stats = inspect_surface_source(data)
    assert stats == {
        "sourceFaces": 8,
        "boundsMinM": [-1.0, -1.0, 0.0],
        "boundsMaxM": [4.0, 1.0, 3.0],
    }


def test_capability_rejects_unsupported_tangent_instead_of_bounds_only():
    from workshop_render.geometry.glb_surface_edit_study import inspect_surface_source

    data, _ = fixture(bad_attr=True)
    with pytest.raises(InvalidInput, match="Unsupported attribute.*TANGENT"):
        inspect_surface_source(data)


def test_capability_rejects_zero_area_faces_and_out_of_range():
    from workshop_render.geometry.glb_edit_study import _encode
    from workshop_render.geometry.glb_surface_edit_study import inspect_surface_source

    points = np.array([[0.0, 0.0, 0.0], [1.0, 1.0, 1.0], [2.0, 2.0, 2.0], [1.0, 0.0, 1.0]])
    with pytest.raises(InvalidInput, match="Degenerate authored face"):
        inspect_surface_source(_encode(points, np.array([[0, 1, 2], [0, 1, 3]]), None))
    with pytest.raises(InvalidInput, match="outside bounded"):
        inspect_surface_source(_encode(points + 25, np.array([[0, 1, 3], [1, 2, 3]]), None))


def test_capability_rejects_unused_vertex_if_bounds_disagree_with_renderer():
    from workshop_render.geometry.glb_edit_study import _encode
    from workshop_render.geometry.glb_surface_edit_study import inspect_surface_source

    p = np.array(
        [[0.0, 0.0, 0.0], [1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0], [11.0, 11.0, 11.0]]
    )
    f = np.array([[0, 1, 2], [0, 1, 3]])
    with pytest.raises(InvalidInput, match="bounds disagree"):
        inspect_surface_source(_encode(p, f, None))


def test_capability_through_depth_requires_outside_padding_not_rounded_touch():
    from workshop_render.geometry.glb_surface_edit_study import inspect_surface_source

    data, _ = fixture()
    bounds = inspect_surface_source(data)
    zmin, zmax = bounds["boundsMinM"][2], bounds["boundsMaxM"][2]
    with pytest.raises(InvalidInput, match="positive surface area"):
        cut(data, [-0.5, -0.5, zmin], [0.5, 0.5, zmax])
    out = cut(data, [-0.5, -0.5, zmin - 0.001], [0.5, 0.5, zmax + 0.001])
    assert out.result_area_m2 == pytest.approx(6.0)


def test_private_result_face_limit_rejects_output_growth():
    data, _ = fixture()
    with pytest.raises(InvalidInput, match="[Ff]ace budget"):
        edit_surface_glb(
            data,
            cutter_min_m=[-0.25, -0.25, -0.2],
            cutter_max_m=[0.25, 0.25, 1.2],
            result_face_limit=4,
        )


@pytest.mark.parametrize("extension,value", [
    ("KHR_materials_unlit", {}),
    ("KHR_materials_clearcoat", {"clearcoatFactor": 0.4, "clearcoatTexture": {"index": 0}}),
    ("KHR_materials_specular", {"specularFactor": 0.8, "specularTexture": {"index": 0}}),
    ("KHR_materials_pbrSpecularGlossiness", {"diffuseFactor": [1, 1, 1, 1], "diffuseTexture": {"index": 0}}),
])
def test_optional_material_extension_surface_cut_preserves_source_and_output(extension, value):
    from workshop_render.geometry.glb_surface_edit_study import inspect_surface_source
    from workshop_render.geometry.preview_compat import _pack, _parse

    base, image = fixture(shared=True)
    doc, binary = _parse(base)
    doc["extensionsUsed"] = [extension]
    doc["materials"][0]["extensions"] = {extension: value}
    source = _pack(doc, binary)
    cap = inspect_surface_source(source)
    assert cap["sourceFaces"] == 8
    out = cut(source)
    derived = _json(out.data)
    assert out.original_sha256 == hashlib.sha256(source).hexdigest()
    assert out.data == cut(source).data
    assert derived["extensionsUsed"] == [extension]
    assert derived["materials"] == doc["materials"]
    assert derived["textures"] == doc["textures"]
    assert derived["samplers"] == doc["samplers"]
    assert _image_bytes(derived, _bin(out.data), derived["images"][0]) == image
    assert out.source_area_m2 == pytest.approx(16)
    assert out.result_area_m2 == pytest.approx(15)


def test_required_or_non_material_extensions_still_rejected():
    from workshop_render.geometry.glb_surface_edit_study import inspect_surface_source
    from workshop_render.geometry.preview_compat import _pack, _parse

    base, _ = fixture(shared=True)
    doc, binary = _parse(base)
    ext = "KHR_materials_unlit"
    doc["extensionsUsed"] = [ext]
    doc["materials"][0]["extensions"] = {ext: {}}
    doc["extensionsRequired"] = [ext]
    with pytest.raises(InvalidInput, match="unsupported extensions"):
        inspect_surface_source(_pack(doc, binary))
    del doc["extensionsRequired"]
    del doc["materials"][0]["extensions"]
    doc["nodes"][0]["extensions"] = {ext: {}}
    with pytest.raises(InvalidInput, match="unsupported extensions"):
        inspect_surface_source(_pack(doc, binary))
