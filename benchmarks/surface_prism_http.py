"""Isolated private V2 source/preview/derive HTTP gate. Run in offline Linux 1CPU/2GiB.

Generate synthetic textured wave-surface GLBs outside the measured container:
    python benchmarks/surface_prism_http.py --fixtures /path --generate
Then mount fixtures read-only and run --output in the test container.
"""

import argparse
import base64
import hashlib
import io
import json
import math
import os
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
from glb_dense_window_study import memory_stats
from PIL import Image
from surface_cut_http_study import TOKEN, post, request

from workshop_render.geometry.glb import inspect_glb
from workshop_render.geometry.glb_edit_study import _json
from workshop_render.geometry.glb_surface_edit_study import _bin, _image_bytes, _Writer

ALGO = "surface-prism-v2"
VIEWS = ("front", "back", "left", "right", "top", "bottom")
SELECTIONS = {
    "rectangle": {"shape": "rectangle", "bbox": [0.43, 0.43, 0.57, 0.57]},
    "ellipse": {"shape": "ellipse", "bbox": [0.42, 0.43, 0.58, 0.57]},
    "concave": {
        "shape": "polygon",
        "points": [
            [0.43, 0.42],
            [0.58, 0.42],
            [0.58, 0.49],
            [0.50, 0.49],
            [0.50, 0.58],
            [0.43, 0.58],
        ],
    },
}


