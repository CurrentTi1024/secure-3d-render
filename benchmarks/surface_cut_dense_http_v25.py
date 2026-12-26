"""Actual full private GLB endpoint capacity probe in an isolated CPU Docker container."""

import argparse
import base64
import hashlib
import io
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
from glb_dense_window_study import dense_model, memory_stats
from PIL import Image
from surface_cut_http_study import TOKEN, post, request

from workshop_render.geometry.glb import inspect_glb
from workshop_render.geometry.glb_edit_study import _json
from workshop_render.geometry.glb_surface_edit_study import _bin, _image_bytes, _Writer


def boundary_model(count=26000):
    # Repeated overlapping positive-area faces are intentionally ambiguous as
    # solids, but valid surface triangles. Every face crosses the window.
    doc = {
        "asset": {"version": "2.0"},
        "scene": 0,
        "scenes": [{"nodes": [0]}],
        "nodes": [{"mesh": 0}],
        "meshes": [{"primitives": []}],
    }
    w = _Writer(doc)
    xyz = np.array([[-1.0, -1.0, 0.0], [1.0, -1.0, 0.25], [0.0, 1.0, 0.0]])
    f = np.tile([0, 1, 2], (count, 1))
    doc["meshes"][0]["primitives"].append(
        {
            "attributes": {"POSITION": w.accessor(xyz, position=True)},
            "indices": w.accessor(f, index=True),
        }
    )
    return w.finish(), count


def images(data):
    doc, raw = _json(data), _bin(data)
    return [
        hashlib.sha256(_image_bytes(doc, raw, i)).hexdigest() for i in doc.get("images", [])
    ]


def timed(action, opts, data):
    t = time.perf_counter()
    status, headers, raw = post(action, opts, data)
    return status, headers, raw, time.perf_counter() - t


