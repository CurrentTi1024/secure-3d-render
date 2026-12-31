"""Prism v2 projection, geometry invariants and compatibility (no production activation)."""

import hashlib
import json
import math

import numpy as np
import pytest
from test_glb_surface_edit_study import fixture

from workshop_render.errors import InvalidInput
from workshop_render.geometry.glb import read
from workshop_render.geometry.glb_surface_edit_study import (
    _bin,
    _image_bytes,
    _json,
    _primitive_arrays,
    _Writer,
    edit_prism_glb,
    inspect_surface_source,
)
from workshop_render.geometry.prism_cut import (
    PrismCutter,
    build_cutter,
    convex_cells,
    cut_triangle,
    planes,
    signed_area,
)
from workshop_render.surface_edit import (
    ALGORITHM_V2,
    SurfaceChildUnavailable,
    _validate_frame_meta,
    validate,
)
from workshop_render.surface_edit_worker import run
from workshop_render.surface_projection import canonical_frame

ORTHO = ("front", "back", "left", "right", "top", "bottom")
BASE = {"shape": "rectangle", "bbox": [0.40, 0.40, 0.60, 0.60]}


def make_opts(data, frame, selection, through=False, depth=None, view="iso"):
    return dict(
        algorithm=ALGORITHM_V2,
        sourceSha256=hashlib.sha256(data).hexdigest(),
        selectionView=frame["view"],
        projectionId=frame["projectionId"],
        selection=selection,
        depthMm=frame["depthMaxMm"] if through else depth or 100.0,
        through=through,
        view=view,
    )


def cube():
    doc = {
        "asset": {"version": "2.0"},
        "scene": 0,
        "scenes": [{"nodes": [0]}],
        "nodes": [{"mesh": 0, "translation": [0.15, 0.2, 0.3]}],
        "meshes": [{"primitives": []}],
    }
    w = _Writer(doc)
    p = np.array([[x, y, z] for x in (-1, 1) for y in (0, 2) for z in (-0.5, 0.5)], float)
    t = np.array(
        [
            [0, 1, 3],
            [0, 3, 2],
            [4, 6, 7],
            [4, 7, 5],
            [0, 4, 5],
            [0, 5, 1],
            [2, 3, 7],
            [2, 7, 6],
            [0, 2, 6],
            [0, 6, 4],
            [1, 5, 7],
            [1, 7, 3],
        ]
    )
    doc["meshes"][0]["primitives"].append(
        {
            "attributes": {"POSITION": w.accessor(p, position=True)},
            "indices": w.accessor(t, index=True),
        }
    )
    return w.finish()


def check_cutter(data, frame, selection, through, depth):
    cutter = build_cutter(frame, selection, depth, through)
    r = edit_prism_glb(data, cutter=cutter, source_face_limit=10000, result_face_limit=100000)
    assert r.result_area_m2 < r.source_area_m2
    assert r.original_sha256 == hashlib.sha256(data).hexdigest()
    assert r.derived_sha256 == hashlib.sha256(r.data).hexdigest()
    assert np.allclose(r.original_anchor_m, r.result_anchor_m, atol=1e-8, rtol=0)
    assert read(r.data).extents is not None
    return r


@pytest.mark.parametrize("view", ORTHO)
@pytest.mark.parametrize(
    "shape",
    [
        BASE,
        {"shape": "ellipse", "bbox": [0.42, 0.41, 0.58, 0.59]},
        {
            "shape": "polygon",
            "points": [[0.4, 0.4], [0.6, 0.4], [0.6, 0.5], [0.5, 0.5], [0.5, 0.6], [0.4, 0.6]],
        },
    ],
)
@pytest.mark.parametrize("through", [False, True])
def test_all_faces_shapes_depths(view, shape, through):
    data = cube()
    cap = inspect_surface_source(data)
    frame, _ = canonical_frame(cap, hashlib.sha256(data).hexdigest(), view)
    opts = make_opts(data, frame, shape, through)
    validate(opts, "surface-cut-preview")
    r = check_cutter(data, frame, shape, through, opts["depthMm"])
    # Compare against halfspace prism silhouette area; chosen region small
    # enough to not interact with other cube sides. Through removes two faces.
    cutter = build_cutter(frame, shape, opts["depthMm"], through)
    if shape["shape"] == "rectangle":
        chosen = (
            (shape["bbox"][2] - shape["bbox"][0])
            * frame["spanM"]
            * 1000
            / 700
            * ((shape["bbox"][3] - shape["bbox"][1]) * frame["spanM"])
        )
        assert math.isclose(
            r.source_area_m2 - r.result_area_m2, chosen * (2 if through else 1), abs_tol=1e-6
        )
    elif shape["shape"] == "polygon":
        chosen = abs(signed_area(np.array(shape["points"]))) * frame["spanM"] ** 2 * 1000 / 700
        assert math.isclose(
            r.source_area_m2 - r.result_area_m2, chosen * (2 if through else 1), abs_tol=1e-6
        )
    else:
        assert cutter.cells and len(cutter.cells[0]) >= 18


