"""Synthetic high-density VTK sensitivity. Run one isolated process per backend."""

import argparse
import base64
import json
import os
from pathlib import Path
from time import perf_counter

import numpy as np
import trimesh

from workshop_render import renderer
from workshop_render.geometry.glb import binary, read
from workshop_render.runtime import configure_device, warm_worker
from workshop_render.scene import compute


def surface(n):
    y, x = np.mgrid[0 : n + 1, 0 : n + 1]
    x, y = x / n, y / n
    vertices = np.column_stack(
        [x.ravel(), y.ravel(), (0.12 * np.sin(x * 13) * np.cos(y * 11)).ravel()]
    )
    a = (np.arange(n)[:, None] * (n + 1) + np.arange(n)).ravel()
    b = a + 1
    c = a + n + 1
    d = c + 1
    faces = np.concatenate([np.column_stack([a, b, c]), np.column_stack([b, d, c])])
    return trimesh.Scene(trimesh.Trimesh(vertices=vertices, faces=faces, process=False))


def timed(fn):
    start = perf_counter()
    result = fn()
    return result, round((perf_counter() - start) * 1000, 1)


def run(requested, samples):
    os.environ["RENDER_DEVICE"] = requested
    if requested == "auto":
        for key in ("VTK_DEFAULT_OPENGL_WINDOW", "LIBGL_ALWAYS_SOFTWARE", "GALLIUM_DRIVER"):
            os.environ.pop(key, None)
    backend = configure_device()
    warm_worker(backend)
    window = renderer.current_window()
    driver = next(
        (
            line.split(":", 1)[1].strip()
            for line in window.ReportCapabilities().splitlines()
            if "OpenGL renderer string:" in line
        ),
        "unknown",
    )
    rows = []
    for grid, instances in ((223, 1), (500, 1), (707, 1), (500, 3), (707, 2)):
        scene = surface(grid)
        data, encode = timed(lambda: binary(scene))
        _, parse = timed(lambda: read(data))
        models = {"part": data}
        nodes = [
            {
                "id": f"n{i}",
                "asset": "part",
                "position": [i * 1100, 0, 0],
                "rotation": [0, 0, 0],
            }
            for i in range(instances)
        ]
        row = dict(
            triangles=2 * grid**2 * instances,
            instances=instances,
            unique_glb_bytes=len(data),
            glb_encode_ms=encode,
            glb_decode_ms=parse,
        )
        try:
            row["frame_ms"] = []
            for _ in range(samples):
                rendered, elapsed = timed(
                    lambda: compute("frame", {"nodes": nodes, "view": "iso"}, models)
                )
                row["frame_ms"].append(elapsed)
                row["png_bytes"] = len(base64.b64decode(rendered["image"]))
        except ValueError as exc:
            if row["triangles"] <= 1_500_000 or "triangle budget" not in str(exc).lower():
                raise
            row["rejected"] = str(exc)
        rows.append(row)
    return {
        "mode": requested,
        "window": window.GetClassName(),
        "driver": driver,
        "samples": samples,
        "rows": rows,
        "scope": "Synthetic single-material surfaces; no HTTP or uploads.",
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--device", choices=["cpu", "auto"], required=True)
    parser.add_argument("--samples", type=int, default=2, choices=range(1, 9))
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        report = run(args.device, args.samples)
        args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf8")
        print(json.dumps(report))
    finally:
        renderer.close_window()
