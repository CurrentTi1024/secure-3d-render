"""Linux-only isolated native and private-ASGI Fab capacity diagnostic.

No production limits are changed; native lower-layer tests above the HTTP
instance limit are deliberately *not* route acceptance or deployment proof.
"""

import argparse
import asyncio
import base64
import hashlib
import io
import json
import math
import os
import resource
import secrets
import statistics
import subprocess
import sys
import time
from pathlib import Path

MODES = ("shared", "distinct", "mixed-shared", "mixed-distinct")
NODES = (8, 24, 25, 48, 96)
SCOPE = "11111111-1111-4111-8111-111111111111"
VIEWPORT = (800, 600)
MIB = 1024**2


def isolate():
    # Child-only CPU policy; no shared workstation, external storage or listeners.
    os.sched_setaffinity(0, {min(os.sched_getaffinity(0))})
    os.environ.update(
        PYTHONDONTWRITEBYTECODE="1",
        LP_NUM_THREADS="1",
        VTK_SMP_MAX_THREADS="1",
        OPENBLAS_NUM_THREADS="1",
        OMP_NUM_THREADS="1",
        LIBGL_ALWAYS_SOFTWARE="1",
        GALLIUM_DRIVER="llvmpipe",
        MESA_SHADER_CACHE_DISABLE="true",
        RENDER_PROXY_CACHE_ENABLED="0",
        RENDER_REQUIRE_ASSET_INTEGRITY="1",
        WORKER_MAX_INFLIGHT="1",
        WORKER_MAX_EGRESS="2",
        WORKSHOP_ENV="development",
        WORKSHOP_INTERNAL_API_KEY=secrets.token_hex(32),
    )


def rss_peak():
    return round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 2)


def read_text(path):
    try:
        return Path(path).read_text().strip()
    except OSError:
        return None