@pytest.mark.parametrize(
    "shape",
    [
        BASE,
        {"shape": "ellipse", "bbox": [0.4, 0.38, 0.6, 0.62]},
        {
            "shape": "polygon",
            "points": [[0.4, 0.4], [0.6, 0.4], [0.6, 0.5], [0.5, 0.5], [0.5, 0.6], [0.4, 0.6]],
        },
    ],
)
def test_material_uv_digest_and_shared_transform(shape):
    data, img = fixture(shared=True)
    cap = inspect_surface_source(data)
    frame, _ = canonical_frame(cap, hashlib.sha256(data).hexdigest(), "front")
    # This shared fixture was translated in +X and +Z. Use central source
    # model through all extents and confirm deterministic writer behavior.
    opts = make_opts(data, frame, shape, True)
    cutter = build_cutter(frame, shape, opts["depthMm"], True)
    a = edit_prism_glb(data, cutter=cutter, source_face_limit=10000, result_face_limit=100000)
    b = edit_prism_glb(
        data,
        cutter=build_cutter(frame, shape, opts["depthMm"], True),
        source_face_limit=10000,
        result_face_limit=100000,
    )
    assert a.data == b.data and a.derived_sha256 == b.derived_sha256
    doc = _json(a.data)
    raw = _bin(a.data)
    assert doc["materials"] == _json(data)["materials"]
    assert _image_bytes(doc, raw, doc["images"][0]) == img
    for node in doc["nodes"]:
        if "mesh" not in node:
            continue
        for prim in doc["meshes"][node["mesh"]]["primitives"]:
            attrs, _ = _primitive_arrays(doc, raw, prim)
            if prim.get("material") == 0:
                np.testing.assert_allclose(
                    attrs["TEXCOORD_0"], (attrs["POSITION"][:, :2] + 1) / 2, atol=1e-6
                )
                np.testing.assert_allclose(
                    np.linalg.norm(attrs["NORMAL"], axis=1), 1, atol=1e-6
                )


@pytest.mark.parametrize(
    "bad",
    [
        {"shape": "rectangle", "bbox": [0.8, 0.2, 0.2, 0.5]},
        {"shape": "ellipse", "bbox": [0, 0, True, 1]},
        {"shape": "polygon", "points": [[0, 0], [0.5, 0]]},
        {"shape": "polygon", "points": [[0, 0], [1, 0], [0, 1]] * 22},
        {"shape": "polygon", "points": [[0, 0], [1, 0], [0, float("nan")]]},
        {"shape": "rectangle", "bbox": [0, 0, 1, 1], "world": [0, 0, 0]},
    ],
)
def test_invalid_wire_shapes(bad):
    data = cube()
    frame, _ = canonical_frame(
        inspect_surface_source(data), hashlib.sha256(data).hexdigest(), "front"
    )
    with pytest.raises(InvalidInput):
        validate(make_opts(data, frame, bad), "surface-cut-preview")


@pytest.mark.parametrize(
    "points",
    [
        [[0.2, 0.2], [0.6, 0.6], [0.6, 0.2], [0.2, 0.6]],
        [[0.2, 0.2], [0.6, 0.2], [0.8, 0.2]],
        [[0.2, 0.2], [0.6, 0.2], [0.6, 0.2], [0.2, 0.6]],
    ],
)
def test_polygon_invalid_geometry(points):
    data = cube()
    frame, _ = canonical_frame(
        inspect_surface_source(data), hashlib.sha256(data).hexdigest(), "front"
    )
    with pytest.raises(InvalidInput):
        build_cutter(frame, {"shape": "polygon", "points": points}, 100, False)


