"""Actual private HTTP surface-cut smoke, inside isolated offline Docker."""

import argparse
import base64
import hashlib
import io
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

TOKEN = "local-study-only-token-0123456789"
BASE = "http://127.0.0.1:18921"


def request(path, body=None, headers=None):
    req = urllib.request.Request(BASE + path, data=body, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=45) as r:
            return r.status, dict(r.headers), r.read()
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), e.read()


def multipart(opts, data, extra=False):
    b = "StudyBoundary1234"
    parts = [
        f'--{b}\r\nContent-Disposition: form-data; name="options"\r\n\r\n'.encode()
        + json.dumps(opts).encode()
        + b"\r\n",
        (
            f'--{b}\r\nContent-Disposition: form-data; name="file"; filename="source.glb"\r\n'
            f"Content-Type: model/gltf-binary\r\nX-Render-Asset-Bytes: {len(data)}\r\n"
            f"X-Render-Asset-SHA256: {hashlib.sha256(data).hexdigest()}\r\n\r\n"
        ).encode()
        + data
        + b"\r\n",
    ]
    if extra:
        parts.append(
            f'--{b}\r\nContent-Disposition: form-data; name="another"; filename="other.glb"\r\n\r\n'.encode()
            + data
            + b"\r\n"
        )
    return b"".join(parts) + f"--{b}--\r\n".encode(), f"multipart/form-data; boundary={b}"


