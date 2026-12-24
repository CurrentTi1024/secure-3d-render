"""Focused edge, repeated-edit, multi-view, and medium solid study tests."""

import hashlib
import io
import json
import math
import sys
import time
from pathlib import Path

import numpy as np
import trimesh as tm
from PIL import Image
from solid_prism_study import (
    SELECTS,
    source_manifold,
    subtract,
    textured_cabinet,
)

from workshop_render.errors import InvalidInput
from workshop_render.geometry.glb_manifold_study import _topology
from workshop_render.geometry.glb_surface_edit_study import (
    _json,
    _Writer,
    inspect_surface_source,
)
from workshop_render.surface_projection import canonical_frame


def enc(v, f, mat_override=None):
    doc = {
        "asset": {"version": "2.0"},
        "scene": 0,
        "scenes": [{"nodes": [0]}],
        "nodes": [{"mesh": 0}],
        "meshes": [{"primitives": []}],
        "materials": [
            {"name": "Wave texture", "pbrMetallicRoughness": {"baseColorTexture": {"index": 0}}}
        ],
        "images": [{"mimeType": "image/png"}],
        "textures": [{"source": 0}],
    }
    if mat_override:
        doc["materials"][0].update(mat_override)
    w = _Writer(doc)
    img = Image.new("RGB", (64, 64), (100, 170, 210))
    img.paste((220, 160, 50), (0, 0, 32, 32))
    b = io.BytesIO()
    img.save(b, format="PNG")
    doc["images"][0]["bufferView"] = w.view(b.getvalue())
    v = np.asarray(v, float)
    f = np.asarray(f, np.int64)
    n = v - v.mean(axis=0)
    n[np.linalg.norm(n, axis=1) < 1e-12] = [0, 0, 1]
    n /= np.linalg.norm(n, axis=1)[:, None]
    uv = (v[:, :2] - v[:, :2].min(axis=0)) / np.maximum(np.ptp(v[:, :2], axis=0), 1e-9)
    attr = {
        "POSITION": w.accessor(v, position=True),
        "NORMAL": w.accessor(n),
        "TEXCOORD_0": w.accessor(uv),
    }
    doc["meshes"][0]["primitives"].append(
        {"attributes": attr, "indices": w.accessor(f, index=True), "material": 0}
    )
    return w.finish()


def rejected(label, fn, expect=None):
    t = time.perf_counter()
    try:
        fn()
    except InvalidInput as e:
        if expect:
            assert expect in str(e), (label, str(e))
        row = {
            "case": label,
            "rejected": True,
            "reason": str(e),
            "seconds": time.perf_counter() - t,
        }
        print(json.dumps(row), flush=True)
        return row
    raise AssertionError("Unexpected acceptance: " + label)


