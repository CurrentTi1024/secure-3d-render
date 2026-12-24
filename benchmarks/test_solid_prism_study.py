"""Optional research tests; run separately using approved Manifold3D 3.5.4."""

import hashlib
import math

import numpy as np
import pytest
import trimesh as tm

try:
    from solid_prism_study import SELECTS, source_manifold, subtract, textured_cabinet
except ModuleNotFoundError as exc:
    if exc.name != "manifold3d":
        raise
    pytest.skip(
        "Optional study-only manifold3d dependency unavailable", allow_module_level=True
    )

from solid_prism_edge_study import enc

from workshop_render.errors import InvalidInput
from workshop_render.geometry.glb_surface_edit_study import inspect_surface_source
from workshop_render.surface_projection import canonical_frame


@pytest.fixture(scope="module")
def cabinet():
    return textured_cabinet(two_materials=True)


@pytest.mark.parametrize("shape", list(SELECTS))
@pytest.mark.parametrize("through", [False, True])
def test_volume_and_material_provenance(cabinet, shape, through):
    original_sha = hashlib.sha256(cabinet).hexdigest()
    frame, _ = canonical_frame(inspect_surface_source(cabinet), original_sha, "front")
    depth = frame["depthMaxMm"] if through else 200.0
    b, r = subtract(cabinet, SELECTS[shape], depth, through)
    repeated, _ = subtract(cabinet, SELECTS[shape], depth, through)
    assert b == repeated
    assert hashlib.sha256(cabinet).hexdigest() == original_sha
    assert math.isclose(
        r["removedM3"], r["profileAreaM2"] * depth / 1000, abs_tol=2e-7, rel_tol=1e-6
    )
    assert r["sourceFaceProvenanceChecked"] > 0 and r["wallFaces"] > 0
    assert r["imageShaPreserved"] and r["materialPreserved"]
    assert np.allclose(r["anchorDeltaM"], 0, atol=1e-8)


@pytest.mark.parametrize("view", ["front", "back", "left", "right", "top", "bottom"])
def test_six_orthographic_views(cabinet, view):
    selection = {"shape": "rectangle", "bbox": [0.47, 0.47, 0.53, 0.53]}
    _, r = subtract(cabinet, selection, 100, False, view)
    assert math.isclose(r["removedM3"], r["profileAreaM2"] * 0.1, abs_tol=2e-7, rel_tol=1e-6)


@pytest.mark.parametrize(
    "defect", ["open", "duplicate", "reversed", "disconnected", "self-intersection", "alpha"]
)
def test_invalid_topology_is_rejected(defect):
    box = tm.creation.box()
    v, f = np.asarray(box.vertices), np.asarray(box.faces)
    material = None
    if defect == "open":
        f = f[:-1]
    elif defect == "duplicate":
        f = np.vstack([f, f[:1]])
    elif defect == "reversed":
        f = f[:, ::-1]
    elif defect == "disconnected":
        f = np.vstack([f, f + len(v)])
        v = np.vstack([v, v + [2, 0, 0]])
    elif defect == "self-intersection":
        v = v.copy()
        v[np.argmax(v.sum(axis=1)), 2] = -0.9
    else:
        material = {"alphaMode": "BLEND"}
    with pytest.raises(InvalidInput):
        source_manifold(enc(v, f, material))


def test_no_overlap_rejected(cabinet):
    with pytest.raises(InvalidInput, match="no solid volume"):
        subtract(cabinet, {"shape": "rectangle", "bbox": [0, 0, 0.02, 0.02]}, 100, False)
