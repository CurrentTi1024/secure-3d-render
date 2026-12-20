"""Measure local four-process CPU VTK, not HTTP, cloud, or Kubernetes capacity."""
import argparse
import ctypes
import json
import math
import multiprocessing as mp
import os
import queue
import tempfile
import threading
import time
from pathlib import Path

MIB = 2**20
INTERVAL = 0.1
CPU_WINDOW = 0.5


def process_usage(pid):
    """Read total CPU seconds and current/OS-lifetime peak resident bytes."""
    if os.name != "nt":
        raw = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
        fields = dict(
            row.split(":", 1)
            for row in Path(f"/proc/{pid}/status").read_text().splitlines()
            if ":" in row
        )
        return (
            (int(raw[11]) + int(raw[12])) / os.sysconf("SC_CLK_TCK"),
            int(fields["VmRSS"].split()[0]) * 1024,
            int(fields["VmHWM"].split()[0]) * 1024,
        )

    class Counters(ctypes.Structure):
        _fields_ = [(k, ctypes.c_ulong) for k in ("cb", "faults")] + [
            (k, ctypes.c_size_t)
            for k in ("peak", "rss", "p", "p1", "n", "n1", "page", "page1")
        ]

    lib = ctypes.windll.kernel32
    lib.OpenProcess.restype = ctypes.c_void_p
    proc = lib.OpenProcess(0x410, 0, pid)
    if not proc:
        raise ctypes.WinError()
    try:
        h = ctypes.c_void_p(proc)
        info = Counters()
        info.cb = ctypes.sizeof(info)
        created, exited, kernel, user = [ctypes.c_uint64() for _ in range(4)]
        if not lib.GetProcessTimes(h, *map(ctypes.byref, (created, exited, kernel, user))):
            raise ctypes.WinError()
        if not ctypes.windll.psapi.GetProcessMemoryInfo(h, ctypes.byref(info), info.cb):
            raise ctypes.WinError()
        return (kernel.value + user.value) / 10_000_000, info.rss, info.peak
    finally:
        lib.CloseHandle(ctypes.c_void_p(proc))


def worker(cpu, paths, input_queue, output_queue):
    from benchmarks.bench_capacity import pin

    pin(cpu)
    from workshop_render import renderer
    from workshop_render.runtime import configure_device, warm_worker
    from workshop_render.scene import compute

    backend = warm_worker(configure_device())
    caps = renderer.current_window().ReportCapabilities()
    driver = next(line.split(":", 1)[1].strip() for line in caps.splitlines()
                  if "OpenGL renderer string" in line)
    payloads = {key: Path(file).read_bytes() for key, file in paths.items()}
    output_queue.put({"ready": True, "cpu": cpu, "pid": os.getpid(), "driver": driver})
    try:
        while (job := input_queue.get()) is not None:
            seq, name, assets, submitted = job
            selected = {key: payloads[key] for key in set(assets)}
            nodes = [
                dict(id=str(i), asset=asset, position=[i * 1750, 0, 0],
                     rotation=[0, (seq * 19 + i * 17) % 360, 0])
                for i, asset in enumerate(assets)
            ]
            opts = dict(nodes=nodes, rigs=[x for x in selected if x in {"b1", "kr810"}],
                        view="orbit", azimuth=35, elevation=22)
            started, cpu_start = time.perf_counter(), time.process_time()
            try:
                frame = compute("frame", opts, selected)
                if not frame["image"]:
                    raise RuntimeError("Missing worker PNG")
                state, detail = "ok", ""
            except Exception as exc:
                detail = str(exc)
                state = "budget_rejected" if "triangle budget" in detail.lower() else "error"
            finished, cpu_done = time.perf_counter(), time.process_time()
            output_queue.put(dict(
                seq=seq, case=name, state=state, detail=detail, pid=os.getpid(), cpu=cpu,
                backend=backend, submitted=submitted, started=started, finished=finished,
                cpu_ms=1000*(cpu_done-cpu_start), service_ms=1000*(finished-started),
                elapsed_ms=1000*(finished-submitted), queue_ms=1000*(started-submitted),
            ))
    finally:
        renderer.close_window()