def post(action, opts, data, token=TOKEN, extra=False):
    body, ct = multipart(opts, data, extra)
    return request(
        "/api/v1/render/" + action,
        body,
        {"Content-Type": ct, "Authorization": "Bearer " + token},
    )


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--fixture", required=True, type=Path)
    p.add_argument("--output", required=True, type=Path)
    p.add_argument("--disabled", action="store_true")
    args = p.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    env = dict(
        os.environ,
        WORKER_TOKEN=TOKEN,
        RENDER_REQUIRE_ASSET_INTEGRITY="1",
        GLB_SURFACE_EDIT="0" if args.disabled else "1",
    )
    log = (args.output / ("disabled.log" if args.disabled else "enabled.log")).open("wb")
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
        for _ in range(100):
            try:
                status, _, _ = request("/health")
                if status == 200:
                    break
            except OSError:
                pass
            if server.poll() is not None:
                raise RuntimeError("Server exited")
            time.sleep(0.1)
        else:
            raise RuntimeError("Server not ready")
        data = args.fixture.read_bytes()
        sha = hashlib.sha256(data).hexdigest()
        opts = {
            "algorithm": "surface-window-v1",
            "sourceSha256": sha,
            "cutterMinM": [-0.3108, 0.3036, -0.445],
            "cutterMaxM": [0.3108, 1.0764, 0.455],
            "view": "front",
        }
        cap_opts = {k: opts[k] for k in ("algorithm", "sourceSha256")}
        assert post("surface-cut-preview", opts, data, token="wrong")[0] == 401
        assert post("surface-cut-capability", cap_opts, data, token="wrong")[0] == 401
        if args.disabled:
            assert post("surface-cut-preview", opts, data)[0] == 404
            assert post("surface-cut-capability", cap_opts, data)[0] == 404
            print("Disabled gate 404; bad token 401", flush=True)
            return
        assert post("surface-cut-preview", opts, data, extra=True)[0] in (200, 422)
        assert json.loads(post("surface-cut-preview", opts, data, extra=True)[2])["code"] != 0
        assert (
            json.loads(
                post("surface-cut-preview", {**opts, "sourceSha256": "0" * 64}, data)[2]
            )["code"]
            == 422
        )
        assert (
            json.loads(
                post(
                    "surface-cut-preview",
                    {**opts, "cutterMinM": [0, 0, 0], "cutterMaxM": [0, 0, 0]},
                    data,
                )[2]
            )["code"]
            == 422
        )
        assert (
            json.loads(
                post(
                    "surface-cut-preview",
                    {**opts, "cutterMinM": [10, 10, 10], "cutterMaxM": [11, 11, 11]},
                    data,
                )[2]
            )["code"]
            == 422
        )
        assert post("solid-box", opts, data)[0] == 404
        assert (
            json.loads(
                post("surface-cut-capability", {**cap_opts, "sourceSha256": "0" * 64}, data)[2]
            )["code"]
            == 422
        )
        invalid = b"invalid GLB"
        assert (
            json.loads(
                post(
                    "surface-cut-capability",
                    {**cap_opts, "sourceSha256": hashlib.sha256(invalid).hexdigest()},
                    invalid,
                )[2]
            )["code"]
            == 422
        )
        started = time.perf_counter()
        cap_status, _, cap_body = post("surface-cut-capability", cap_opts, data)
        capability_elapsed = time.perf_counter() - started
        capability = json.loads(cap_body)
        assert cap_status == 200 and capability["code"] == 0, (cap_status, capability)
        capability = capability["data"]
        assert set(capability) == {
            "algorithm",
            "sourceSha256",
            "sourceFaces",
            "boundsMinM",
            "boundsMaxM",
        }
        assert capability["sourceSha256"] == sha
        import numpy as np
        import trimesh as tm

        source = tm.load_scene(
            io.BytesIO(data), file_type="glb", process=False, allow_remote=False
        )
        np.testing.assert_allclose(
            [capability["boundsMinM"], capability["boundsMaxM"]],
            source.bounds,
            rtol=0,
            atol=1e-7,
        )
        start = time.perf_counter()
        status, headers, body = post("surface-cut-preview", opts, data)
        preview_elapsed = time.perf_counter() - start
        response = json.loads(body)
        assert status == 200 and response["code"] == 0, (status, response)
        preview = response["data"]
        assert preview["sourceSha256"] == sha and preview["resultFaces"] > 0
        png = base64.b64decode(preview["previewPng"], validate=True)
        from PIL import Image

        assert Image.open(io.BytesIO(png)).size == (1000, 700)
        source_png = base64.b64decode(preview["sourcePreviewPng"], validate=True)
        assert Image.open(io.BytesIO(source_png)).size == (1000, 700)
        assert len(png) + len(source_png) <= 7 * 1024**2 // 2
        (args.output / "http-source-preview.png").write_bytes(source_png)
        assert set(preview) == {
            "sourceSha256",
            "derivedSha256",
            "sourceFaces",
            "resultFaces",
            "anchorCompensationM",
            "algorithm",
            "view",
            "cutterMinM",
            "cutterMaxM",
            "previewPng",
            "sourcePreviewPng",
        }
        (args.output / "http-preview.png").write_bytes(png)
        recipe = {k: opts[k] for k in ("algorithm", "sourceSha256", "cutterMinM", "cutterMaxM")}
        recipe["expectedDerivedSha256"] = preview["derivedSha256"]
        assert (
            json.loads(
                post("surface-cut-derive", {**recipe, "expectedDerivedSha256": "0" * 64}, data)[
                    2
                ]
            )["code"]
            == 422
        )
        start = time.perf_counter()
        status, h, blob = post("surface-cut-derive", recipe, data)
        derive_elapsed = time.perf_counter() - start
        assert status == 200 and h["content-type"] == "model/gltf-binary", (status, h)
        assert hashlib.sha256(blob).hexdigest() == preview["derivedSha256"]
        assert h["x-glb-sha256"] == preview["derivedSha256"]
        assert h["cache-control"] == "private, no-store"
        assert hashlib.sha256(args.fixture.read_bytes()).hexdigest() == sha
        row = {k: v for k, v in preview.items() if k not in {"previewPng", "sourcePreviewPng"}}
        row.update(
            capability=capability,
            capability_elapsed_s=capability_elapsed,
            preview_elapsed_s=preview_elapsed,
            derive_elapsed_s=derive_elapsed,
            preview_bytes=len(png),
            source_preview_bytes=len(source_png),
            derived_bytes=len(blob),
            original_source_unchanged=True,
            bad_token=401,
            solid_route=404,
            bad_options_and_digest=422,
        )

        # Closed uniform box: shallow window removes only +Z front surface.
        # No solid Boolean or through-cut; inspect obliquely to see back wall.
        from workshop_render import renderer
        from workshop_render.geometry.glb import posed, read
        from workshop_render.geometry.glb_edit_study import _encode
        from workshop_render.runtime import configure_device

        box = tm.creation.box(extents=[1, 1, 1])
        source_box = _encode(
            box.vertices,
            box.faces,
            {"pbrMetallicRoughness": {"baseColorFactor": [0.4, 0.6, 0.8, 1]}},
        )
        box_opts = {
            "algorithm": "surface-window-v1",
            "sourceSha256": hashlib.sha256(source_box).hexdigest(),
            "cutterMinM": [-0.18, -0.2, 0.45],
            "cutterMaxM": [0.18, 0.2, 0.55],
        }
        afters = {}
        for view in ("front", "iso"):
            status, _, raw = post("surface-cut-preview", {**box_opts, "view": view}, source_box)
            result = json.loads(raw)
            assert status == 200 and result["code"] == 0, (status, result)
            afters[view] = result["data"]
        assert afters["front"]["derivedSha256"] == afters["iso"]["derivedSha256"]
        configure_device()
        iso_evidence = {
            "sourceSha256": box_opts["sourceSha256"],
            "derivedSha256": afters["iso"]["derivedSha256"],
            "cutterMinM": box_opts["cutterMinM"],
            "cutterMaxM": box_opts["cutterMaxM"],
        }
        try:
            scene = posed(
                [
                    (
                        {"id": "edit", "position": [0, 0, 0], "rotation": [0, 0, 0]},
                        read(source_box),
                    )
                ]
            )
            for view in ("front", "iso"):
                original = renderer.render(scene, {"view": view})
                before_png = base64.b64decode(afters[view]["sourcePreviewPng"], validate=True)
                assert before_png == base64.b64decode(original["image"], validate=True)
                after_png = base64.b64decode(afters[view]["previewPng"], validate=True)
                original_pixels = np.asarray(Image.open(io.BytesIO(before_png)).convert("RGBA"))
                edited_pixels = np.asarray(Image.open(io.BytesIO(after_png)).convert("RGBA"))
                assert original_pixels.shape == edited_pixels.shape
                changed = int(np.any(original_pixels != edited_pixels, axis=2).sum())
                (args.output / f"shallow-{view}-before.png").write_bytes(before_png)
                (args.output / f"shallow-{view}-after.png").write_bytes(after_png)
                iso_evidence[view + "ChangedPixels"] = changed
                iso_evidence[view + "BeforePngSha256"] = hashlib.sha256(before_png).hexdigest()
                iso_evidence[view + "AfterPngSha256"] = hashlib.sha256(after_png).hexdigest()
        finally:
            renderer.close_window()
        assert iso_evidence["isoChangedPixels"] > 0
        row["shallowClosedBoxReview"] = iso_evidence

        for key in ("memory.peak", "memory.events", "memory.max"):
            f = Path("/sys/fs/cgroup") / key
            if f.exists():
                row[key] = f.read_text().strip()
        (args.output / "http-report.json").write_text(
            json.dumps(row, indent=2), encoding="utf-8"
        )
        print(json.dumps(row), flush=True)
    finally:
        server.terminate()
        server.wait(timeout=20)
        log.close()


if __name__ == "__main__":
    main()
