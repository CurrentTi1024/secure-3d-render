"""Mixed public native URDF + synthetic dense GLB pressure, four disposable CPU pods."""

import argparse
import concurrent.futures as futures
import hashlib
import json
import math
import secrets
import statistics
import time
from pathlib import Path
from uuid import UUID

from mixed_req_v25 import req
from v23_four_pod_capacity import docker, fixture, health
from v23_lod_capacity import cgroup

IMAGE = "workshop-render:v24-g5-0de9be9-local"
SAMPLES = {
    "arm": ("AgileX/nero_description-0f78c9-roslayout.zip", 256485),
    "gripper": ("AgileX/agx_gripper_description-91a67a-roslayout.zip", 40928),
    "dog": ("Unitree/b1-84c2e0.zip", 787407),
    "humanoid": ("Unitree/g1_pl-11a8b6.zip", 430059),
}
DENSE_FACES = 2 * 707**2


def payload(assets, case, scope, step, action):
    aliases = {
        "fab_arm": ("machine", "arm", "gripper"),
        "fab_dog": ("machine", "dog"),
        "dual_arm": ("machine", "arm", "arm", "gripper"),
        "protected_overflow": ("dog", "humanoid"),
    }[case]
    names = tuple(dict.fromkeys(aliases))
    boundary = "wk" + secrets.token_hex(12)
    opts = {
        "nodes": [
            {
                "id": f"m{i}",
                "asset": a,
                "position": [i * 1600, 0, 0],
                "rotation": [0, 0, step % 5 * 8],
                **({"joints": {"FR_hip_joint": (step % 5) * 0.1}} if a == "dog" else {}),
            }
            for i, a in enumerate(aliases)
        ],
        "rigs": [a for a in names if a != "machine"],
        "interactionProxy": True,
        "cacheScope": scope,
    }
    if action == "frame":
        opts["view"] = "iso"
    parts = [
        f'--{boundary}\r\nContent-Disposition: form-data; name="options"\r\n\r\n'.encode()
        + json.dumps(opts).encode()
    ]
    for name in names:
        ext = "glb" if name == "machine" else "zip"
        typ = "model/gltf-binary" if ext == "glb" else "application/zip"
        parts.append(
            f'\r\n--{boundary}\r\nContent-Disposition: form-data; name="{name}"; filename="{name}.{ext}"\r\nContent-Type: {typ}\r\nX-Render-Asset-Bytes: {len(assets[name])}\r\nX-Render-Asset-SHA256: {hashlib.sha256(assets[name]).hexdigest()}\r\n\r\n'.encode()
            + assets[name]
        )
    parts.append(f"\r\n--{boundary}--\r\n".encode())
    return b"".join(parts), boundary