def percentile(values, fraction):
    values = sorted(values)
    return round(values[math.ceil(fraction * len(values)) - 1], 2) if values else None


def stage_summary(rows, history):
    by_pid = {}
    for pid in history[0][1]:
        series = [(t, sample[pid]) for t, sample in history]
        core_peaks = cpu_rates(series)
        by_pid[pid] = dict(
            sample_peak_rss_mib=round(max(s[1] for _, s in series)/MIB, 2),
            lifetime_peak_rss_mib_end=round(series[-1][1][2]/MIB, 2),
            peak_cpu_percent_of_one_logical_cpu=round(max(core_peaks, default=0)*100, 2),
        )
    aggregate_series = [
        (t, tuple(sum(s[key] for s in readings.values()) for key in range(3)))
        for t, readings in history
    ]
    peak_cores = max(cpu_rates(aggregate_series), default=0)
    active = max(row["finished"] for row in rows) - min(row["submitted"] for row in rows)
    return dict(
        count=len(rows),
        results={key: sum(r["state"] == key for r in rows) for key in sorted({r["state"] for r in rows})},
        actual_offered_rps=round((len(rows)-1) / (max(r["submitted"] for r in rows)-min(r["submitted"] for r in rows)), 3),
        completed_rps_over_stage=round(len(rows)/active, 3),
        metrics={
            metric: dict(p50=percentile([r[metric] for r in rows], .5),
                         p95=percentile([r[metric] for r in rows], .95),
                         max=round(max(r[metric] for r in rows), 2))
            for metric in ("elapsed_ms", "queue_ms", "service_ms", "cpu_ms")
        },
        aggregate_sample_peak_rss_mib=round(max(s[1] for _, s in aggregate_series)/MIB, 2),
        aggregate_peak_cpu_percent_of_four_pinned_cpus=round(peak_cores * 25, 2),
        aggregate_peak_cpu_logical_cores=round(peak_cores, 3),
        workers=by_pid,
        sampler_samples=len(history),
    )


def cpu_rates(series):
    for idx, (stop, current) in enumerate(series):
        for begin, older in reversed(series[:idx]):
            if stop - begin >= CPU_WINDOW:
                yield (current[0] - older[0]) / (stop - begin)
                break


def run_stage(pids, input_queues, output, name, schedule, rate):
    history = []

    def sample():
        t = time.perf_counter()
        readings = {pid: process_usage(pid) for pid in pids}
        history.append((t, readings))

    def monitor():
        while not done.wait(INTERVAL):
            try:
                sample()
            except OSError as exc:
                failure.append(str(exc))
                break

    done, failure = threading.Event(), []
    sample()
    thread = threading.Thread(target=monitor, daemon=True)
    thread.start()
    deadline = time.perf_counter()
    try:
        for i, assets in enumerate(schedule):
            start_by = deadline + i / rate
            time.sleep(max(0, start_by - time.perf_counter()))
            input_queues[i % 4].put((i, name, assets, time.perf_counter()))
        rows = [output.get(timeout=120) for _ in schedule]
        rows.sort(key=lambda r: r["seq"])
    finally:
        done.set()
        thread.join()
    sample()
    if failure:
        raise RuntimeError("; ".join(failure))
    if any(r["case"] != name for r in rows):
        raise RuntimeError("Mismatched benchmark result")
    return dict(target_rps=rate, workloads=schedule, samples=rows,
                **stage_summary(rows, history))


def face_count(key, payload):
    from workshop_render.geometry.glb import read
    from workshop_render.geometry.urdf import articulate

    model = articulate(payload)[0] if key in {"b1", "kr810"} else read(payload)
    return sum(len(model.geometry[model.graph[g][1]].faces) for g in model.graph.nodes_geometry)


