"""Local GLB window-edit study: optional actual before/after VTK PNGs.

Run only against approved local demo models. No model export, upload, or source
modification. Output directory contains PNG evidence + JSON metrics, not GLBs.
"""
import argparse
import base64
import hashlib
import io
import json
import time
from pathlib import Path

import numpy as np
import trimesh as tm
from PIL import Image

from workshop_render.geometry.glb import posed, read
from workshop_render.geometry.glb_edit_study import _json
from workshop_render.geometry.glb_surface_edit_study import edit_surface_glb


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("fixtures", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--render", action="store_true")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    rows = []
    used_labels = set()
    try:
        for p in sorted(args.fixtures.rglob("model.glb")):
            data = p.read_bytes()
            s = tm.load_scene(p, process=False)
            lo, hi = s.bounds
            span = hi - lo
            a, b = lo + span * .22, lo + span * .78
            a[2], b[2] = lo[2] - span[2] * .1, hi[2] + span[2] * .1
            started = time.perf_counter()
            result = edit_surface_glb(data, cutter_min_m=a.tolist(), cutter_max_m=b.tolist())
            elapsed_ms = (time.perf_counter() - started) * 1000
            label = {312: "demo-machine", 2172: "demo-curved-robot"}.get(
                result.original_faces, f"demo-{result.original_faces}-triangles"
            )
            while label in used_labels:
                label += "-other"
            used_labels.add(label)
            source_scene = read(data)
            derived_scene = read(result.data)
            delta = np.array(result.result_anchor_m) - result.original_anchor_m
            row = {
                "label": label, "source_sha256": result.original_sha256,
                "derived_sha256": result.derived_sha256,
                "source_file_unchanged": hashlib.sha256(p.read_bytes()).hexdigest()
                == result.original_sha256,
                "original_faces": result.original_faces, "result_faces": result.result_faces,
                "source_area_m2": result.source_area_m2, "result_area_m2": result.result_area_m2,
                "edited_primitives": result.edited_primitives,
                "removed_primitives": result.removed_primitives,
                "unchanged_primitives": result.unchanged_primitives,
                "source_bytes": len(data), "result_bytes": len(result.data),
                "geometry_elapsed_ms": elapsed_ms, "cutter_min_m": a.tolist(),
                "cutter_max_m": b.tolist(), "reanchor_compensation_m": delta.tolist(),
                "image_sha256": result.image_sha256,
                "materials_equal": _json(data).get("materials") == _json(result.data).get("materials"),
            }
            assert row["source_file_unchanged"] and row["materials_equal"]
            if args.render:
                from workshop_render.renderer import render

                def pose(scene, translation_m):
                    return posed([({"id": "demo", "position": (translation_m * 1000).tolist(),
                                    "rotation": [0, 0, 0]}, scene)])
                first = render(pose(source_scene, np.zeros(3)), {"view": "front"})
                camera = {k: first[k] for k in ("view", "azimuth", "elevation", "span", "center")}
                second = render(pose(derived_scene, delta), camera)
                arrays = []
                for suffix, sample in (("before", first), ("after", second)):
                    png = base64.b64decode(sample["image"], validate=True)
                    arrays.append(np.asarray(Image.open(io.BytesIO(png)).convert("RGBA")))
                    name = f"{label}-{suffix}.png"
                    (args.output / name).write_bytes(png)
                    row[suffix + "_png"] = name
                    row[suffix + "_png_sha256"] = hashlib.sha256(png).hexdigest()
                diff = np.any(arrays[0] != arrays[1], axis=2)
                row["different_pixels_same_camera"] = int(diff.sum())
                row["image_size"] = [arrays[0].shape[1], arrays[0].shape[0]]
                assert diff.any(), "Cut has no visible change in compared VTK PNG"
            rows.append(row)
            print(json.dumps(row, ensure_ascii=True), flush=True)
    finally:
        if args.render:
            from workshop_render.renderer import close_window
            close_window()
    if not rows:
        raise SystemExit("No model.glb fixtures found")
    (args.output / "report.json").write_text(json.dumps(rows, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
