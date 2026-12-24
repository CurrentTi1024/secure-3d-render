"""Offline, per-process dense indexed GLB window benchmark; no source files exported."""

import argparse
import base64
import hashlib
import io
import json
import math
import time
from pathlib import Path

import numpy as np
from PIL import Image

from workshop_render.geometry.glb_edit_study import _json
from workshop_render.geometry.glb_surface_edit_study import _Writer, edit_surface_glb


def dense_model(target, shape="planes", texture_size=8):
    n = math.isqrt(target // 4)
    assert n >= 2
    coords = np.linspace(-1, 1, n + 1)
    x, y = np.meshgrid(coords, coords)
    xy = np.column_stack([x.ravel(), y.ravel()])
    i = np.arange((n + 1) ** 2).reshape(n + 1, n + 1)
    a, b, c, d = [arr.ravel() for arr in (i[:-1, :-1], i[:-1, 1:], i[1:, 1:], i[1:, :-1])]
    faces = np.stack(
        [np.stack([a, b, c], axis=1), np.stack([a, c, d], axis=1)], axis=1
    ).reshape(-1, 3)
    doc = {
        "asset": {"version": "2.0"},
        "scene": 0,
        "scenes": [{"nodes": [0]}],
        "nodes": [{"mesh": 0}],
        "meshes": [{"primitives": []}],
        "materials": [{"pbrMetallicRoughness": {"baseColorTexture": {"index": 0}}}],
        "images": [{"mimeType": "image/png"}],
        "textures": [{"source": 0}],
    }
    w = _Writer(doc)
    img = Image.new("RGB", (texture_size, texture_size), (100, 150, 200))
    half = texture_size // 2
    img.paste((240, 180, 60), (0, 0, half, half))
    img.paste((20, 100, 190), (half, half, texture_size, texture_size))
    f = io.BytesIO()
    img.save(f, format="PNG")
    image = f.getvalue()
    doc["images"][0]["bufferView"] = w.view(image)
    for z in (0.0, 1.0):
        if shape == "cylinders":
            angle = (xy[:, 0] + 1) * np.pi
            radius = 1 + z * 0.25
            normals = np.column_stack([np.cos(angle), np.zeros(len(xy)), np.sin(angle)])
            p = normals * radius
            p[:, 1] = xy[:, 1]
        else:
            p = np.column_stack([xy, np.full(len(xy), z)])
            normals = np.tile([0.0, 0.0, 1.0], (len(p), 1))
        attrs = {
            "POSITION": w.accessor(p, position=True),
            "NORMAL": w.accessor(normals),
            "TEXCOORD_0": w.accessor((xy + 1) / 2),
        }
        doc["meshes"][0]["primitives"].append(
            {"material": 0, "attributes": attrs, "indices": w.accessor(faces, index=True)}
        )
    return w.finish(), (4 * n * n), hashlib.sha256(image).hexdigest()


def memory_stats():
    paths = [Path("/sys/fs/cgroup"), Path("/sys/fs/cgroup/memory")]
    result = {}
    for p in paths:
        for n in [
            "memory.current",
            "memory.peak",
            "memory.max",
            "memory.events",
            "memory.max_usage_in_bytes",
        ]:
            f = p / n
            if f.is_file():
                result[n] = f.read_text().strip()
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--faces", type=int, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--render", action="store_true")
    parser.add_argument("--shape", choices=["planes", "cylinders"], default="planes")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    data, count, texture_sha = dense_model(args.faces, args.shape)
    sha = hashlib.sha256(data).hexdigest()
    before_memory = memory_stats()
    start = time.perf_counter()
    # Non-grid aligned rectangular hole through both planes.
    out = edit_surface_glb(
        data,
        cutter_min_m=[-0.453, -0.321, -0.1],
        cutter_max_m=[0.527, 0.417, 1.5 if args.shape == "cylinders" else 1.1],
        experimental_face_limit=count,
    )
    elapsed = time.perf_counter() - start
    after_memory = memory_stats()
    expected_area = (
        8 - 2 * (0.527 + 0.453) * (0.417 + 0.321) if args.shape == "planes" else None
    )
    assert out.original_faces == count
    assert hashlib.sha256(data).hexdigest() == sha == out.original_sha256
    assert out.image_sha256 == (texture_sha,)
    if expected_area is not None:
        assert math.isclose(out.result_area_m2, expected_area, rel_tol=1e-6, abs_tol=1e-7)
    assert _json(data)["materials"] == _json(out.data)["materials"]
    row = {
        "shape": args.shape,
        "requested_faces": args.faces,
        "original_faces": count,
        "result_faces": out.result_faces,
        "boundary_candidates": out.boundary_candidates,
        "source_bytes": len(data),
        "derived_bytes": len(out.data),
        "source_sha256": sha,
        "derived_sha256": out.derived_sha256,
        "texture_sha256": texture_sha,
        "materials_equal": True,
        "original_sha_unchanged": True,
        "area_actual_m2": out.result_area_m2,
        "area_expected_m2": expected_area,
        "geometry_elapsed_s": elapsed,
        "cgroup_before": before_memory,
        "cgroup_after_edit": after_memory,
        "original_anchor_m": out.original_anchor_m,
        "result_anchor_m": out.result_anchor_m,
    }
    if args.render:
        from workshop_render.geometry.glb import posed, read
        from workshop_render.renderer import close_window, render

        try:
            render_started = time.perf_counter()
            delta = np.array(out.result_anchor_m) - out.original_anchor_m

            def pose(blob, translation):
                return posed(
                    [
                        (
                            {
                                "id": "dense",
                                "position": (translation * 1000).tolist(),
                                "rotation": [0, 0, 0],
                            },
                            read(blob),
                        )
                    ]
                )

            first = render(pose(data, np.zeros(3)), {"view": "front"})
            camera = {k: first[k] for k in ("view", "azimuth", "elevation", "span", "center")}
            second = render(pose(out.data, delta), camera)
            arrays = []
            for label, result in (("before", first), ("after", second)):
                png = base64.b64decode(result["image"], validate=True)
                arrays.append(np.asarray(Image.open(io.BytesIO(png)).convert("RGBA")))
                (args.output / f"dense-{args.shape}-{count}-{label}.png").write_bytes(png)
            row["different_pixels"] = int(np.any(arrays[0] != arrays[1], axis=2).sum())
            assert row["different_pixels"] > 0
        finally:
            close_window()
        row["paired_render_elapsed_s"] = time.perf_counter() - render_started
        row["cgroup_after_render"] = memory_stats()
    (args.output / f"dense-{args.shape}-{count}.json").write_text(
        json.dumps(row, indent=2), encoding="utf-8"
    )
    print(json.dumps(row), flush=True)


if __name__ == "__main__":
    main()
