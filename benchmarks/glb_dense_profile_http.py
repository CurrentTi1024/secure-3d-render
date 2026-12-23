
"""Synthetic 100k-face actual private HTTP preview/derive smoke. One Linux Pod only."""
from __future__ import annotations

import argparse
import base64
import contextlib
import hashlib
import io
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
from PIL import Image

from benchmarks.glb_dense_window_study import dense_model
from benchmarks.surface_cut_http_study import TOKEN, post, request
from workshop_render.geometry.glb_edit_study import _json
from workshop_render.geometry.glb_surface_edit_study import _bin, _image_bytes
from workshop_render.surface_edit import _validate_png


@contextlib.contextmanager
def server(profile, output):
    env = dict(os.environ, WORKER_TOKEN=TOKEN, GLB_SURFACE_EDIT="1",
               GLB_SURFACE_EDIT_PROFILE=profile, RENDER_DEVICE="cpu",
               RENDER_REQUIRE_ASSET_INTEGRITY="1", RENDER_INGRESS_DIAGNOSTICS="1")
    with (output / (profile + ".log")).open("wb") as log:
        process = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "workshop_render.main:app",
             "--host", "127.0.0.1", "--port", "18921"],
            env=env, stdout=log, stderr=log,
        )
        try:
            for _ in range(150):
                if process.poll() is not None:
                    raise RuntimeError("Render server exited before health")
                try:
                    status, _, raw = request("/health")
                    if status == 200 and json.loads(raw)["data"]["backend"] == "llvmpipe":
                        break
                except OSError:
                    pass
                time.sleep(.1)
            else:
                raise RuntimeError("Render health never became ready")
            yield
        finally:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()


