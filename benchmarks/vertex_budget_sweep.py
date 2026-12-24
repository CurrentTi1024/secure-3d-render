"""Synthetic vertex-count sweep against the real private CPU HTTP renderer.

Run one case per isolated Linux container, CPU=1, RAM=2 GiB, network=none.
The clients and fixture generation share the cgroup, so cgroup peak is
conservative; report native server VmHWM separately. No production assets.
"""

import argparse
import base64
import hashlib
import http.client
import io
import json
import math
import os
import secrets
import socket
import statistics
import subprocess
import sys
import time
from pathlib import Path

from glb_dense_window_study import dense_model, memory_stats
from PIL import Image
from v23_four_pod_capacity import fixture

from workshop_render.geometry.glb_edit_study import _json

CASES = {
    "250k-one": ((499,), (0,), False),
    "250k-three-distinct": ((499, 498, 497), (0, 1, 2), False),
    "500k-one-textured": ((499,), (0,), True),
    "500k-two-distinct": ((706, 705), (0, 1), False),
    "500k-three-shared": ((706,), (0, 0, 0), False),
}
SCOPE = "11111111-1111-4111-8111-111111111111"


def asset_info(raw):
    doc = _json(raw)
    p = [primitive for mesh in doc["meshes"] for primitive in mesh["primitives"]]
    return {
        "indexed_vertices": sum(
            doc["accessors"][x["attributes"]["POSITION"]]["count"] for x in p
        ),
        "triangles": sum(doc["accessors"][x["indices"]]["count"] // 3 for x in p),
        "bytes": len(raw),
        "sha256": hashlib.sha256(raw).hexdigest(),
        "embedded_images": len(doc.get("images", [])),
    }


def payload(assets, occurrences, *, display):
    boundary = "wk" + secrets.token_hex(12)
    info = {
        "nodes": [
            {
                "id": f"m{i}",
                "asset": f"a{k}",
                "position": [i * 2200, 0, 0],
                "rotation": [0, 0, 0],
            }
            for i, k in enumerate(occurrences)
        ],
        "view": "iso",
    }
    if display:
        info.update(interactionProxy=True, cacheScope=SCOPE)
    parts = [
        f'--{boundary}\r\nContent-Disposition: form-data; name="options"\r\n\r\n'.encode()
        + json.dumps(info).encode()
    ]
    for i, raw in enumerate(assets):
        parts.append(
            (
                f'\r\n--{boundary}\r\nContent-Disposition: form-data; name="a{i}"; '
                f'filename="synthetic.glb"\r\nContent-Type: model/gltf-binary\r\n'
                f"X-Render-Asset-Bytes: {len(raw)}\r\n"
                f"X-Render-Asset-SHA256: {hashlib.sha256(raw).hexdigest()}\r\n\r\n"
            ).encode()
            + raw
        )
    parts.append(f"\r\n--{boundary}--\r\n".encode())
    return b"".join(parts), boundary


def cpu_and_rss(pid):
    status = Path(f"/proc/{pid}/status").read_text()
    hwm = next(row for row in status.splitlines() if row.startswith("VmHWM:"))
    stat = Path(f"/proc/{pid}/stat").read_text().rsplit(") ", 1)[1].split()
    return (int(stat[11]) + int(stat[12])) / os.sysconf("SC_CLK_TCK"), int(
        hwm.split()[1]
    ) / 1024


def send(port, method, route, headers=None, body=None):
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=90)
    t = time.perf_counter()
    try:
        connection.request(method, route, body=body, headers=headers or {})
        response = connection.getresponse()
        result = json.loads(response.read(12 * 1024**2 + 1024))
        return response.status, result, (time.perf_counter() - t) * 1000
    finally:
        connection.close()


