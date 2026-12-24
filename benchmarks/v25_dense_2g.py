"""V2.4 two distinct dense synthetic GLB CPU gate; uses a local strict-integrity image."""

import argparse
import base64
import concurrent.futures
import hashlib
import http.client
import io
import json
import math
import secrets
import statistics
import time
from pathlib import Path

from PIL import Image
from v23_four_pod_capacity import docker, fixture, health
from v23_lod_capacity import cgroup


def payload():
    assets = {"a0": fixture(707), "a1": fixture(706)}
    boundary = "wk" + secrets.token_hex(12)
    options = {
        "nodes": [
            {"id": f"m{i}", "asset": name, "position": [i * 1100, 0, 0], "rotation": [0, 0, 0]}
            for i, name in enumerate(assets)
        ],
        "interactionProxy": True,
        "cacheScope": "11111111-1111-4111-8111-111111111111",
        "view": "iso",
    }
    parts = [
        f'--{boundary}\r\nContent-Disposition: form-data; name="options"\r\n\r\n'.encode()
        + json.dumps(options).encode()
    ]
    for k, v in assets.items():
        parts.append(
            f'\r\n--{boundary}\r\nContent-Disposition: form-data; name="{k}"; '
            f'filename="synthetic.glb"\r\nContent-Type: model/gltf-binary\r\n'
            f"X-Render-Asset-Bytes: {len(v)}\r\n"
            f"X-Render-Asset-SHA256: {hashlib.sha256(v).hexdigest()}\r\n\r\n".encode()
            + v
        )
    parts.append(f"\r\n--{boundary}--\r\n".encode())
    body = b"".join(parts)
    return (
        body,
        boundary,
        {
            "faces": [999698, 996872],
            "source_bytes": [len(v) for v in assets.values()],
            "multipart_bytes": len(body),
        },
    )


def request(port, token, body, boundary):
    start = time.perf_counter()
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=25)
    try:
        conn.request(
            "POST",
            "/api/v1/render/frame",
            body=body,
            headers={
                "Authorization": "Bearer " + token,
                "Content-Type": "multipart/form-data; boundary=" + boundary,
            },
        )
        resp = conn.getresponse()
        result = json.loads(resp.read(12 * 1024**2 + 1024))
        row = {"http": resp.status, "code": result["code"]}
        if resp.status == 200 and result["code"] == 0:
            d = result["data"]
            assert d["approximate"] is True and d["originalTriangles"] == 1996570
            assert 0 < d["renderedTriangles"] <= 1000000
            with Image.open(io.BytesIO(base64.b64decode(d["image"], validate=True))) as image:
                assert image.format == "PNG" and image.size == (1000, 700)
                image.verify()
            row.update(
                original_triangles=d["originalTriangles"],
                rendered_triangles=d["renderedTriangles"],
                png_verified=True,
            )
    except Exception as exc:
        row = {"error": type(exc).__name__}
    finally:
        conn.close()
    return {**row, "wall_ms": (time.perf_counter() - start) * 1000}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--image", required=True)
    parser.add_argument("--render-commit", required=True)
    args = parser.parse_args()
    assert not args.output.exists(), "Refusing to replace existing evidence"
    body, boundary, sample = payload()
    token = secrets.token_hex(24)
    report = {
        "render_commit": args.render_commit,
        "image": docker("image", "inspect", args.image, "--format", "{{.Id}}"),
        "cpu_limit": 1,
        "memory_limit_mib": 2048,
        "inflight": 1,
        "samples": sample,
        "warmups": [],
        "runs": [],
        "cleanup": [],
    }
    items = []

    def save():
        args.output.write_text(json.dumps(report, indent=2), encoding="utf8")

    try:
        for _ in range(4):
            name = "wk-v25-perf-" + secrets.token_hex(5)
            ident = docker(
                "run",
                "-d",
                "--name",
                name,
                "--cpus=1",
                "--memory=2g",
                "--memory-swap=2g",
                "-p",
                "127.0.0.1::8921",
                "-e",
                "WORKER_TOKEN=" + token,
                "-e",
                "WORKER_MAX_INFLIGHT=1",
                "-e",
                "RENDER_REQUIRE_ASSET_INTEGRITY=1",
                args.image,
            )
            items.append((ident, name))
            save()
        ports = [int(docker("port", i, "8921/tcp").rsplit(":", 1)[-1]) for i, _ in items]
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            backend = [health(port) for port in ports]
            if all(x and x.get("ready") for x in backend):
                break
            time.sleep(1)
        else:
            raise RuntimeError("workers not ready")
        assert all(x["backend"] == "llvmpipe" for x in backend), backend
        report["health"] = backend
        for port in ports:
            row = request(port, token, body, boundary)
            report["warmups"].append(row)
            save()
            assert row.get("png_verified"), row
        for rate, seconds in [(1, 60), (2, 90)]:
            before = [cgroup(i) for i, _ in items]
            start = time.perf_counter()
            tasks = []
            with concurrent.futures.ThreadPoolExecutor(max_workers=12) as pool:
                for n in range(rate * seconds):
                    time.sleep(max(0, start + n / rate - time.perf_counter()))
                    tasks.append(pool.submit(request, ports[n % 4], token, body, boundary))
                rows = [task.result() for task in tasks]
            elapsed = time.perf_counter() - start
            after = [cgroup(i) for i, _ in items]
            good = sorted(r["wall_ms"] for r in rows if r.get("png_verified"))
            counts = {}
            for row in rows:
                key = (
                    str(row.get("http", "error")) + ":" + str(row.get("code", row.get("error")))
                )
                counts[key] = counts.get(key, 0) + 1
            run = {
                "offered_rps": rate,
                "seconds": seconds,
                "elapsed_s": elapsed,
                "counts": counts,
                "success_rps": len(good) / elapsed,
                "p50_ms": statistics.median(good) if good else None,
                "p95_ms": good[math.ceil(0.95 * len(good)) - 1] if good else None,
                "cgroups": [
                    {
                        "cpu_core_s": (b["cpu_usec"] - a["cpu_usec"]) / 1e6,
                        "peak_mib": b["memory_peak"] / 2**20,
                        "rss_hwm_mib": b["rss_hwm_kib"] / 1024,
                    }
                    for a, b in zip(before, after)
                ],
                "rows": rows,
            }
            report["runs"].append(run)
            save()
            print("phase", {k: v for k, v in run.items() if k != "rows"}, flush=True)
            if any(k not in ("200:0", "503:503") for k in counts):
                break
    except Exception as exc:
        report["failure"] = type(exc).__name__ + ": " + str(exc)
        raise
    finally:
        for ident, name in items:
            try:
                assert docker("inspect", ident, "--format", "{{.Name}}") == "/" + name
                state = json.loads(docker("inspect", ident, "--format", "{{json .State}}"))
                docker("rm", "-f", ident)
                report["cleanup"].append({"name": name, "state": state, "removed": True})
            except Exception as exc:
                report["cleanup"].append({"name": name, "error": type(exc).__name__})
        save()


if __name__ == "__main__":
    main()