def cgroup():
    values = {}
    for name in ("memory.current", "memory.peak", "memory.max", "memory.events", "cpu.stat"):
        path = Path("/sys/fs/cgroup") / name
        if path.exists():
            values[name] = path.read_text().strip()
    return values


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(exist_ok=True, parents=True)
    rows = []
    inputs = []
    start_cgroup = cgroup()
    for shape in ("planes", "cylinders"):
        data, count, texture = dense_model(100_000, shape)
        digest = hashlib.sha256(data).hexdigest()
        opts = {"algorithm": "surface-window-v1", "sourceSha256": digest}
        inputs.append((shape, data, count, texture, opts))
    integrity_faults = []
    standard_result = None
    with server("standard", args.output):
        small, small_count, _ = dense_model(8_000, "planes")
        small_opts = {"algorithm":"surface-window-v1","sourceSha256":hashlib.sha256(small).hexdigest()}
        status, _, raw = post("surface-cut-capability", small_opts, small)
        assert status==200 and json.loads(raw)["code"]==0
        assert json.loads(raw)["data"]["sourceFaces"]==small_count<=10_000
        small_recipe={**small_opts,"cutterMinM":[-.453,-.321,-.1],"cutterMaxM":[.527,.417,1.1]}
        status, _, raw=post("surface-cut-preview",{**small_recipe,"view":"iso"},small)
        obj=json.loads(raw)
        assert status==200 and obj["code"]==0
        for key in ("sourcePreviewPng","previewPng"):
            _validate_png(base64.b64decode(obj["data"][key],validate=True))
        expected=obj["data"]["derivedSha256"]
        status,headers,derived=post("surface-cut-derive",{**small_recipe,"expectedDerivedSha256":expected},small)
        assert status==200 and hashlib.sha256(derived).hexdigest()==expected
        assert "x-render-reject-reason" not in {k.lower() for k in headers}
        standard_result={"source_faces":small_count,"result_faces":obj["data"]["resultFaces"],
                         "valid_required_capability_preview_derive":True}

        for shape, data, count, texture, opts in inputs:
            status, headers, raw = post("surface-cut-capability", opts, data)
            assert status == 200 and json.loads(raw)["code"] == 422
            assert "x-render-reject-reason" not in {k.lower() for k in headers}
    with server("dense-100k", args.output):
        for shape, data, count, texture, opts in inputs:
            assert post("surface-cut-capability", opts, data, token="wrong")[0] == 401
            start = time.perf_counter()
            status, _, raw = post("surface-cut-capability", opts, data)
            capability_s = time.perf_counter() - start
            result = json.loads(raw)
            assert status == 200 and result["code"] == 0, (status, result)
            capability = result["data"]
            assert capability["sourceFaces"] == count and count > 10_000
            lo, hi = [-.453,-.321,-.1], [.527,.417,1.5 if shape == "cylinders" else 1.1]
            recipe = {**opts, "cutterMinM":lo, "cutterMaxM":hi}
            start = time.perf_counter()
            status, _, raw = post("surface-cut-preview", {**recipe, "view":"iso"}, data)
            preview_s = time.perf_counter() - start
            result = json.loads(raw)
            assert status == 200 and result["code"] == 0, (status, result)
            preview = result["data"]
            before = base64.b64decode(preview["sourcePreviewPng"], validate=True)
            after = base64.b64decode(preview["previewPng"], validate=True)
            _validate_png(before)
            _validate_png(after)
            difference = int(np.any(
                np.asarray(Image.open(io.BytesIO(before)).convert("RGBA"))
                != np.asarray(Image.open(io.BytesIO(after)).convert("RGBA")), axis=2).sum())
            assert difference > 0
            (args.output / f"{shape}-before.png").write_bytes(before)
            (args.output / f"{shape}-after.png").write_bytes(after)
            assert preview["sourceFaces"] == count and 0 < preview["resultFaces"] <= 150_000
            expected = preview["derivedSha256"]
            if shape=="planes":
                bad = bytes([data[0]^1])+data[1:]
                for action, options in (
                    ("surface-cut-capability",opts),
                    ("surface-cut-preview",{**recipe,"view":"iso"}),
                    ("surface-cut-derive",{**recipe,"expectedDerivedSha256":expected}),
                ):
                    status,h,raw=post(action,options,bad,asserted=data)
                    assert status==503 and json.loads(raw)["code"]==503
                    assert {k.lower():v for k,v in h.items()}["x-render-reject-reason"]=="asset-integrity"
                    assert {k.lower():v for k,v in h.items()}["retry-after"]=="1"
                    status,h,raw=post(action,options,data,missing=True)
                    assert status==200 and json.loads(raw)["code"]==422
                    assert "x-render-reject-reason" not in {k.lower() for k in h}
                    integrity_faults.append({"action":action,"mismatch_http":503,
                                             "mismatch_marker":True,"missing_code":422,
                                             "missing_marker":False})
            start = time.perf_counter()
            status, headers, derived = post("surface-cut-derive",
                                            {**recipe, "expectedDerivedSha256": expected}, data)
            derive_s = time.perf_counter() - start
            headers = {k.lower(): v for k,v in headers.items()}
            assert status == 200 and headers["content-type"] == "model/gltf-binary", (status, headers)
            assert hashlib.sha256(derived).hexdigest() == expected == headers["x-glb-sha256"]
            assert hashlib.sha256(data).hexdigest() == opts["sourceSha256"]
            assert headers["cache-control"] == "private, no-store"
            original, edited = _json(data), _json(derived)
            assert original["materials"] == edited["materials"]
            assert [hashlib.sha256(_image_bytes(edited, _bin(derived), i)).hexdigest()
                    for i in edited["images"]] == [texture]
            status, headers, raw = post("surface-cut-derive",
                                  {**recipe, "expectedDerivedSha256": "0"*64}, data)
            assert status==200 and json.loads(raw)["code"]==422
            assert "x-render-reject-reason" not in {k.lower() for k in headers}
            row = {
                "shape": shape, "source_faces": count, "result_faces": preview["resultFaces"],
                "source_bytes": len(data), "derived_bytes": len(derived),
                "source_sha256": opts["sourceSha256"], "derived_sha256": expected,
                "texture_sha256": texture, "source_unchanged": True,
                "materials_equal": True, "changed_pixels": difference,
                "capability_wall_s": capability_s, "preview_wall_s": preview_s,
                "derive_wall_s": derive_s, "before_png_bytes": len(before),
                "after_png_bytes": len(after), "default_rejected": True,
                "bad_token_rejected": True, "bad_digest_rejected": True,
            }
            rows.append(row)
            print(json.dumps(row), flush=True)
    with server("invalid-profile", args.output):
        shape, data, _, _, opts = inputs[0]
        assert post("surface-cut-capability", opts, data)[0] == 404
    # Actual six 512x360 images of a tiny synthetic block, after the HTTP
    # server exits: independent compatibility evidence for the API PNG parser.
    from workshop_render import renderer
    from workshop_render.geometry.glb import read
    from workshop_render.runtime import configure_device
    from workshop_render.samples import fixture
    configure_device()
    try:
        for view, value in renderer.render_preview_set(read(fixture("block"))).items():
            (args.output / f"six-{view}.png").write_bytes(base64.b64decode(value, validate=True))
    finally:
        renderer.close_window()
    report = {"environment": "local Windows Docker Linux CPU OSMesa llvmpipe, one 1CPU/2GiB container",
              "synthetic_only": True, "profile": "dense-100k", "unknown_profile_rejected": True,
              "start_cgroup": start_cgroup, "end_cgroup": cgroup(), "rows": rows,
              "standard_result":standard_result,"integrity_faults":integrity_faults}
    (args.output / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report), flush=True)


if __name__ == "__main__":
    main()
