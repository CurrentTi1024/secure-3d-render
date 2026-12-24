"""Off-centre cuts avoid intended reference-origin movement on curved meshes."""

import copy
import json
import sys
import time
from pathlib import Path

import numpy as np
import trimesh as tm
from solid_prism_edge_study import enc
from solid_prism_study import m, subtract

from workshop_render.errors import InvalidInput


def main(out):
    rows = []
    shapes = {
        "rectangle": {"shape": "rectangle", "bbox": [0.54, 0.56, 0.62, 0.64]},
        "ellipse": {"shape": "ellipse", "bbox": [0.54, 0.56, 0.63, 0.64]},
        "concave": {
            "shape": "polygon",
            "points": [
                [0.54, 0.55],
                [0.63, 0.55],
                [0.63, 0.59],
                [0.58, 0.59],
                [0.58, 0.64],
                [0.54, 0.64],
            ],
        },
    }
    for sub in (2, 3):
        mesh = tm.creation.icosphere(subdivisions=sub, radius=1)
        d = enc(mesh.vertices, mesh.faces)
        for name, selection in shapes.items():
            t = time.perf_counter()
            try:
                blob, meta = subtract(d, selection, 400, False)
                again, _ = subtract(d, selection, 400, False)
                assert blob == again
                row = {
                    "case": f"sphere-{len(mesh.faces)}-{name}",
                    "passed": True,
                    "repeatByteIdentical": True,
                    **meta,
                }
                (Path(out) / f"sphere-{len(mesh.faces)}-{name}.glb").write_bytes(blob)
            except InvalidInput as exc:
                row = {
                    "case": f"sphere-{len(mesh.faces)}-{name}",
                    "rejected": True,
                    "reason": str(exc),
                    "seconds": time.perf_counter() - t,
                }
            rows.append(row)
            print(json.dumps(row), flush=True)
    # Actual concave L solid from native exact union; no geometry repair.
    solid = m.Manifold.cube((2.0, 1.0, 1.0)) + m.Manifold.cube((1.0, 2.0, 1.0))
    mesh = solid.to_mesh64()
    data = enc(np.asarray(mesh.vert_properties)[:, :3], np.asarray(mesh.tri_verts))
    for name, sel in shapes.items():
        # select the right-hand/lower arm of L near front, avoid void notch.
        p = copy.deepcopy(sel)
        if "bbox" in p:
            p["bbox"] = [p["bbox"][0], p["bbox"][1] + 0.12, p["bbox"][2], p["bbox"][3] + 0.12]
        else:
            p["points"] = [[x, y + 0.12] for x, y in p["points"]]
        try:
            b, r = subtract(data, p, 150, False)
            row = {"case": "L-solid-" + name, "passed": True, **r}
        except InvalidInput as ex:
            row = {"case": "L-solid-" + name, "rejected": True, "reason": str(ex)}
        rows.append(row)
        print(json.dumps(row), flush=True)
    (Path(out) / "curved-report.json").write_text(json.dumps(rows, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main(sys.argv[1])
