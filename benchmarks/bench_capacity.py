"""Render capacity probe. Run in an isolated process, never in an active worker."""

import argparse
import base64
import ctypes
import math
import os
from pathlib import Path
from statistics import mean, median
from time import perf_counter, process_time


def pin(cpu):
    if cpu is None:
        return
    if os.name == "nt":
        lib = ctypes.windll.kernel32
        proc = ctypes.c_void_p(-1)
        mask, system = ctypes.c_size_t(), ctypes.c_size_t()
        target = 1 << cpu
        if not lib.SetProcessAffinityMask(proc, ctypes.c_size_t(target)):
            raise ctypes.WinError()
        if (
            not lib.GetProcessAffinityMask(
                proc, ctypes.byref(mask), ctypes.byref(system)
            )
            or mask.value != target
        ):
            raise RuntimeError("CPU affinity failed")
    else:
        os.sched_setaffinity(0, {cpu})
        assert os.sched_getaffinity(0) == {cpu}


def sample(case):
    from workshop_render.samples import fixture

    heavy = case in {"dense", "texture", "proxy"}
    count = 5 if heavy else int(case)
    assets = {"a": fixture("chamber"), "b": fixture("arm")}
    if heavy:
        import trimesh as tm

        from workshop_render.geometry.glb import binary

        mesh = tm.creation.icosphere(
            subdivisions=7 if case == "texture" else 6, radius=0.42
        )
        if case in {"texture", "proxy"}:
            import numpy as np
            from PIL import Image

            # Deterministic, synthetic material. No user geometry or images.
            side = 512 if case == "proxy" else 2048
            pixels = np.random.default_rng(7).integers(
                0, 256, (side, side, 3), dtype=np.uint8
            )
            image = Image.fromarray(pixels)
            uv = mesh.vertices[:, :2] / 0.84 + 0.5
            mesh.visual = tm.visual.TextureVisuals(
                uv=uv, material=tm.visual.material.PBRMaterial(baseColorTexture=image)
            )
        assets["c"] = binary(tm.Scene(mesh))
    nodes = [
        {
            "id": str(i),
            "asset": "ab"[i % 2],
            "position": [i * 1100, 0, 0],
            "rotation": [0, 0, 0],
        }
        for i in range(count)
    ]
    if heavy:
        nodes[-1]["asset"] = "c"
    return assets, nodes


def options(nodes, kind, i):
    # Front of chamber, off-centre for multi-part scenes. Keep the same pick target.
    mid = (len(nodes) - 1) * 550
    span = 2050 + (len(nodes) - 2) * 800
    opts = {"view": "front", "center": [mid, 650, 0], "span": span}
    if kind == "pick":
        opts["points"] = [[0.5 - mid * 0.7 / span, 0.5 + 0.47 * 1000 / span]]
    elif kind == "release":
        opts["selected"] = "1"
    if kind != "pick":
        nodes[1]["rotation"] = [0, i * 4 % 360, 0]
        opts.update(view="orbit", azimuth=28, elevation=15)
    return opts


def check(expected):
    from workshop_render import renderer

    caps = renderer.window.ReportCapabilities().splitlines()
    device = next(line for line in caps if "renderer string" in line)
    print(renderer.window.GetClassName(), device, flush=True)
    if expected.lower() not in device.lower():
        raise RuntimeError(f"Requested {expected}, got {device}")


def run(args):
    from workshop_render import renderer
    from workshop_render.geometry.glb import posed, read

    print(
        "cpu",
        args.cpu,
        "samples",
        args.samples,
        "size",
        renderer.W,
        renderer.H,
        flush=True,
    )
    first = True
    for case in args.cases:
        sources, nodes = sample(case)
        for kind in ["preview", "pick", "release"]:
            elapsed = []
            cost = []
            for i in range(args.samples + 2):
                opts = options(nodes, kind, i)
                wall, cpu = perf_counter(), process_time()
                assets = {k: read(v) for k, v in sources.items()}
                scene = posed([(n, assets[n["asset"]]) for n in nodes])
                result = renderer.render(scene, opts)
                ms = 1000 * (perf_counter() - wall)
                cpu_ms = 1000 * (process_time() - cpu)
                if first:
                    check(args.expect)
                    print("cold ms", round(ms, 1), flush=True)
                    first = False
                if kind == "pick" and result["selected"] != "0":
                    raise RuntimeError("Pick mismatch")
                if i >= 2:
                    elapsed.append(ms)
                    cost.append(cpu_ms)
                if i == 2 and args.out:
                    args.out.mkdir(parents=True, exist_ok=True)
                    (args.out / f"{case}-{kind}.png").write_bytes(
                        base64.b64decode(result["image"])
                    )
            faces = sum(len(m.faces) for m in scene.geometry.values())
            print(
                case,
                faces,
                kind,
                "median/p95/meanCPU ms",
                *(
                    round(t, 1)
                    for t in (
                        median(elapsed),
                        sorted(elapsed)[math.ceil(0.95 * len(elapsed)) - 1],
                        mean(cost),
                    )
                ),
                flush=True,
            )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument(
        "--expect", required=True, help="Substring of the actual OpenGL renderer string"
    )
    p.add_argument("--cpu", type=int)
    p.add_argument("--samples", type=int, default=20)
    p.add_argument("--cases", nargs="+", default=["2", "5", "dense", "10"])
    p.add_argument("--out", type=Path)
    args = p.parse_args()
    pin(args.cpu)
    run(args)