def process_rss(pid):
    text = read_text(f"/proc/{pid}/status") or ""
    for line in text.splitlines():
        if line.startswith("VmRSS:"):
            return int(line.split()[1]) / 1024
    return 0


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def position(index, n):
    side = math.ceil(math.sqrt(n))
    return [(index % side) * 2600, 0, (index // side) * 2600]


def node(index, n, asset):
    return {
        "id": str(index),
        "asset": asset,
        "position": position(index, n),
        "rotation": [0, 0, 0],
    }


def data_fixture(n, target, mode):
    from benchmarks.bench_high_density import surface
    from workshop_render.geometry import urdf
    from workshop_render.geometry.glb import binary
    from workshop_render.geometry.proxy import count

    # KUKA is an existing publicly licensed fixture. Native links/FK stay exact.
    native = mode.startswith("mixed-")
    distinct = mode.endswith("distinct")
    facts = {}
    files, nodes, rigs = {}, [], []
    native_count, native_faces = 0, 0
    if native:
        raw = (Path(__file__).parent / "fixtures" / "kuka.zip").read_bytes()
        rig, _, controls = urdf.articulate(raw)
        native_faces = count(rig)
        native_count = 2
        assert controls, "Native articulated fixture must have real joints"
        ctl = controls[0]
        del rig
        files["rig"] = raw
        rigs.append("rig")
        facts["native_fixture"] = {
            "name": "kuka.zip",
            "sha256": sha(raw),
            "triangles_per_instance": native_faces,
        }
        for index in range(native_count):
            item = node(index, n, "rig")
            if index:
                # Use a legal pose distinct from the default (not a fake animation).
                key = ctl["name"]
                default = ctl["default"]
                bound = max((ctl["lower"], ctl["upper"]), key=lambda v: abs(v - default))
                value = (bound + default) / 2
                assert value != default
                item["joints"] = {key: value}
                facts["native_fixture"]["tested_joint"] = {"name": key, "value": value}
            nodes.append(item)
    static_count = n - native_count
    remaining = target - native_count * native_faces
    if remaining < 2 * static_count:
        raise ValueError("Fixture target cannot contain protected URDF instances.")
    grid = max(1, math.isqrt(remaining // (2 * static_count)))
    template = surface(grid)
    for index in range(native_count, n):
        name = f"g{index}" if distinct else "g"
        if name not in files:
            mesh_scene = template.copy()
            if distinct:
                # Small geometry change, not merely a different file label.
                mesh = next(iter(mesh_scene.geometry.values()))
                vertices = mesh.vertices.copy()
                vertices[:, 2] *= 1 + index * 0.001
                mesh.vertices = vertices
            files[name] = binary(mesh_scene)
        nodes.append(node(index, n, name))
    assert len({sha(raw) for raw in files.values()}) == len(files)
    facts["original_faces"] = native_faces * native_count + 2 * grid * grid * static_count
    return nodes, files, rigs, facts


def options(nodes, rigs, *, selected="0"):
    return {
        "nodes": nodes,
        "rigs": rigs,
        "view": "iso",
        "selected": selected,
        "viewport": list(VIEWPORT),
        "interactionProxy": True,
        "cacheScope": SCOPE,
    }


def check_png(data, *, selected):
    from PIL import Image

    result = {}
    for key in ("image", "background", "layer") if selected else ("image",):
        raw = base64.b64decode(data[key], validate=True)
        with Image.open(io.BytesIO(raw)) as im:
            assert im.format == "PNG" and im.size == VIEWPORT
            im.verify()
        with Image.open(io.BytesIO(raw)) as im:
            im.load()
            if key == "image":
                assert im.convert("RGBA").getchannel("A").getbbox(), "Empty scene PNG"
        result[key] = len(raw)
    return result


def backend():
    import vtk

    from workshop_render import renderer

    info = renderer.current_window().ReportCapabilities().splitlines()
    driver = next(
        (line.partition(":")[2].strip() for line in info if "OpenGL renderer string:" in line),
        "unknown",
    )
    assert "llvmpipe" in driver.casefold(), f"Expected CPU renderer; got {driver}"
    return {
        "driver": driver,
        "window": renderer.current_window().GetClassName(),
        "vtk": vtk.vtkVersion.GetVTKVersion(),
        "cpu_affinity": sorted(os.sched_getaffinity(0)),
    }


def warm_window():
    from workshop_render import renderer
    from workshop_render.geometry.glb import read
    from workshop_render.samples import fixture

    renderer.render(read(fixture("block")), {"view": "iso", "viewport": list(VIEWPORT)})
    return backend()


def stats(samples):
    warm = sorted(s["wall_ms"] for s in samples[1:])
    return {
        "cold_ms": samples[0]["wall_ms"],
        "warm_p50_ms": statistics.median(warm),
        "warm_p95_ms": warm[math.ceil(0.95 * len(warm)) - 1],
        "warm_cpu_core_s_median": statistics.median(s["cpu_s"] for s in samples[1:]),
    }


def native_frames(nodes, files, rigs, warm_samples, *, selected="0"):
    from workshop_render import renderer
    from workshop_render.geometry import scene_budget

    scene_budget.clear_cache()
    opts = options(nodes, rigs, selected=selected)
    samples = []
    for _ in range(warm_samples + 1):
        wall, cpu = time.perf_counter(), time.process_time()
        _, scene, report = scene_budget.display_scene(nodes, files, set(rigs), opts)
        split = time.perf_counter()
        result = renderer.render(scene, opts)
        end = time.perf_counter()
        cpu_s = time.process_time() - cpu
        assert 0 < report["renderedTriangles"] <= scene_budget.DISPLAY_FACE_LIMIT
        images = check_png(result, selected=selected)
        samples.append(
            {
                "wall_ms": round((end - wall) * 1000, 2),
                "preflight_assembly_ms": round((split - wall) * 1000, 2),
                "draw_encode_ms": round((end - split) * 1000, 2),
                "cpu_s": round(cpu_s, 4),
                "png_bytes": images,
                "full_png_sha256": sha(base64.b64decode(result["image"])),
                "camera": {"center_mm": result["center"], "span_mm": result["span"]},
                "report": report,
                "proxy_cache_bytes": scene_budget._proxy_bytes,
                "stats_cache_entries": len(scene_budget._stats_cache),
            }
        )
        del result, scene
    return {"samples": samples, "summary": stats(samples)}


def normal_case(spec):
    from workshop_render import renderer
    from workshop_render.geometry import scene_budget

    info = warm_window()
    try:
        nodes, files, rigs, facts = data_fixture(spec["nodes"], spec["faces"], spec["mode"])
        output = native_frames(nodes, files, rigs, spec["warm_samples"])
        for sample in output["samples"]:
            assert sample["report"]["originalTriangles"] == facts["original_faces"]
        return {
            "backend": info,
            "facts": facts,
            "unique_sources": len(files),
            "source_bytes": sum(map(len, files.values())),
            "render": output,
            "display_budget": scene_budget.DISPLAY_FACE_LIMIT,
            "rss_hwm_mib": rss_peak(),
        }
    finally:
        renderer.close_window()


def density_case(spec):
    """Compare actual dynamic path to offline derivative load, not a new API."""
    from benchmarks.bench_high_density import surface
    from workshop_render import renderer
    from workshop_render.geometry import scene_budget
    from workshop_render.geometry.glb import binary
    from workshop_render.geometry.proxy import count

    n = spec["nodes"]
    info = warm_window()
    try:
        raw = binary(surface(500))
        raw_digest = sha(raw)
        nodes = [node(index, n, "g") for index in range(n)]
        current = {}
        if 500_000 * n > scene_budget.ORIGINAL_VISIBLE_LIMIT:
            started = time.perf_counter()
            try:
                native_frames(nodes, {"g": raw}, [], spec["warm_samples"], selected="")
            except ValueError as exc:
                assert "Original scene exceeds display capacity" in str(exc), str(exc)
                current = {
                    "status": "expected_capacity_rejection",
                    "message": str(exc),
                    "wall_ms": round((time.perf_counter() - started) * 1000, 2),
                }
            else:
                raise AssertionError("Expected current original-scene guard")
        else:
            current = native_frames(nodes, {"g": raw}, [], spec["warm_samples"], selected="")
        if 500_000 * n <= scene_budget.DISPLAY_FACE_LIMIT:
            return {
                "backend": info,
                "original_visible_faces": 500_000 * n,
                "original_source_bytes": len(raw),
                "original_sha256": raw_digest,
                "current_path": current,
                "proxy_prep": "unnecessary",
                "rss_hwm_mib": rss_peak(),
            }
        scene_budget.clear_cache()
        start, cpu = time.perf_counter(), time.process_time()
        cap = min(500_000, scene_budget.DISPLAY_FACE_LIMIT // n)
        key = scene_budget.source_key(raw)
        measured = scene_budget.static_stats(raw, key, SCOPE)
        proxy = scene_budget.proxy_model(raw, key, measured, cap, SCOPE)
        proxy_faces = count(proxy)
        derivative = binary(proxy)
        del proxy
        prep_ms = round((time.perf_counter() - start) * 1000, 2)
        prep_cpu = round(time.process_time() - cpu, 4)
        assert sha(raw) == raw_digest
        rendered = native_frames(
            nodes, {"g": derivative}, [], spec["warm_samples"], selected=""
        )
        # This is a low-poly-input experiment: its render report counts proxy
        # geometry, NOT authoritative original geometry or precise pick/export.
        assert max(s["report"]["renderedTriangles"] for s in rendered["samples"]) <= (
            scene_budget.DISPLAY_FACE_LIMIT
        )
        compare = None
        if current.get("samples"):
            before, after = current["samples"][0], rendered["samples"][0]
            compare = {
                "same_full_png": before["full_png_sha256"] == after["full_png_sha256"],
                "same_camera": before["camera"] == after["camera"],
                "same_bounds_mm": before["report"]["dimensionsMm"]
                == after["report"]["dimensionsMm"],
            }
        return {
            "backend": info,
            "original_visible_faces": 500_000 * n,
            "original_source_bytes": len(raw),
            "original_sha256": raw_digest,
            "current_path": current,
            "proxy_prep_ms": prep_ms,
            "proxy_prep_cpu_s": prep_cpu,
            "proxy_source_faces": proxy_faces,
            "proxy_source_bytes": len(derivative),
            "precomputed_input_diagnostic": rendered,
            "compare_current_and_proxy": compare,
            "rss_hwm_mib": rss_peak(),
        }
    finally:
        renderer.close_window()


async def contract_case(spec):
    """Exercise actual current/private ASGI route with bounded concurrent requests."""
    import httpx
    import trimesh

    from workshop_render import main, renderer
    from workshop_render.geometry.glb import binary

    worker = main._test_worker
    info = await worker.run_lifecycle(warm_window)
    main.app.state.backend = "llvmpipe"  # Only after native driver was verified.
    raw = binary(trimesh.creation.box())
    results = []
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=main.app),
            base_url="http://isolated-render",
            headers={"X-API-Key": main.API_KEY},
        ) as client:

            def workload(n, mode="mixed-distinct"):
                nodes, blobs, rigs, _ = data_fixture(n, spec.get("faces", 300_000), mode)
                return nodes, blobs, rigs

            mixed8 = workload(8)
            mixed_cap = workload(spec["expected_cap"])

            async def request(n, label, *, bad_digest=False, bad_model=False, mixed=None):
                if mixed:
                    nodes, blobs, rigs = mixed
                    selected = "0"
                else:
                    nodes = [node(i, n, "g") for i in range(n)]
                    blobs = {"g": b"invalid-glb" if bad_model else raw}
                    rigs, selected = [], ""
                files = []
                for name, model in blobs.items():
                    suffix, kind = (
                        ("zip", "application/zip")
                        if name in rigs
                        else ("glb", "model/gltf-binary")
                    )
                    files.append(
                        (
                            name,
                            (
                                f"{name}.{suffix}",
                                model,
                                kind,
                                {
                                    "X-Render-Asset-Bytes": str(len(model)),
                                    "X-Render-Asset-SHA256": "0" * 64
                                    if bad_digest
                                    else sha(model),
                                },
                            ),
                        )
                    )
                opts = options(nodes, rigs, selected=selected)
                req = client.build_request(
                    "POST",
                    "/api/render/v1/frame",
                    data={"options": json.dumps(opts)},
                    files=files,
                )
                start = time.perf_counter()
                response = await client.send(req)
                elapsed = round((time.perf_counter() - start) * 1000, 2)
                envelope = response.json()
                row = {
                    "case": label,
                    "instances": n,
                    "http": response.status_code,
                    "code": envelope["code"],
                    "wire_bytes": int(req.headers["content-length"]),
                    "response_bytes": len(response.content),
                    "wall_ms": elapsed,
                    "retry_after": response.headers.get("Retry-After"),
                }
                if row["http"] == 200 and row["code"] == 0:
                    row["png_bytes"] = check_png(envelope["data"], selected=selected)
                else:
                    row["message"] = envelope["message"]
                return row

            def ok(row):
                return row["http"] == 200 and row["code"] == 0 and bool(row.get("png_bytes"))

            cap = spec["expected_cap"]
            for n in sorted(set(NODES) | {cap, cap + 1}):
                row = await request(n, "instance_contract")
                if n <= cap:
                    assert ok(row), row
                else:
                    assert row["code"] == 422, row
                results.append(row)
            distinct = await request(cap, "accepted_distinct_boundary",
                                     mixed=workload(cap, "distinct"))
            assert ok(distinct), distinct
            results.append(distinct)
            mixed = await request(cap, "accepted_mixed_boundary", mixed=mixed_cap)
            assert ok(mixed), mixed
            results.append(mixed)
            bad = await request(8, "invalid_geometry", bad_model=True)
            assert bad["code"] == 422, bad
            results.append(bad)
            recovered = await request(8, "after_invalid_geometry")
            assert ok(recovered), recovered
            results.append(recovered)
            bad = await request(8, "invalid_integrity", bad_digest=True)
            assert bad["http"] == 503, bad
            results.append(bad)
            recovered = await request(8, "after_invalid_integrity")
            assert ok(recovered), recovered
            results.append(recovered)
            burst = await asyncio.gather(
                *(request(8, "overload_burst", mixed=mixed8) for _ in range(6))
            )
            assert any(ok(row) for row in burst)
            assert any(row["http"] == 503 and row["retry_after"] == "1" for row in burst), burst
            assert all(ok(row) or row["http"] == 503 for row in burst), burst
            results.extend(burst)
            recovered = await request(8, "after_overload", mixed=mixed8)
            assert ok(recovered), recovered
            results.append(recovered)
            health = {
                path: (await client.get(path)).status_code
                for path in ("/health/live", "/health/ready")
            }
            assert set(health.values()) == {200}, health
        return {
            "backend": info,
            "samples": results,
            "health": health,
            "rss_hwm_mib": rss_peak(),
            "expected_instance_cap": cap,
        }
    finally:
        worker.close(renderer.close_window)


def child(spec):
    # The hidden worker entry has the same fixture bounds as its watchdog launcher.
    kind = spec["kind"]
    if kind == "instances":
        if (
            spec["nodes"] not in NODES
            or spec["mode"] not in MODES
            or not 100_000 <= spec["faces"] <= 3_000_000
            or not 1 <= spec["warm_samples"] <= 20
        ):
            raise ValueError("Invalid instance workload.")
    elif kind == "density":
        if spec["nodes"] not in (2, 6, 20) or not 1 <= spec["warm_samples"] <= 20:
            raise ValueError("Invalid density workload.")
    elif kind != "contract" or spec["expected_cap"] not in (24, 48):
        raise ValueError("Invalid contract workload.")
    isolate()
    if spec["kind"] == "instances":
        answer = normal_case(spec)
    elif spec["kind"] == "density":
        answer = density_case(spec)
    else:
        answer = asyncio.run(contract_case(spec))
    print(json.dumps(answer), flush=True)


def run_isolated(spec, timeout_s, max_rss_mib):
    # Only this newly created child is ever terminated by the watchdog.
    command = [
        sys.executable,
        "-B",
        "-m",
        "benchmarks.fab_capacity_probe",
        "--worker",
        json.dumps(spec),
    ]
    start, peak, killed = time.monotonic(), 0, None
    with subprocess.Popen(
        command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True
    ) as proc:
        while True:
            peak = max(peak, process_rss(proc.pid))
            if peak > max_rss_mib:
                killed = "rss_watchdog"
                proc.kill()
            elif time.monotonic() - start >= timeout_s:
                killed = "wall_watchdog"
                proc.kill()
            try:
                out, err = proc.communicate(timeout=0.2 if not killed else 5)
                break
            except subprocess.TimeoutExpired:
                continue
    result = {
        "spec": spec,
        "watchdog_peak_rss_mib": round(peak, 2),
        "elapsed_s": round(time.monotonic() - start, 3),
    }
    if killed or proc.returncode:
        return {
            **result,
            "status": killed or "failed",
            "returncode": proc.returncode,
            "stderr_tail": err[-3000:],
            "stdout_tail": out[-1000:],
        }
    try:
        return {**result, "status": "ok", "data": json.loads(out.strip().splitlines()[-1])}
    except (ValueError, IndexError):
        return {**result, "status": "invalid_child_report", "stderr_tail": err[-3000:]}


def positive_int(value):
    parsed = int(value)
    if parsed < 1:
        raise argparse.ArgumentTypeError("Expected positive integer")
    return parsed


def main():
    if not __debug__:
        raise SystemExit("Assertions are essential for evidence; do not run optimized Python.")
    if sys.platform != "linux":
        raise SystemExit("Run in an isolated Linux Render development environment.")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", nargs="?", type=Path)
    parser.add_argument("--nodes", nargs="+", type=int, choices=NODES, default=list(NODES))
    parser.add_argument("--modes", nargs="+", choices=MODES, default=list(MODES))
    parser.add_argument("--faces", type=positive_int, default=300_000)
    parser.add_argument("--warm-samples", type=positive_int, default=3)
    parser.add_argument("--density", action="store_true", help="1M/3M/10M logical repeats")
    parser.add_argument("--no-contract", action="store_true")
    parser.add_argument("--contract-only", action="store_true")
    parser.add_argument("--expected-cap", choices=(24, 48), type=int, default=24)
    parser.add_argument("--case-timeout", type=positive_int, default=120)
    parser.add_argument("--max-rss-mib", type=positive_int, default=1536)
    parser.add_argument("--worker", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.worker:
        child(json.loads(args.worker))
        return
    if args.contract_only and args.no_contract:
        parser.error("--contract-only and --no-contract are mutually exclusive.")
    if args.output is None or args.output.exists():
        parser.error("Provide a new output JSON path (never overwrite evidence).")
    if not 100_000 <= args.faces <= 3_000_000 or args.warm_samples > 20:
        parser.error("Test face workload 100k–3M, warm samples 1–20; 10M only in --density.")
    if args.max_rss_mib > 2048 or args.case_timeout > 300:
        parser.error("Diagnostic watchdog may not exceed 2GiB RSS or 300s per child.")
    specs = []
    if not args.contract_only:
        specs.extend(
            {
                "kind": "instances",
                "mode": mode,
                "nodes": n,
                "faces": args.faces,
                "warm_samples": args.warm_samples,
            }
            for mode in args.modes
            for n in args.nodes
        )
        if args.density:
            specs.extend(
                {"kind": "density", "nodes": n, "warm_samples": args.warm_samples}
                for n in (2, 6, 20)
            )
    if not args.no_contract:
        specs.append({"kind": "contract", "expected_cap": args.expected_cap,
                      "faces": args.faces})
    rows = []
    report = {
        "scope": "Linux single-core diagnostic; synthetic GLB, public KUKA; not production SLA",
        "commit": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
        "git_tree": subprocess.check_output(
            ["git", "rev-parse", "HEAD^{tree}"], text=True
        ).strip(),
        "benchmark_script_sha256": sha(Path(__file__).read_bytes()),
        "viewport": list(VIEWPORT),
        "native_path_is_not_HTTP_acceptance": True,
        "shared_remote_cache_disabled": True,
        "watchdog_rss_mib": args.max_rss_mib,
        "cgroup_cpu_max_if_visible": read_text("/sys/fs/cgroup/cpu.max"),
        "cgroup_memory_max_if_visible": read_text("/sys/fs/cgroup/memory.max"),
        "cases": rows,
    }
    # Each new isolated process measures its own cold source and memory HWM.
    for spec in specs:
        row = run_isolated(spec, args.case_timeout, args.max_rss_mib)
        rows.append(row)
        print(
            json.dumps({"spec": spec, "status": row["status"], "elapsed_s": row["elapsed_s"]}),
            flush=True,
        )
    with args.output.open("x") as f:
        json.dump(report, f, indent=2)
        f.write("\n")
    if not rows or any(row["status"] != "ok" for row in rows):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
