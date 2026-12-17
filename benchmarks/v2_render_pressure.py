"""Loopback-only native VTK load probe with generated assets, not a capacity certification."""

import argparse
import asyncio
import json
import os
import secrets
import socket
import subprocess
import sys
from time import perf_counter

import httpx

from workshop_render.samples import fixture


def stats(results):
    times = sorted(elapsed for status, elapsed in results if status == 200)
    return {
        "status": {str(s): sum(code == s for code, _ in results) for s in sorted({r[0] for r in results})},
        "p95_ok_ms": round(times[(95 * len(times) - 1) // 100], 1) if times else None,
    }


async def probe(port, token, process, burst):
    async with httpx.AsyncClient(
        base_url=f"http://127.0.0.1:{port}",
        headers={"Authorization": f"Bearer {token}"},
        limits=httpx.Limits(max_connections=burst + 10),
        timeout=30,
        trust_env=False,
    ) as client:
        for _ in range(100):
            if process.poll() is not None:
                raise RuntimeError("VTK worker terminated while starting")
            try:
                health = await client.get("/health")
                health.raise_for_status()
                break
            except httpx.TransportError:
                await asyncio.sleep(0.1)
        else:
            raise RuntimeError("VTK worker never became ready")

        model = fixture("chamber")
        options = json.dumps({
            "view": "iso",
            "nodes": [
                {"id": f"unit-{i}", "asset": "model", "scale": [1, 1, 1],
                 "position": [float(i % 3), float(i // 3), 0.0], "rotation": [0, 0, 0]}
                for i in range(5)
            ],
        })

        async def call(path):
            start = perf_counter()
            if path == "health":
                response = await client.get("/health")
            else:
                response = await client.post(
                    f"/internal/{path}", data={"options": options},
                    files={"model": ("synthetic.glb", model)},
                )
            return response.status_code, (perf_counter() - start) * 1000

        async def scheduled(path, delay):
            await asyncio.sleep(delay)
            return await call(path)

        steady = await asyncio.gather(*(scheduled("frame", i / 3) for i in range(21)))
        pressure = await asyncio.gather(
            *(call("frame") for _ in range(burst)),
            *(scheduled("health", i / 10) for i in range(10)),
        )
        previews = [await call("preview-six") for _ in range(8)]
        recovered = await call("frame")
        print(json.dumps({
            "backend": health.json()["backend"], "steady_3rps": stats(steady),
            "burst_frames": stats(pressure[:burst]), "burst_health": stats(pressure[burst:]),
            "six_view_sets": stats(previews), "recovered_frame": recovered[0],
        }, indent=2))
        if (
            any(status != 200 for status, _ in [*steady, *previews, recovered])
            or any(status not in (200, 503) for status, _ in pressure[:burst])
            or not any(status == 200 for status, _ in pressure[:burst])
            or (burst >= 10 and not any(status == 503 for status, _ in pressure[:burst]))
            or any(status != 200 for status, _ in pressure[burst:])
        ):
            raise SystemExit(1)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--burst", type=int, default=75)
    args = parser.parse_args()
    if not 1 <= args.burst <= 150:
        parser.error("burst must be between 1 and 150")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    token = secrets.token_urlsafe(32)
    with subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "workshop_render.main:app", "--host", "127.0.0.1",
         "--port", str(port), "--no-access-log"],
        env=dict(os.environ, WORKER_TOKEN=token, RENDER_DEVICE="cpu", WORKER_MAX_INFLIGHT="3"),
    ) as process:
        try:
            asyncio.run(probe(port, token, process, args.burst))
        finally:
            process.terminate()
            process.wait(timeout=10)


if __name__ == "__main__":
    main()