def main(out):
    out = Path(out)
    rows = []
    box = tm.creation.box()
    v = np.asarray(box.vertices)
    f = np.asarray(box.faces)
    rows.append(rejected("open_shell", lambda: source_manifold(enc(v, f[:-1])), "watertight"))
    rows.append(
        rejected("duplicated_face", lambda: source_manifold(enc(v, np.vstack([f, f[0]]))))
    )
    rows.append(
        rejected(
            "reversed_shell",
            lambda: source_manifold(enc(v, f[:, ::-1])),
            "positive signed volume",
        )
    )
    v2 = np.vstack([v, v + [2.0, 0, 0]])
    f2 = np.vstack([f, f + len(v)])
    rows.append(
        rejected(
            "disconnected_shells",
            lambda: source_manifold(enc(v2, f2)),
            "Only one connected shell",
        )
    )
    v2 = np.vstack([v, v * 0.3])
    f2 = np.vstack([f, f[:, ::-1] + len(v)])
    rows.append(
        rejected(
            "nested_cavity_shell",
            lambda: source_manifold(enc(v2, f2)),
            "Only one connected shell",
        )
    )
    v2 = np.vstack([v, v + [0.3, 0, 0]])
    f2 = np.vstack([f, f + len(v)])
    rows.append(
        rejected(
            "overlapping_shells",
            lambda: source_manifold(enc(v2, f2)),
            "Overlapping or ambiguous",
        )
    )
    v2 = np.vstack([v, v + [1.0, 1.0, 1.0]])
    f2 = np.vstack([f, f + len(v)])
    rows.append(rejected("pinched_shells", lambda: source_manifold(enc(v2, f2)), "vertex link"))
    moved = v.copy()
    index = np.argmax(moved.sum(axis=1))
    moved[index, 2] = -0.9
    topo_v, topo_f, volume = _topology(moved, f)
    assert volume > 0  # baseline topology alone would accept
    rows.append(
        rejected(
            "connected_self_intersection",
            lambda: source_manifold(enc(moved, f)),
            "self-intersection",
        )
    )
    rows.append(
        rejected(
            "unsupported_alpha_material",
            lambda: source_manifold(enc(v, f, {"alphaMode": "BLEND"})),
            "opaque",
        )
    )
    data = textured_cabinet(two_materials=True)
    frame, _ = canonical_frame(
        inspect_surface_source(data), hashlib.sha256(data).hexdigest(), "front"
    )
    sel = {"shape": "polygon", "points": [[0.4, 0.4], [0.6, 0.6], [0.6, 0.4], [0.4, 0.6]]}
    rows.append(
        rejected(
            "bowtie_selection", lambda: subtract(data, sel, 100, False), "Self-intersecting"
        )
    )
    rows.append(
        rejected(
            "no_overlap",
            lambda: subtract(
                data, {"shape": "rectangle", "bbox": [0, 0, 0.02, 0.02]}, 100, False
            ),
            "no solid volume",
        )
    )
    rows.append(
        rejected(
            "full_removal",
            lambda: subtract(
                data, {"shape": "rectangle", "bbox": [0, 0, 1, 1]}, frame["depthMaxMm"], True
            ),
            "whole-solid",
        )
    )
    rows.append(
        rejected(
            "outer_extent_trim_anchor",
            lambda: subtract(
                data,
                {"shape": "rectangle", "bbox": [0.10, 0.05, 0.36, 0.95]},
                frame["depthMaxMm"],
                True,
            ),
            "Origin would change",
        )
    )
    first, one = subtract(data, SELECTS["rectangle"], 200, False)
    repeat_sel = {"shape": "rectangle", "bbox": [0.57, 0.55, 0.61, 0.63]}
    try:
        second, two = subtract(first, repeat_sel, 100, False)
        assert math.isclose(two["sourceVolumeM3"], one["resultVolumeM3"], rel_tol=1e-6)
        assert _json(first)["materials"] == _json(second)["materials"]
        rows.append({"case": "repeat_disjoint_cavity", "passed": True, **two})
        (out / "repeat-two.glb").write_bytes(second)
    except InvalidInput as e:
        rows.append({"case": "repeat_disjoint_cavity", "rejected": True, "reason": str(e)})
    try:
        three, res = subtract(first, SELECTS["rectangle"], 200, False)
        rows.append({"case": "repeat_same_noop", "unexpected_accepted": True, **res})
    except InvalidInput as e:
        rows.append({"case": "repeat_same_noop", "rejected": True, "reason": str(e)})
    for view in ("front", "back", "left", "right", "top", "bottom"):
        try:
            _, meta = subtract(
                data, {"shape": "rectangle", "bbox": [0.45, 0.45, 0.55, 0.55]}, 100, False, view
            )
            rows.append({"case": "view_" + view, "passed": True, **meta})
        except InvalidInput as e:
            rows.append({"case": "view_" + view, "rejected": True, "reason": str(e)})
    # Closed curved mesh, source surface varying normals + UV.
    for subdivisions in (2, 3):
        mesh = tm.creation.icosphere(subdivisions=subdivisions, radius=1.0)
        d = enc(mesh.vertices, mesh.faces)
        for shape in ("rectangle", "ellipse", "concave"):
            start = time.perf_counter()
            try:
                b, meta = subtract(d, SELECTS[shape], 400, False)
                rows.append(
                    {"case": f"sphere_{len(mesh.faces)}_{shape}", "passed": True, **meta}
                )
            except InvalidInput as e:
                rows.append(
                    {
                        "case": f"sphere_{len(mesh.faces)}_{shape}",
                        "rejected": True,
                        "reason": str(e),
                        "seconds": time.perf_counter() - start,
                    }
                )
            print(json.dumps(rows[-1]), flush=True)
    (out / "edge-report.json").write_text(json.dumps(rows, indent=2), encoding="utf-8")
    for row in rows:
        if row["case"].startswith("repeat") or row["case"].startswith("view"):
            print(json.dumps(row), flush=True)


if __name__ == "__main__":
    main(sys.argv[1])