def envelope(status, raw, expected):
    result = json.loads(raw)
    assert set(result) == {"code", "message", "data"}, result.keys()
    assert (status, result["code"]) == (200, expected), (
        status,
        result["code"],
        result["message"],
    )
    return result["data"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--shape",
        choices=["planes", "cylinders", "machine", "over-limit", "over-texture", "boundary"],
        required=True,
    )
    parser.add_argument("--faces", type=int, default=1_000_000)
    parser.add_argument("--fixture", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--cap", type=int, default=1_000_000)
    parser.add_argument("--texture-size", type=int, choices=[8, 2000], default=8)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    env = dict(
        os.environ,
        WORKSHOP_INTERNAL_API_KEY=TOKEN,
        GLB_SURFACE_EDIT="1",
        GLB_SURFACE_MAX_FACES=str(args.cap),
        RENDER_REQUIRE_ASSET_INTEGRITY="1",
    )
    log_path = args.output / f"{args.shape}-{args.faces}.log"
    with log_path.open("wb") as log:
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
            if args.shape == "machine":
                data = args.fixture.read_bytes()
                count = inspect_glb(data, return_stats=True)[0]
                lo, hi = [0.2, 0.3, -0.2], [0.7, 0.6, 0.2]
            elif args.shape == "boundary":
                data, count = boundary_model()
                lo, hi = [-0.3, -0.3, -0.05], [0.4, 0.4, 0.3]
            else:
                data, count, _ = dense_model(
                    1_004_004 if args.shape == "over-limit" else args.faces,
                    "planes" if args.shape in {"over-limit", "over-texture"} else args.shape,
                    texture_size=2001 if args.shape == "over-texture" else args.texture_size,
                )
                lo, hi = (
                    [-0.453, -0.321, -0.1],
                    [0.527, 0.417, 1.5 if args.shape == "cylinders" else 1.1],
                )
            sha = hashlib.sha256(data).hexdigest()
            base = {"algorithm": "surface-window-v1", "sourceSha256": sha}
            row = {
                "shape": args.shape,
                "sourceFaces": count,
                "sourceBytes": len(data),
                "sourceSha256": sha,
                "configuredCap": args.cap,
                "texturePixels": (2001 if args.shape == "over-texture" else args.texture_size)
                ** 2
                if args.shape not in {"machine", "boundary"}
                else 0,
                "memoryBefore": memory_stats(),
            }
            status, headers, raw, elapsed = timed("surface-cut-capability", base, data)
            row["capabilitySeconds"] = elapsed
            row["capabilityStatus"] = status
            if args.shape in {"over-limit", "over-texture"}:
                envelope(status, raw, 422)
                row["rejection"] = "source-cap" if args.shape == "over-limit" else "texture-cap"
            else:
                cap = envelope(status, raw, 0)
                assert cap["sourceFaces"] == count and cap["sourceSha256"] == sha
                preview = {**base, "cutterMinM": lo, "cutterMaxM": hi, "view": "front"}
                status, headers, raw, elapsed = timed("surface-cut-preview", preview, data)
                row["previewSeconds"] = elapsed
                row["previewStatus"] = status
                if args.shape == "boundary":
                    envelope(status, raw, 422)
                    row["rejection"] = "boundary-cap"
                else:
                    meta = envelope(status, raw, 0)
                    assert meta["sourceFaces"] == count and 0 < meta["resultFaces"] <= 1_000_000
                    assert meta["sourceSha256"] == sha and meta["view"] == "front"
                    row["resultFaces"] = meta["resultFaces"]
                    row["derivedSha256"] = meta["derivedSha256"]
                    arrays = []
                    for name, k in (("before", "sourcePreviewPng"), ("after", "previewPng")):
                        png = base64.b64decode(meta[k], validate=True)
                        with Image.open(io.BytesIO(png)) as im:
                            assert im.format == "PNG" and im.size == (1000, 700)
                            arrays.append(np.asarray(im.convert("RGBA")))
                        row[name + "PngBytes"] = len(png)
                        row[name + "PngSha256"] = hashlib.sha256(png).hexdigest()
                        (args.output / f"{args.shape}-{count}-{name}.png").write_bytes(png)
                    row["differentPixels"] = int(np.any(arrays[0] != arrays[1], axis=2).sum())
                    assert row["differentPixels"] > 0
                    row["memoryAfterPreview"] = memory_stats()
                    derive = {k: v for k, v in preview.items() if k != "view"}
                    derive["expectedDerivedSha256"] = meta["derivedSha256"]
                    status, headers, blob, elapsed = timed("surface-cut-derive", derive, data)
                    h = {k.lower(): v for k, v in headers.items()}
                    assert status == 200 and h["content-type"] == "model/gltf-binary", (
                        status,
                        len(blob),
                    )
                    assert (
                        h["x-glb-sha256"]
                        == hashlib.sha256(blob).hexdigest()
                        == meta["derivedSha256"]
                    )
                    assert h["x-glb-source-sha256"] == sha
                    assert inspect_glb(blob, return_stats=True)[0] == meta["resultFaces"]
                    assert _json(data).get("materials") == _json(blob).get("materials")
                    assert images(data) == images(blob)
                    row["deriveSeconds"] = elapsed
                    row["deriveStatus"] = status
                    row["derivedBytes"] = len(blob)
                    row["materialsAndTexturesUnchanged"] = True
            assert hashlib.sha256(data).hexdigest() == sha
            row["sourceUnchanged"] = True
            row["memoryEnd"] = memory_stats()
            # The isolated Linux profile is mandatory; a resource-limit event
            # is a release-gate failure even if the request eventually returns.
            events = dict(
                line.split() for line in row["memoryEnd"]["memory.events"].splitlines()
            )
            assert all(int(events[name]) == 0 for name in ("max", "oom", "oom_kill")), events
            row["serverConfig"] = {
                "cpuLimit": 1,
                "memoryLimitBytes": 2147483648,
                "network": "none",
                "assetIntegrityRequired": True,
            }
            (args.output / f"{args.shape}-{args.faces}.json").write_text(
                json.dumps(row, indent=2), encoding="utf-8"
            )
            print(json.dumps(row), flush=True)
        finally:
            server.terminate()
            try:
                server.wait(timeout=10)
            except subprocess.TimeoutExpired:
                server.kill()
                server.wait()


if __name__ == "__main__":
    main()
