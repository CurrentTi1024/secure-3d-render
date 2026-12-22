"""Linux loopback VTK/EGL dense-scene probe; isolated worker per case."""

import argparse
import base64
import json
import os
import secrets
import socket
import statistics
import subprocess
import sys
import time
from pathlib import Path

import httpx

from benchmarks.bench_high_density import surface
from workshop_render.geometry.glb import binary

CASES = {
    "1m-one": ((707,), (0,)),
    "1m-plus-500k-unique": ((707, 500), (0, 1)),
    "3x500k-shared": ((500,), (0, 0, 0)),
    "3x500k-unique": ((500, 500, 500), (0, 1, 2)),
    "2x1m-unique-rejected": ((707, 707), (0, 1)),
}


def process_stats(pid):
    status = Path(f"/proc/{pid}/status").read_text()
    hwm = next(row for row in status.splitlines() if row.startswith("VmHWM:"))
    stat = Path(f"/proc/{pid}/stat").read_text().rsplit(") ", 1)[1].split()
    return (int(stat[11]) + int(stat[12])) / os.sysconf("SC_CLK_TCK"), int(hwm.split()[1]) / 1024


def exercise(name, grids, aliases, core, samples):
    assets = {}
    for i, grid in enumerate(grids):
        mesh = surface(grid)
        mesh.apply_scale([1, 1, 1 + 0.13 * i])
        assets[f"a{i}"] = binary(mesh)
    nodes = [
        {"id": f"m{i}", "asset": f"a{alias}", "position": [1100 * i, 0, 0], "rotation": [0, 0, 0]}
        for i, alias in enumerate(aliases)
    ]
    token = secrets.token_hex(24)
    env = dict(
        os.environ, WORKER_TOKEN=token, RENDER_DEVICE="auto",
        VTK_DEFAULT_OPENGL_WINDOW="vtkEGLRenderWindow",
        LIBGL_ALWAYS_SOFTWARE="1", GALLIUM_DRIVER="llvmpipe",
        LP_NUM_THREADS="1", VTK_SMP_MAX_THREADS="1", OMP_NUM_THREADS="1",
        OPENBLAS_NUM_THREADS="1", WORKER_MAX_INFLIGHT="1",
    )
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        command = [
            "taskset", "-c", str(core), sys.executable, "-m", "uvicorn",
            "workshop_render.main:app", "--fd", str(sock.fileno()), "--log-level", "info",
        ]
        with subprocess.Popen(command, env=env, pass_fds=(sock.fileno(),)) as proc:
            sock.close()
            try:
                with httpx.Client(
                    base_url=f"http://127.0.0.1:{port}/api/v1/render/",
                    timeout=30, trust_env=False, headers={"Authorization": "Bearer " + token},
                ) as client:
                    for _ in range(100):
                        if proc.poll() is not None:
                            raise RuntimeError("VTK worker exited")
                        try:
                            result = client.get("/health").raise_for_status()
                            assert result.json()["data"] == {"ready": True, "backend": "llvmpipe"}
                            break
                        except httpx.ConnectError:
                            time.sleep(0.1)
                    else:
                        raise RuntimeError("VTK worker not ready")
                    baseline = process_stats(proc.pid)[1]
                    files = {k: ("synthetic.glb", v) for k, v in assets.items()}
                    opts = {"nodes": nodes, "view": "iso"}
                    times = []
                    expected = 422 if name.endswith("-rejected") else 0
                    for _ in range(samples + 1):
                        before = process_stats(proc.pid)[0]
                        start = time.perf_counter()
                        result = client.post("frame", files=files, data={"options": json.dumps(opts)})
                        wall_ms = (time.perf_counter() - start) * 1000
                        cpu = process_stats(proc.pid)[0] - before
                        response = result.raise_for_status().json()
                        assert response["code"] == expected, response["message"]
                        if expected:
                            assert response["message"] == "Unsupported model or scene"
                        else:
                            assert base64.b64decode(response["data"]["image"]).startswith(
                                bytes.fromhex("89504e470d0a1a0a"),
                            )
                        times.append({"wall_ms": round(wall_ms, 1), "worker_core_s": round(cpu, 3)})
                    after = process_stats(proc.pid)[1]
                    return {
                        "case": name, "triangles": sum(2 * grids[i] ** 2 for i in aliases),
                        "distinct_glb_mib": round(sum(map(len, assets.values())) / 2**20, 2),
                        "instances": len(aliases), "process_core": core, "business_code": expected,
                        "startup_hwm_mib": round(baseline, 1), "final_hwm_mib": round(after, 1),
                        "first": times[0], "steady": times[1:],
                        "steady_wall_median_ms": statistics.median(t["wall_ms"] for t in times[1:]),
                        "steady_worker_core_s": statistics.mean(t["worker_core_s"] for t in times[1:]),
                    }
            finally:
                proc.terminate()
                proc.wait(20)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--core", type=int, default=min(os.sched_getaffinity(0)))
    parser.add_argument("--samples", type=int, choices=range(1, 9), default=4)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    rows = []
    for name, (grids, aliases) in CASES.items():
        row = exercise(name, grids, aliases, args.core, args.samples)
        rows.append(row)
        print(json.dumps(row), flush=True)
        args.output.write_text(json.dumps(rows, indent=2) + "\n", encoding="utf8")


if __name__ == "__main__":
    main()