def measure(proc, port, token, body, boundary):
    before = cpu_and_rss(proc.pid)[0]
    status, envelope, ms = send(
        port,
        "POST",
        "/api/v1/render/frame",
        {
            "Authorization": "Bearer " + token,
            "Content-Type": "multipart/form-data; boundary=" + boundary,
        },
        body,
    )
    cpu, rss = cpu_and_rss(proc.pid)
    assert set(envelope) == {"code", "message", "data"}
    row = {
        "http": status,
        "code": envelope["code"],
        "wall_ms": ms,
        "server_core_s": cpu - before,
        "server_rss_hwm_mib": rss,
    }
    if status == 200 and envelope["code"] == 0:
        data = envelope["data"]
        with Image.open(io.BytesIO(base64.b64decode(data["image"], validate=True))) as image:
            assert image.format == "PNG" and image.size == (1000, 700)
            image.verify()
        row.update(
            {k: data[k] for k in ("approximate", "originalTriangles", "renderedTriangles")}
        )
        row["verified_png"] = True
    else:
        row["message"] = envelope["message"]
    return row


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", choices=CASES, required=True)
    parser.add_argument("--samples", type=int, default=5, choices=range(3, 21))
    args = parser.parse_args()
    grids, occurrences, texture = CASES[args.case]
    assets = [
        dense_model(4 * n * n, texture_size=1024)[0] if texture else fixture(n) for n in grids
    ]
    descriptions = [asset_info(raw) for raw in assets]
    faces = sum(descriptions[i]["triangles"] for i in occurrences)
    vertices = sum(descriptions[i]["indexed_vertices"] for i in occurrences)
    token = secrets.token_hex(24)
    report = {
        "case": args.case,
        "assets": descriptions,
        "instances": list(occurrences),
        "scene_original_triangles": faces,
        "scene_indexed_vertices_with_occurrences": vertices,
        "texture_pixels_unique_per_asset": 1024**2 if texture else 0,
        "texture_pixels_expanded_per_asset": 2 * 1024**2 if texture else 0,
        "cgroup_before": memory_stats(),
        "cpu_max": Path("/sys/fs/cgroup/cpu.max").read_text().strip(),
        "warm_samples": args.samples,
    }
    env = dict(
        os.environ,
        WORKER_TOKEN=token,
        RENDER_DEVICE="cpu",
        GLB_SURFACE_EDIT="0",
        RENDER_REQUIRE_ASSET_INTEGRITY="1",
        WORKER_MAX_INFLIGHT="1",
        OPENBLAS_NUM_THREADS="1",
        OMP_NUM_THREADS="1",
        LP_NUM_THREADS="1",
        VTK_SMP_MAX_THREADS="1",
    )
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        command = [
            sys.executable,
            "-m",
            "uvicorn",
            "workshop_render.main:app",
            "--fd",
            str(sock.fileno()),
            "--log-level",
            "warning",
            "--no-proxy-headers",
        ]
        proc = subprocess.Popen(command, env=env, pass_fds=(sock.fileno(),), stdout=sys.stderr)
        sock.close()
        try:
            deadline = time.monotonic() + 60
            while time.monotonic() < deadline:
                if proc.poll() is not None:
                    raise RuntimeError("Render exited during startup")
                try:
                    status, obj, _ = send(port, "GET", "/health")
                    if status == 200 and obj["data"] == {"ready": True, "backend": "llvmpipe"}:
                        report["health"] = obj["data"]
                        break
                except OSError:
                    pass
                time.sleep(0.2)
            else:
                raise RuntimeError("CPU Render not ready")
            body, boundary = payload(assets, occurrences, display=True)
            display = [
                measure(proc, port, token, body, boundary) for _ in range(args.samples + 1)
            ]
            for row in display:
                assert row.get("verified_png") and row["originalTriangles"] == faces, row
                assert 0 < row["renderedTriangles"] <= 1_000_000, row
                assert row["approximate"] == (row["renderedTriangles"] < faces), row
            report["display_cold"] = display[0]
            report["display_warm"] = display[1:]
            values = sorted(row["wall_ms"] for row in display[1:])
            report["display_warm_p50_ms"] = statistics.median(values)
            report["display_warm_p95_ms"] = values[math.ceil(0.95 * len(values)) - 1]
            # Release client multipart before recreating the exact payload.
            del body
            body, boundary = payload(assets, occurrences, display=False)
            precise = measure(proc, port, token, body, boundary)
            if faces <= 1_500_000:
                assert precise.get("verified_png") and precise["approximate"] is False, precise
                assert precise["renderedTriangles"] == precise["originalTriangles"] == faces, (
                    precise
                )
            else:
                assert (precise["http"], precise["code"]) == (200, 422), precise
            assert [hashlib.sha256(raw).hexdigest() for raw in assets] == [
                x["sha256"] for x in descriptions
            ]
            report["exact"] = precise
            report["source_sha_unchanged"] = True
            report["cgroup_after"] = memory_stats()
            assert report["cgroup_after"]["memory.max"] == str(2 * 1024**3)
            quota, period = map(int, report["cpu_max"].split())
            assert quota == period
            events = dict(
                line.split() for line in report["cgroup_after"]["memory.events"].splitlines()
            )
            assert events["oom_kill"] == "0"
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=20)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=10)
                raise RuntimeError("Render failed bounded shutdown") from None
        report["server_exit"] = proc.returncode
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
