"""Native LOD public-model smoke with the real private HTTP entry point.

Run only with the 16-model explicitly approved public RobotLibrary manifest.
No external network, production token, or user assets are needed.
"""

import argparse
import base64
import hashlib
import io
import json
import os
import secrets
import threading
import time
from pathlib import Path

import httpx
import numpy as np
import uvicorn
from PIL import Image

MODELS = ("models/techman/techman-tm16x.zip", "models/techman/techman-tm20x.zip")


def run(public, output, larger=False):
    manifest = {r["file"]: r["sha256"] for r in json.loads((public / "manifest.json").read_text())}
    raw = {f"r{i}": (public / name).read_bytes() for i, name in enumerate(MODELS)}
    sha = {key: hashlib.sha256(data).hexdigest() for key, data in raw.items()}
    assert all(sha[f"r{i}"] == manifest[name] for i, name in enumerate(MODELS))
    os.environ["WORKER_TOKEN"] = secrets.token_hex(24)
    os.environ.pop("URDF_DISPLAY_LOD", None)
    os.environ["RENDER_REQUIRE_ASSET_INTEGRITY"] = "1"
    from workshop_render import main
    from workshop_render.geometry import native_lod

    # Run actual Uvicorn loopback in one isolated container, no published port.
    config = uvicorn.Config(main.app, host="127.0.0.1", port=8922, log_level="warning")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    report = {"fixtures": {name: sha[f"r{i}"] for i, name in enumerate(MODELS)}, "steps": []}
    try:
        with httpx.Client(
            base_url="http://127.0.0.1:8922",
            headers={"Authorization": "Bearer " + main.TOKEN},
            timeout=100,
            trust_env=False,
        ) as client:
            for _ in range(100):
                try:
                    health = client.get("/health").json()["data"]
                    if health and health["ready"]:
                        report["backend"] = health["backend"]
                        break
                except httpx.TransportError:
                    pass
                time.sleep(.1)
            else:
                raise RuntimeError("Render worker not ready")
            nodes = [
                {"id": f"n{i}", "asset": asset, "position": [x, 0, z], "rotation": [0, 0, 0]}
                for i, (asset, x, z) in enumerate([
                    ("r0", -2300, 0), ("r0", 0, 0), ("r0", 2300, 0),
                    ("r1", -1200, -2300), ("r1", 1200, -2300),
                ] + ([("r0", 3500, -2300)] if larger else []))
            ]
            opts = {"nodes": nodes, "rigs": list(raw), "view": "iso"}
            def upload(key, data, *, digest=None):
                return (key + ".zip", data, "application/octet-stream", {
                    "X-Render-Asset-Bytes": str(len(data)),
                    "X-Render-Asset-Sha256": digest or hashlib.sha256(data).hexdigest(),
                })

            files = {key: upload(key, data) for key, data in raw.items()}
            bad = {**files, "r0": upload("r0", raw["r0"], digest="0" * 64)}
            bad_response = client.post("/api/v1/render/frame",
                                       data={"options": json.dumps(opts)}, files=bad)
            assert bad_response.status_code == 503
            assert bad_response.headers["X-Render-Reject-Reason"] == "asset-integrity"
            assert native_lod._cache_bytes == 0
            missing_response = client.post("/api/v1/render/frame",
                                           data={"options": json.dumps(opts)},
                                           files={k: (k + ".zip", v) for k, v in raw.items()})
            assert missing_response.json()["code"] == 422
            assert "X-Render-Reject-Reason" not in missing_response.headers
            report["required_ingress"] = {"wrong_digest_status": bad_response.status_code,
                                          "wrong_digest_marker": bad_response.headers["X-Render-Reject-Reason"],
                                          "missing_manifest_code": missing_response.json()["code"]}

            def frame(options, step, expected, uploads=files):
                start = time.perf_counter()
                cpu = time.process_time()
                resp = client.post("/api/v1/render/frame",
                                   data={"options": json.dumps(options)}, files=uploads)
                body = resp.json()
                row = {"step": step, "status": resp.status_code, "code": body["code"],
                       "elapsed_s": time.perf_counter() - start,
                       "process_cpu_s": time.process_time() - cpu}
                report["steps"].append(row)
                if body["code"] != 0:
                    row["message"] = body["message"]
                else:
                    data = body["data"]
                    png = base64.b64decode(data["image"], validate=True)
                    assert Image.open(io.BytesIO(png)).size == (1000, 700)
                    (output / (step + ".png")).write_bytes(png)
                    row.update({k: data[k] for k in
                                ("approximate", "originalTriangles","renderedTriangles","span","center")
                                if k in data})
                    row["png_sha256"] = hashlib.sha256(png).hexdigest()
                    row["cache_bytes"] = native_lod._cache_bytes
                print(json.dumps(row), flush=True)
                assert body["code"] == expected, (step, row)
                return body["data"]

            exact = frame(opts, "exact", 0)
            # Select two interior pixels on real rendered native surfaces. The
            # exact cell picker must return identical distance before/after LOD.
            pixels = np.asarray(Image.open(output / "exact.png").convert("RGBA"))
            mask = pixels[:,:,3] == 255
            interior = mask & np.roll(mask, 3, 0) & np.roll(mask, -3, 0)
            interior &= np.roll(mask, 3, 1) & np.roll(mask, -3, 1)
            ys, xs = np.where(interior)
            assert len(xs) > 100
            left, right = int(np.argmin(xs)), int(np.argmax(xs))
            points = [[(float(xs[i]) + .5) / 1000, (float(ys[i]) + .5) / 700]
                      for i in (left, right)]
            def exact_distance():
                res = client.post("/api/v1/render/frame", files=files, data={"options": json.dumps({
                    **opts, "span": exact["span"], "center": exact["center"], "points": points,
                })})
                assert res.json()["code"] == 0, res.json()
                return res.json()["data"]["distance"]
            before_distance = exact_distance()
            assert before_distance > 0
            # Same camera for recomputed exact and candidate comparison.
            proxy = {**opts, "span": exact["span"], "center": exact["center"],
                     "interactionProxy": True,
                     "cacheScope": "11111111-1111-4111-8111-111111111111"}
            frame(proxy, "gate_off", 422)
            os.environ["URDF_DISPLAY_LOD"] = "1"
            reduced = frame(proxy, "cold_proxy", 0)
            assert reduced["originalTriangles"] == (4 if larger else 3) * 212150 + 2 * 191098
            assert reduced["renderedTriangles"] <= 1_000_000 and reduced["approximate"]
            a = np.asarray(Image.open(output / "exact.png").convert("RGBA"))
            b = np.asarray(Image.open(output / "cold_proxy.png").convert("RGBA"))
            mask_a, mask_b = a[:,:,3] > 100, b[:,:,3] > 100
            union = np.count_nonzero(mask_a | mask_b)
            report["same_camera"] = {
                "foreground_iou": np.count_nonzero(mask_a & mask_b) / max(1, union),
                "changed_pixels": int(np.count_nonzero(np.any(a != b, axis=2))),
                "foreground_rgb_mae": float(np.mean(np.abs(a[:,:,:3][mask_a & mask_b].astype(float) -
                                                          b[:,:,:3][mask_a & mask_b]))),
            }
            assert exact_distance() == before_distance
            report["exact_measurement_mm_before_after"] = [before_distance, before_distance]
            # Actual six-view native proxy path, same authoritative camera bounds
            # and validated bytes. Do not export or expose source geometry.
            six = client.post("/api/v1/render/preview-six", files=files,
                              data={"options": json.dumps(proxy)}).json()
            assert six["code"] == 0 and six["data"]["approximate"]
            assert six["data"]["renderedTriangles"] == reduced["renderedTriangles"]
            views = six["data"]["views"]
            assert set(views) == {"front", "back", "left", "right", "top", "bottom"}
            report["six_view"] = {name: hashlib.sha256(base64.b64decode(data)).hexdigest()
                                  for name, data in views.items()}
            assert all(Image.open(io.BytesIO(base64.b64decode(data))).size == (512, 360)
                       for data in views.values())
            # Vary one native articulation, reusing identical source/target.
            rig_response = client.post("/api/v1/render/rig", files={"file": files["r0"]}).json()
            slider = rig_response["data"]["controls"][0]
            value = float(np.clip(slider["default"] + .35, slider["lower"], slider["upper"]))
            if value == slider["default"]:
                value = float(np.clip(slider["default"] - .35, slider["lower"], slider["upper"]))
            nodes[0]["joints"] = {slider["name"]: value}
            report["joint"] = {"name": slider["name"], "before": slider["default"], "after": value}
            moved = frame(proxy, "moved_proxy", 0)
            assert moved["renderedTriangles"] == reduced["renderedTriangles"]
            assert report["steps"][-1]["png_sha256"] != report["steps"][-2]["png_sha256"]
            assert native_lod._cache_bytes <= native_lod.CACHE_BYTES
            # Fourteen repeats of TM16X retain a protected minimum >1M while
            # original count (2,970,100) stays inside the 3M display input cap.
            many = [{"id": f"floor{i}", "asset": "r0", "position": [i*1500,0,0],
                     "rotation": [0,0,0]} for i in range(14)]
            frame({**proxy, "nodes": many, "rigs": ["r0"]}, "protected_floor", 422,
                  {"r0": files["r0"]})
            assert "Protected model minimum" in report["steps"][-1]["message"]
            # Exact paths still reject explicit proxy use for picks.
            frame({**proxy, "points": [[.5,.5]]}, "proxy_pick_rejected", 422)
            assert all(hashlib.sha256((public / name).read_bytes()).hexdigest() == sha[f"r{i}"]
                       for i, name in enumerate(MODELS))
            report["source_unchanged"] = True
            report["successful"] = True
    finally:
        server.should_exit = True
        thread.join(20)
        report["worker_stopped"] = not thread.is_alive()
        report["memory_peak_mib"] = int(Path("/sys/fs/cgroup/memory.peak").read_text()) / 2**20
        status = Path("/proc/self/status").read_text().splitlines()
        report["rss_peak_mib"] = int(next(s.split()[1] for s in status if s.startswith("VmHWM:"))) / 1024
        report["memory_events"] = Path("/sys/fs/cgroup/memory.events").read_text()
        (output / "report.json").write_text(json.dumps(report, indent=2) + "\n")
        print(json.dumps(report), flush=True)


def cli():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("public", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--larger", action="store_true")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    run(args.public, args.output, args.larger)


if __name__ == "__main__":
    cli()