def test_depth_projection_and_frame_tamper():
    data = cube()
    digest = hashlib.sha256(data).hexdigest()
    cap = inspect_surface_source(data)
    frame, _ = canonical_frame(cap, digest, "front")
    source = {"algorithm": ALGORITHM_V2, "sourceSha256": digest, "view": "front"}
    validate(source, "surface-cut-source")
    _validate_frame_meta(frame, source, 10000)
    for key, val in [
        ("projectionId", "0" * 64),
        ("spanM", frame["spanM"] + 0.1),
        ("width", 999),
        ("right", [-1, 0, 0]),
        ("view", "right"),
    ]:
        with pytest.raises(SurfaceChildUnavailable):
            _validate_frame_meta({**frame, key: val}, source, 10000)
    for depth, through in [(0.09, False), (frame["depthMaxMm"] + 0.01, False), (100, True)]:
        with pytest.raises(InvalidInput):
            build_cutter(frame, BASE, depth, through)
    build_cutter(frame, BASE, 0.1, False)


def test_prism_internal_diagonal_and_budgets(monkeypatch):
    p, cells, lo, hi = planes(
        [
            [-0.54, -0.42],
            [0.48, -0.42],
            [0.48, -0.10],
            [-0.12, -0.10],
            [-0.12, 0.44],
            [-0.54, 0.44],
        ],
        -0.1,
        1.1,
    )
    ids = convex_cells(p)[0]
    n = len(p)
    i, j = next((i, j) for i, j in zip(ids, ids[1:] + ids[:1]) if (j - i) % n != 1)
    u = (p[i] + p[j]) / 2
    v = 0.6 * p[i] + 0.4 * p[j]
    tri = np.array([[*u, 0.2], [*v, 0.2], [*u, 0.7]])
    _, removed = cut_triangle(tri, cells)
    assert math.isclose(
        removed, np.linalg.norm(np.cross(tri[1] - tri[0], tri[2] - tri[0])) / 2, abs_tol=1e-8
    )
    cutter = PrismCutter(np.eye(3), cells, lo, hi)
    monkeypatch.setattr("workshop_render.geometry.prism_cut.MAX_PLANE_WORK", 1)
    with pytest.raises(InvalidInput, match="work budget"):
        cutter.classify(tri[None, :])


@pytest.mark.parametrize("extension", [None, "KHR_materials_unlit", "KHR_materials_pbrSpecularGlossiness"])
def test_worker_source_preview_and_replay(tmp_path, monkeypatch, extension):
    from PIL import Image

    data = cube()
    if extension:
        from workshop_render.geometry.preview_compat import _pack, _parse

        doc, raw = _parse(data)
        doc["extensionsUsed"] = [extension]
        value = {"diffuseFactor": [0.8, 0.1, 0.2, 1]} if extension == "KHR_materials_pbrSpecularGlossiness" else {}
        doc["materials"] = [{"extensions": {extension: value}}]
        doc["meshes"][0]["primitives"][0]["material"] = 0
        data = _pack(doc, raw)
    digest = hashlib.sha256(data).hexdigest()
    monkeypatch.setenv("RENDER_DEVICE", "auto")
    (tmp_path / "source.glb").write_bytes(data)

    def request(action, opts, work=tmp_path):
        (work / "options.json").write_text(json.dumps(opts), encoding="utf-8")
        return run(action, work)

    assert (
        request(
            "surface-cut-source",
            {"algorithm": ALGORITHM_V2, "sourceSha256": digest, "view": "front"},
        )
        == 0
    )
    frame = json.loads((tmp_path / "metadata.json").read_text())
    with Image.open(tmp_path / "source-preview.png") as im:
        assert im.size == (1000, 700)
    opts = make_opts(
        data, frame, {"shape": "ellipse", "bbox": [0.4, 0.4, 0.6, 0.6]}, False, 100
    )
    assert request("surface-cut-preview", opts) == 0
    meta = json.loads((tmp_path / "metadata.json").read_text())
    original_derived = (tmp_path / "derived.glb").read_bytes()
    assert _json(original_derived).get("materials") == _json(data).get("materials")
    with Image.open(tmp_path / "preview.png") as im:
        assert im.size == (1000, 700)
    assert request("surface-cut-preview", {**opts, "projectionId": "0" * 64}) == 2
    derive = {k: v for k, v in opts.items() if k != "view"}
    derive["expectedDerivedSha256"] = meta["derivedSha256"]
    assert request("surface-cut-derive", derive) == 0
    assert original_derived == (tmp_path / "derived.glb").read_bytes()