def fixtures(path):
    path.mkdir(parents=True, exist_ok=True)
    # Static six-face synthetic cabinet with nonzero authored offset,
    # wireframe/UV not sent to browser. Each panel can be cut from each view.
    d = {
        "asset": {"version": "2.0"},
        "scene": 0,
        "scenes": [{"nodes": [0]}],
        "nodes": [{"mesh": 0, "translation": [0.15, 0.2, 0.3]}],
        "meshes": [{"primitives": []}],
    }
    w = _Writer(d)
    p = np.array([[x, y, z] for x in (-1, 1) for y in (0, 2) for z in (-0.5, 0.5)], float)
    f = np.array(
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
    colors = [
        (0.8, 0.2, 0.2, 1),
        (0.2, 0.8, 0.2, 1),
        (0.2, 0.2, 0.8, 1),
        (0.8, 0.8, 0.2, 1),
        (0.2, 0.8, 0.8, 1),
        (0.8, 0.2, 0.8, 1),
    ]
    d["materials"] = [
        {"pbrMetallicRoughness": {"baseColorFactor": list(color)}} for color in colors
    ]
    for j in range(6):
        d["meshes"][0]["primitives"].append(
            {
                "attributes": {"POSITION": w.accessor(p, position=True)},
                "indices": w.accessor(f[2 * j : 2 * j + 2], index=True),
                "material": j,
            }
        )
    (path / "cube.glb").write_bytes(w.finish())
    for target in (500000, 1000000):
        n = math.isqrt(target // 4)
        coord = np.linspace(-1, 1, n + 1)
        x, y = np.meshgrid(coord, coord)
        x, y = x.ravel(), y.ravel()
        i = np.arange((n + 1) ** 2).reshape(n + 1, n + 1)
        a, b, c, d = (ar.ravel() for ar in (i[:-1, :-1], i[:-1, 1:], i[1:, 1:], i[1:, :-1]))
        f = np.stack(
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
        im = Image.new("RGB", (512, 512), (100, 150, 200))
        im.paste((240, 180, 60), (0, 0, 256, 256))
        im.paste((20, 100, 190), (256, 256, 512, 512))
        stream = io.BytesIO()
        im.save(stream, format="PNG")
        doc["images"][0]["bufferView"] = w.view(stream.getvalue())
        z = 0.03 * np.sin(17 * x) * np.cos(19 * y) + 0.01 * np.sin(47 * x + 14 * y)
        dzx = 0.51 * np.cos(17 * x) * np.cos(19 * y) + 0.47 * np.cos(47 * x + 14 * y)
        dzy = -0.57 * np.sin(17 * x) * np.sin(19 * y) + 0.14 * np.cos(47 * x + 14 * y)
        normal = np.column_stack([-dzx, -dzy, np.ones(len(x))])
        normal /= np.linalg.norm(normal, axis=1)[:, None]
        uv = np.column_stack([(x + 1) / 2, (y + 1) / 2])
        for base in (0.0, 1.0):
            p = np.column_stack([x, y, z + base])
            attrs = {
                "POSITION": w.accessor(p, position=True),
                "NORMAL": w.accessor(normal),
                "TEXCOORD_0": w.accessor(uv),
            }
            doc["meshes"][0]["primitives"].append(
                {"material": 0, "attributes": attrs, "indices": w.accessor(f, index=True)}
            )
        blob = w.finish()
        count = inspect_glb(blob, return_stats=True)[0]
        (path / f"wave-{target}.glb").write_bytes(blob)
        print(json.dumps({"target": target, "faces": count, "bytes": len(blob)}), flush=True)


def image_hashes(data):
    doc, raw = _json(data), _bin(data)
    return [
        hashlib.sha256(_image_bytes(doc, raw, i)).hexdigest() for i in doc.get("images", [])
    ]


def timed(action, opts, data, expected=0):
    start = time.perf_counter()
    status, headers, raw = post(action, opts, data)
    headers = {k.lower(): v for k, v in headers.items()}
    elapsed = time.perf_counter() - start
    if action == "surface-cut-derive" and expected == 0:
        assert status == 200 and headers["content-type"] == "model/gltf-binary", (
            status,
            raw[:500],
        )
        return (headers, raw), elapsed
    value = json.loads(raw)
    assert status == 200 and value["code"] == expected, (
        action,
        status,
        value.get("code"),
        value.get("message"),
        elapsed,
    )
    return value["data"], elapsed


def png(raw):
    b = base64.b64decode(raw, validate=True)
    with Image.open(io.BytesIO(b)) as img:
        assert img.format == "PNG" and img.size == (1000, 700)
        return b, np.asarray(img.convert("RGBA"))


def test_case(data, source, selection, through, depth, view, output, prefix):
    sha = hashlib.sha256(data).hexdigest()
    opts = {
        "algorithm": ALGO,
        "sourceSha256": sha,
        "selectionView": source["view"],
        "projectionId": source["projectionId"],
        "selection": selection,
        "depthMm": source["depthMaxMm"] if through else depth,
        "through": through,
        "view": view,
    }
    meta, preview_seconds = timed("surface-cut-preview", opts, data)
    assert all(meta[k] == opts[k] for k in opts)
    assert 0 < meta["resultFaces"] <= 1000000 and meta["sourceFaces"] == source["sourceFaces"]
    assert np.max(np.abs(meta["anchorCompensationM"])) <= 1e-8
    before, a = png(meta["sourcePreviewPng"])
    after, b = png(meta["previewPng"])
    diff = int(np.any(a != b, axis=2).sum())
    assert diff > 0
    (output / f"{prefix}-before.png").write_bytes(before)
    (output / f"{prefix}-after.png").write_bytes(after)
    derive = {k: v for k, v in opts.items() if k != "view"}
    derive["expectedDerivedSha256"] = meta["derivedSha256"]
    (headers, derived), derive_seconds = timed("surface-cut-derive", derive, data)
    assert (
        hashlib.sha256(derived).hexdigest() == headers["x-glb-sha256"] == meta["derivedSha256"]
    )
    assert headers["x-glb-source-sha256"] == sha
    assert inspect_glb(derived, return_stats=True)[0] == meta["resultFaces"]
    assert image_hashes(data) == image_hashes(derived)
    assert _json(data).get("materials") == _json(derived).get("materials")
    assert hashlib.sha256(data).hexdigest() == sha
    return {
        "fixture": prefix,
        "view": source["view"],
        "reviewView": view,
        "shape": selection["shape"],
        "depthMm": opts["depthMm"],
        "through": through,
        "sourceFaces": source["sourceFaces"],
        "resultFaces": meta["resultFaces"],
        "sourceBytes": len(data),
        "derivedBytes": len(derived),
        "previewSeconds": preview_seconds,
        "deriveSeconds": derive_seconds,
        "differentPixels": diff,
        "sourceUnchanged": True,
        "materialImageBytesUnchanged": True,
        "memory": memory_stats(),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixtures", required=True, type=Path)
    parser.add_argument("--generate", action="store_true")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--small-only", action="store_true")
    parser.add_argument("--dense-only", action="store_true")
    args = parser.parse_args()
    if args.generate:
        fixtures(args.fixtures)
        return
    output = args.output
    output.mkdir(parents=True, exist_ok=True)
    rows = []
    rejects = []
    env = dict(
        os.environ,
        WORKSHOP_INTERNAL_API_KEY=TOKEN,
        GLB_SURFACE_EDIT="1",
        GLB_SURFACE_MAX_FACES="1000000",
        RENDER_REQUIRE_ASSET_INTEGRITY="1",
    )
    with (output / "server.log").open("wb") as log:
        server = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "uvicorn",
                "workshop_render.main:app",
                "--host",
                "127.0.0.1",
                "--port",
                "18921",
            ],
            env=env,
            stdout=log,
            stderr=log,
        )
        try:
            for _ in range(150):
                try:
                    if request("/health")[0] == 200:
                        break
                except OSError:
                    pass
                if server.poll() is not None:
                    raise RuntimeError("Server exited")
                time.sleep(0.1)
            else:
                raise RuntimeError("Server not ready")

            def source(data, view):
                sha = hashlib.sha256(data).hexdigest()
                frame, seconds = timed(
                    "surface-cut-source",
                    {"algorithm": ALGO, "sourceSha256": sha, "view": view},
                    data,
                )
                assert (
                    frame["algorithm"] == ALGO
                    and frame["sourceSha256"] == sha
                    and frame["view"] == view
                )
                png(frame["imagePng"])
                return frame, seconds

            def record(row):
                rows.append(row)
                print(json.dumps(row), flush=True)
                (output / "report-partial.json").write_text(
                    json.dumps({"results": rows, "rejects": rejects}, indent=2)
                )

            if not args.dense_only:
                data = (args.fixtures / "cube.glb").read_bytes()
                for i, view in enumerate(VIEWS):
                    frame, seconds = source(data, view)
                    name = list(SELECTIONS)[i % 3]
                    selection = SELECTIONS[name]
                    row = test_case(
                        data, frame, selection, i >= 3, 100, view, output, f"cube-{view}-{name}"
                    )
                    row["sourceSeconds"] = seconds
                    record(row)
                sha = hashlib.sha256(data).hexdigest()
                source_opts = {"algorithm": ALGO, "sourceSha256": sha, "view": "front"}
                assert post("surface-cut-source", source_opts, data, token="wrong")[0] == 401
                frame, _ = source(data, "front")
                base = {
                    "algorithm": ALGO,
                    "sourceSha256": sha,
                    "selectionView": "front",
                    "projectionId": frame["projectionId"],
                    "selection": SELECTIONS["rectangle"],
                    "depthMm": 100,
                    "through": False,
                    "view": "front",
                }
                for label, changes in [
                    ("projection-stale", {"projectionId": "0" * 64}),
                    (
                        "self-intersect",
                        {
                            "selection": {
                                "shape": "polygon",
                                "points": [[0.4, 0.4], [0.6, 0.6], [0.6, 0.4], [0.4, 0.6]],
                            }
                        },
                    ),
                    ("bad-depth", {"through": True}),
                    ("unknown-matrix", {"camera": {}}),
                    (
                        "no-op-outside-model",
                        {"selection": {"shape": "rectangle", "bbox": [0, 0.0, 0.02, 0.02]}},
                    ),
                    (
                        "ellipse-chord-cap",
                        {"selection": {"shape": "ellipse", "bbox": [0, 0, 1, 1]}},
                    ),
                ]:
                    timed("surface-cut-preview", {**base, **changes}, data, 422)
                    rejects.append(label)
                outer = {"shape": "rectangle", "bbox": [0.28, 0.18, 0.34, 0.82]}
                anchors, _ = timed(
                    "surface-cut-preview",
                    {
                        **base,
                        "selection": outer,
                        "depthMm": frame["depthMaxMm"],
                        "through": True,
                    },
                    data,
                )
                assert np.max(np.abs(anchors["anchorCompensationM"])) > 1e-8
                rejects.append("outer-edge-private-nonzero-anchor-public-reject")
                assert request("/health")[0] == 200
            if not args.small_only:
                for target in (500000, 1000000):
                    data = (args.fixtures / f"wave-{target}.glb").read_bytes()
                    frame, seconds = source(data, "front")
                    for name, selection in SELECTIONS.items():
                        row = test_case(
                            data,
                            frame,
                            selection,
                            False,
                            200,
                            "iso",
                            output,
                            f"wave-{target}-{name}",
                        )
                        row["sourceSeconds"] = seconds
                        record(row)
                    del data
            final = memory_stats()
            events = dict(line.split() for line in final["memory.events"].splitlines())
            assert all(int(events[k]) == 0 for k in ("max", "oom", "oom_kill")), events
            assert request("/health")[0] == 200 and server.poll() is None
            report = {
                "results": rows,
                "rejects": rejects,
                "memoryEnd": final,
                "serverAlive": True,
                "cpuLimit": 1,
                "memoryLimitBytes": 2147483648,
                "network": "none",
                "assetIntegrityRequired": True,
            }
            (output / "report.json").write_text(json.dumps(report, indent=2))
            print("PASS", len(rows), len(rejects), flush=True)
        finally:
            server.terminate()
            try:
                server.wait(timeout=10)
            except subprocess.TimeoutExpired:
                server.kill()
                server.wait()


if __name__ == "__main__":
    main()
