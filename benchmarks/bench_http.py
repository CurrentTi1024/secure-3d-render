"""Local fixed-rate HTTP test of two private single-core Render processes. Requires httpx."""

import argparse
import asyncio
import ctypes
import json
import math
import os
import secrets
import socket
import sys
import time

from .bench_capacity import check, options, pin, sample


def serve(cpu, port):
    pin(cpu)
    import uvicorn

    from workshop_render import main as worker
    from workshop_render import renderer
    from workshop_render.geometry.glb import read
    from workshop_render.runtime import configure_device
    from workshop_render.samples import fixture
    configure_device()
    renderer.render(read(fixture("block")), {"view": "iso"})
    check("llvmpipe")
    uvicorn.run(worker.app, host="127.0.0.1", port=port, log_level="warning")


def peak(pid):
    if os.name != "nt":
        with open(f"/proc/{pid}/status") as f:
            return (
                int(next(line for line in f if line.startswith("VmHWM:")).split()[1])
                / 1024
            )
    kernel = ctypes.windll.kernel32
    kernel.OpenProcess.restype = ctypes.c_void_p
    h = ctypes.c_void_p(kernel.OpenProcess(0x1000, False, pid))
    if not h:
        return None
    try:
        values = (ctypes.c_size_t * 10)()
        if ctypes.windll.psapi.GetProcessMemoryInfo(
            h, ctypes.byref(values), ctypes.sizeof(values)
        ):
            return round(values[1] / 2**20, 1)
    finally:
        kernel.CloseHandle(h)


async def exercise(client, urls, case, rate, seconds, mix):
    assets, nodes = sample(case)
    files = {k: ("part.glb", v) for k, v in assets.items()}
    calls = rate * seconds
    start = time.perf_counter()

    async def one(i):
        due = start + i / rate
        await asyncio.sleep(max(0, due - time.perf_counter()))
        opts = options(nodes, mix[i % len(mix)], i)
        payload = json.dumps(dict(nodes=nodes, **opts))
        response = await client.post(
            urls[i % len(urls)] + "/api/render/v1/frame",
            files=files,
            data={"options": payload},
        )
        response.raise_for_status()
        if response.status_code != 200 or "image" not in (response.json().get("data") or {}):
            raise ValueError("No frame")
        return time.perf_counter() - due

    times = sorted(await asyncio.gather(*(one(i) for i in range(calls))))
    elapsed = time.perf_counter() - start
    print(
        "case/rps/n",
        case,
        rate,
        calls,
        "p50/p95/max ms",
        *(round(1000 * times[math.ceil(q * calls) - 1]) for q in (0.5, 0.95, 1.0)),
        "drain s",
        round(max(0, elapsed - seconds), 2),
        flush=True,
    )


async def run(args):
    import httpx

    token = secrets.token_hex(24)
    procs = []
    urls = []
    try:
        for cpu in args.cpus:
            with socket.socket() as s:
                s.bind(("127.0.0.1", 0))
                port = s.getsockname()[1]
            urls.append(f"http://127.0.0.1:{port}")
            procs.append(
                await asyncio.create_subprocess_exec(
                    sys.executable,
                    "-m",
                    "benchmarks.bench_http",
                    "--serve",
                    str(cpu),
                    str(port),
                    env=dict(os.environ, WORKER_TOKEN=token),
                )
            )
        async with httpx.AsyncClient(
            trust_env=False, timeout=45, headers={"Authorization": "Bearer " + token}
        ) as client:
            for url, proc in zip(urls, procs):
                for _ in range(150):
                    if proc.returncode is not None:
                        raise RuntimeError("Worker exited")
                    try:
                        resp = await client.post(url + "/api/render/v1/health", json={})
                        resp.raise_for_status()
                        if resp.json()["code"] != 0 or not resp.json()["data"]["ready"]:
                            raise RuntimeError("Worker reported not ready")
                        break
                    except httpx.ConnectError:
                        await asyncio.sleep(0.2)
                else:
                    raise TimeoutError(url)
            if args.teams:
                from .teams import exercise_teams

                for seconds in args.cycles:
                    await exercise_teams(client, urls, args.case, args.teams, seconds)
                    print("peak RSS MiB", [peak(p.pid) for p in procs], flush=True)
                return
            for spec in args.plan:
                case, rate, kind = spec.split(":")
                mix = {
                    "edit": ["pick", "release", "release", "pick"],
                    "preview": ["preview"],
                    "mix": [
                        "pick",
                        "preview",
                        "preview",
                        "release",
                        "preview",
                        "preview",
                    ],
                }[kind]
                print(kind, end=" ", flush=True)
                await exercise(client, urls, case, int(rate), args.seconds, mix)
                print("peak RSS MiB", [peak(p.pid) for p in procs], flush=True)
    finally:
        for p in procs:
            if p.returncode is None:
                p.terminate()
            await p.wait()


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--serve", nargs=2, type=int)
    p.add_argument("--cpus", nargs="+", type=int, default=[4, 8])
    p.add_argument("--seconds", type=int, default=12)
    p.add_argument(
        "--plan",
        nargs="+",
        default=[
            "2:8:edit",
            "5:3:edit",
            "5:8:edit",
            "dense:3:edit",
            "dense:8:edit",
            "5:15:preview",
        ],
    )
    p.add_argument("--teams", type=int, choices=range(1, 76), metavar="1-75")
    p.add_argument("--cycles", type=int, nargs="+", default=[50, 5])
    p.add_argument("--case", choices=["2", "5", "10"], default="5")
    args = p.parse_args()
    if min(args.cycles) < 1:
        p.error("Cycle duration must be positive")
    if args.serve:
        serve(*args.serve)
    else:
        asyncio.run(run(args))