def main(args):
    from benchmarks.bench_high_density import surface
    from workshop_render.geometry.glb import binary

    os.environ.update(RENDER_DEVICE="cpu", LP_NUM_THREADS="1", VTK_SMP_MAX_THREADS="1",
                      OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1", MKL_NUM_THREADS="1")
    if args.mesa:
        os.environ["PATH"] = str(args.mesa.resolve()) + os.pathsep + os.environ["PATH"]
    meta = dict(
        resources="4 resident processes; one pinned logical CPU per process; no cgroup RAM limit",
        scope="Persistent worker compute() path only; no network/API/PG/MinIO; not a Pod SLA",
        cache="Warm drivers, payload bytes resident per process; worker reparses/reassembles per job",
        sample_interval_s=INTERVAL, cpu_utilization_minimum_window_s=CPU_WINDOW,
        cpu_note="Rolling per-OS-process CPU delta / wall time, ~0.5 s window; host total not sampled",
        memory_note="Synchronized sampled sum is process RSS, counts shared pages; no summed individual peak claim",
        sources={"b1": args.b1.name, "kr810": args.kr810.name,
                 "dense": "synthetic deterministic smooth single-material grid GLB, not generated CAD",
                 "dense2": "separate synthetic GLB: same grid resolution, rotated geometry"},
        stages={},
    )
    ctx = mp.get_context("spawn")
    with tempfile.TemporaryDirectory(prefix="scene-bench-") as tmp:
        grid = surface(707)
        dense1, dense2 = (Path(tmp) / name for name in ("a.glb", "b.glb"))
        dense1.write_bytes(binary(grid))
        import numpy as np
        grid.apply_transform(np.diag([-1, -1, 1, 1]))
        dense2.write_bytes(binary(grid))
        paths = dict(b1=args.b1.resolve(), kr810=args.kr810.resolve(), dense=dense1, dense2=dense2)
        meta["counts"] = {key: face_count(key, path.read_bytes()) for key, path in paths.items()}
        safe = [("kr810",), ("b1",), ("dense",), ("b1", "kr810"), ("dense", "kr810")]
        unsafe = ("dense", "dense2")
        meta["workload_triangles"] = {"+".join(c): sum(meta["counts"][k] for k in c)
                                     for c in [*safe, unsafe]}
        if any(meta["workload_triangles"]["+".join(c)] > 1_500_000 for c in safe):
            raise ValueError("Coexistence case exceeds configured budget")
        controls = [ctx.Queue(8) for _ in args.cpus]
        results = ctx.Queue()
        processes = [ctx.Process(target=worker, args=(cpu, paths, q, results))
                     for cpu, q in zip(args.cpus, controls)]
        for p in processes:
            p.start()
        try:
            ready = sorted((results.get(timeout=80) for _ in processes), key=lambda x: x["cpu"])
            meta["workers"] = ready
            pids = [p.pid for p in processes]
            stage_plan = [
                ("low", safe * args.cycles, 1),
                ("mixed", safe * args.cycles, 2),
                ("budget_and_recovery", [unsafe, unsafe, unsafe, unsafe, ("kr810",)], 1),
            ]
            for name, cases, rate in stage_plan:
                stage = run_stage(pids, controls, results, name, cases, rate)
                meta["stages"][name] = stage
                args.output.write_text(json.dumps(meta, indent=2)+"\n", encoding="utf-8")
                print(name, stage["results"], stage["metrics"],
                      stage["aggregate_sample_peak_rss_mib"], flush=True)
                for row, case in zip(stage["samples"], cases):
                    expect = "budget_rejected" if case == unsafe else "ok"
                    if row["state"] != expect:
                        raise RuntimeError(f"{case}: {row['state']}: {row['detail']}")
        finally:
            for control, p in zip(controls, processes):
                if p.is_alive():
                    try:
                        control.put(None, timeout=1)
                    except queue.Full:
                        pass
            for p in processes:
                p.join(timeout=5)
                if p.is_alive():
                    p.terminate()
                    p.join(timeout=5)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--b1", required=True, type=Path)
    parser.add_argument("--kr810", required=True, type=Path)
    parser.add_argument("--mesa", type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--cpus", type=int, nargs=4, default=[0, 2, 4, 6])
    parser.add_argument("--cycles", type=int, default=2, choices=range(1, 5))
    opts = parser.parse_args()
    if len(set(opts.cpus)) != 4 or min(opts.cpus) < 0:
        parser.error("expected four distinct, nonnegative CPU indices")
    main(opts)