def summarize(rows, elapsed):
    good = [r["wall_ms"] for r in rows if r.get("http") == 200 and r.get("code") == 0]
    successful = sorted(good)
    buckets = {}
    for r in rows:
        key = f"{r.get('http', 'exception')}:{r.get('code', r.get('error', ''))}"
        buckets[key] = buckets.get(key, 0) + 1
    return {
        "counts": buckets,
        "success_rps": len(good) / elapsed,
        "p50_ms": statistics.median(good) if good else None,
        "p95_ms": successful[math.ceil(0.95 * len(good)) - 1] if good else None,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("fixtures", type=Path, help="official-batch-20261218/ready directory")
    parser.add_argument("output", type=Path)
    parser.add_argument("--image", default=IMAGE, help="locally built Render image/tag")
    parser.add_argument("--seconds", type=int, default=60, choices=range(20, 121))
    parser.add_argument("--memory-mib", type=int, choices=(1024, 1536, 2048), default=1024)
    parser.add_argument(
        "--rates", type=float, choices=(0.5, 1.0, 2.0), nargs="+", default=[1.0, 2.0]
    )
    parser.add_argument("--teams", type=int, choices=range(1, 9), default=1)
    args = parser.parse_args()
    assert not args.output.exists(), "Refusing to overwrite evidence"
    assets = {name: (args.fixtures / path).read_bytes() for name, (path, _) in SAMPLES.items()}
    assets["machine"] = fixture(707)
    report = {
        "image": docker("image", "inspect", args.image, "--format", "{{.Id}}"),
        "runtime_commit": "0de9be9a8244cedc310a18b0d3792e920a786b5c",
        "main_commit": "1255c56a2345984a050f7ba7539eedf015aa86db",
        "samples": {
            k: {"bytes": len(v), "sha256": hashlib.sha256(v).hexdigest()}
            for k, v in assets.items()
        },
        "memory_mib": args.memory_mib,
        "strict_integrity": True,
        "synthetic_machine": True,
        "teams": args.teams,
        "warmup": [],
        "runs": [],
        "cleanup": [],
        "created_containers": [],
    }
    token = secrets.token_hex(24)
    items = []
    cases = ("fab_arm", "fab_dog", "dual_arm")
    scopes = [str(UUID(int=0x11111111111141118111111111111111 + i)) for i in range(args.teams)]
    original = {
        "fab_arm": DENSE_FACES + 256485 + 40928,
        "fab_dog": DENSE_FACES + 787407,
        "dual_arm": DENSE_FACES + 2 * 256485 + 40928,
    }

    def send(port, case, step, action):
        start = time.perf_counter()
        try:
            b, boundary = payload(
                assets, case, scopes[(step // 4 + step) % len(scopes)], step, action
            )
            row = req(port, token, b, boundary, action)
            if row.get("code") == 0:
                assert row["originalTriangles"] == original[case], row
                assert 0 < row["renderedTriangles"] <= 1_000_000 and row["approximate"], row
        except Exception as exc:
            row = {"error": type(exc).__name__, "wall_ms": 1000 * (time.perf_counter() - start)}
        return {"case": case, "action": action, **row}

    try:
        for _ in range(4):
            name = "wk-v25-mixed-" + secrets.token_hex(6)
            ident = docker(
                "run",
                "-d",
                "--name",
                name,
                "--cpus=1",
                f"--memory={args.memory_mib}m",
                f"--memory-swap={args.memory_mib}m",
                "-p",
                "127.0.0.1::8921",
                "-e",
                "WORKSHOP_INTERNAL_API_KEY=" + token,
                "-e",
                "WORKER_MAX_INFLIGHT=1",
                "-e",
                "OPENBLAS_NUM_THREADS=1",
                "-e",
                "RENDER_REQUIRE_ASSET_INTEGRITY=1",
                args.image,
            )
            items.append((ident, name))
            report["created_containers"].append({"id": ident, "name": name})
            args.output.write_text(json.dumps(report, indent=2), encoding="utf8")
        ports = [
            int(docker("port", ident, "8921/tcp").rsplit(":", 1)[-1]) for ident, _ in items
        ]
        deadline = time.monotonic() + 90
        while time.monotonic() < deadline:
            if all((health(p) or {}).get("ready") for p in ports):
                break
            time.sleep(1)
        else:
            raise RuntimeError("worker not ready")
        # Rotate workload type across replicas: process-local cache cannot mask all cold requests.
        for i, p in enumerate(ports):
            row = send(p, cases[i % 3], i, "frame")
            report["warmup"].append(row)
            print("warmup", row, flush=True)
            assert row.get("code") == 0, row
        reject = send(ports[0], "protected_overflow", 0, "frame")
        report["protected_overflow"] = reject
        assert reject.get("code") == 422, reject
        for rate in args.rates:
            before = [cgroup(i) for i, _ in items]
            begin = time.perf_counter()
            tasks = []
            with futures.ThreadPoolExecutor(max_workers=12) as pool:
                for i in range(int(rate * args.seconds)):
                    time.sleep(max(0, begin + i / rate - time.perf_counter()))
                    tasks.append(
                        pool.submit(
                            send,
                            ports[i % 4],
                            cases[(i // 4 + i) % 3],
                            i,
                            "preview-views" if i % 10 == 9 else "frame",
                        )
                    )
                rows = [f.result() for f in tasks]
            elapsed = time.perf_counter() - begin
            after = [cgroup(i) for i, _ in items]
            run = {
                "offered_rps": rate,
                "seconds": args.seconds,
                "rows": rows,
                **summarize(rows, elapsed),
                "cgroups": [
                    {
                        "cpu_core_s": (b["cpu_usec"] - a["cpu_usec"]) / 1e6,
                        "peak_mib": b["memory_peak"] / 2**20,
                        "rss_hwm_mib": b["rss_hwm_kib"] / 1024,
                    }
                    for a, b in zip(before, after)
                ],
            }
            report["runs"].append(run)
            print("result", {k: v for k, v in run.items() if k != "rows"}, flush=True)
            args.output.write_text(json.dumps(report, indent=2), encoding="utf8")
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
        args.output.write_text(json.dumps(report, indent=2), encoding="utf8")


if __name__ == "__main__":
    main()
