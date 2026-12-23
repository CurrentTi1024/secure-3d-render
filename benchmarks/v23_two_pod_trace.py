"""Bounded two-worker shared-cache replay of the exact recorded synthetic incident.

Requires the separately maintained long-soak harness checkout, which owns
TLS/STS MinIO provisioning and exact labelled cleanup. No production
configuration or service is accessed. Run only in an approved load slot.
"""

import argparse
import collections
import json
import signal
import subprocess
import sys
import time
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--runner",
        type=Path,
        required=True,
        help="Long-soak worktree with strict partial audit diagnostics",
    )
    parser.add_argument("--fixtures", type=Path, required=True)
    parser.add_argument("--original-report", type=Path, required=True)
    parser.add_argument("--original-rows", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--image", default="workshop-render:v23-mixed-opt-local")
    args = parser.parse_args()
    sys.path.insert(0, str(args.runner.resolve() / "benchmarks"))
    from v23_long_soak import CASE_CAPS, CASES, PREFIX, Run, atomic_json, cache_key, docker

    source_report = json.loads(args.original_report.read_bytes())
    original = [json.loads(line) for line in args.original_rows.read_bytes().splitlines()]
    failures = [row for row in original if row.get("code") == 422]
    assert len(failures) == 4, "exact prior incidents required"
    assert {r["source_sha256"] for r in failures} == {
        source_report["samples"]["synthetic_machine_base"]["sha256"]
    }
    assert args.output.resolve() != args.original_report.resolve().parent
    args.mode, args.cache, args.pods, args.active_teams = "warm", True, 2, 4
    args.duration, args.rates, args.sample_interval = 60, [0.5], 15
    args.cohort_seconds, args.seed, args.smoke = 600, 20261223, False

    source_tree = Path(__file__).resolve().parents[1]
    candidate_commit = subprocess.check_output(
        ["git", "-C", str(source_tree), "rev-parse", "HEAD"], text=True
    ).strip()
    runner_commit = subprocess.check_output(
        ["git", "-C", str(args.runner.resolve()), "rev-parse", "HEAD"], text=True
    ).strip()
    if subprocess.check_output(
        ["git", "-C", str(source_tree), "status", "--porcelain", "--", "src", "benchmarks"],
        text=True,
    ).strip():
        raise RuntimeError("candidate source must be committed")

    class Replay(Run):
        def new_container(self, name, role, *params):
            if role == "render":
                trace = str(Path(__file__).with_name("v23_trace_proxy_worker.py").resolve())
                params = (
                    *params[:-1],
                    "-v",
                    trace + ":/diagnostic.py:ro",
                    "-v",
                    str(source_tree / "src") + ":/app/src:ro",
                    params[-1],
                    "python",
                    "/diagnostic.py",
                )
            return super().new_container(name, role, *params)

        def traces(self):
            results = []
            for pod in self.pods:
                logs = docker("logs", pod["id"], timeout=15)
                for line in logs.splitlines():
                    if line.startswith("DIAG "):
                        row = json.loads(line[5:])
                        results.append({"pod": pod["index"], **row})
            return sorted(results, key=lambda row: (row["pod"], row["ordinal"]))

        def inspect_keys(self):
            # Strict expected mapping remains independent from observed caps.
            allowed = {
                cache_key(self.signing, t, digest, CASE_CAPS[c]): (t, c)
                for t, c, digest in self.allowed_keys
            }
            traces = self.traces()
            observed = {}
            for row in traces:
                for e in row["events"]:
                    if e["event"] == "proxy" and e["team"] is not None:
                        key = cache_key(self.signing, e["team"], e["source"], e["cap"])
                        observed[key] = {
                            "team": e["team"],
                            "source_sha256": e["source"],
                            "observed_cap": e["cap"],
                            "source_faces": e["faces"],
                        }
            obj = self.admin.list_objects(self.bucket, prefix=PREFIX, recursive=True)
            classes = collections.Counter()
            extras = []
            for item in obj:
                if item.object_name in allowed:
                    classes["allowed"] += 1
                elif item.object_name in observed:
                    classes["unexpected_observed_cap_or_source"] += 1
                    extras.append(observed[item.object_name])
                else:
                    classes["unknown_key"] += 1
            row = {
                "classes": dict(classes),
                "unexpected_observed": extras,
                "trace_count": len(traces),
            }
            self.report.setdefault("trace_key_classification", []).append(row)
            atomic_json(self.out / "trace.json", traces)
            self.update()
            # The long-run audit still independently verifies STS and HMAC,
            # including any future safe failure details.
            self.audit_cache()
            if extras or classes["unknown_key"]:
                raise RuntimeError("unexpected derivative key classification")

        def run_replay(self):
            for sig in (signal.SIGINT, signal.SIGTERM):
                signal.signal(sig, lambda *_: self.stop.set())
            rows = []
            self.report["replay"] = rows
            self.report["candidate_commit"] = candidate_commit
            self.report["runner_commit"] = runner_commit
            try:
                self.setup()
                if self.report["samples"] != source_report["samples"]:
                    raise RuntimeError("source fixture hash mismatch")
                self.sample("before")
                self.warmup()
                self.inspect_keys()
                # First pass targets the opposite worker for each original
                # failure. Second pass reverses order and worker, exercising
                # cross-Pod reuse and normal 6-entry LRU eviction.
                specs = []
                for round_i in range(2):
                    for i, row in enumerate(failures if round_i == 0 else reversed(failures)):
                        specs.append(
                            {
                                **{
                                    k: row[k]
                                    for k in (
                                        "team",
                                        "case",
                                        "action",
                                        "angle_z_deg",
                                        "hip_rad",
                                    )
                                },
                                "phase": "targeted",
                                "sequence": len(specs),
                                "pod": (i + round_i) % 2 + 1,
                            }
                        )
                for i in range(4):
                    for j, case in enumerate(CASES):
                        specs.append(
                            {
                                "phase": "eviction",
                                "sequence": len(specs),
                                "team": i + 1,
                                "case": case,
                                "pod": (i + j + 1) % 2 + 1,
                                "action": "frame",
                                "angle_z_deg": 12.0,
                                "hip_rad": 0.2,
                            }
                        )
                assert len(specs) == 20
                self.phase = "targeted-replay"
                for spec in specs:
                    if self.stop.is_set():
                        raise RuntimeError("diagnostic stopped")
                    start = time.monotonic()
                    result = self.send(spec, start, start)
                    rows.append(result)
                    self.request_log.write(result)
                    self.update()
                    if (
                        result.get("code") != 0
                        or result.get("error")
                        or result.get("http") != 200
                    ):
                        time.sleep(0.75)
                        self.inspect_keys()
                        raise RuntimeError("replayed request failed")
                time.sleep(0.75)
                self.inspect_keys()
                self.sample("after")
            except BaseException as exc:
                self.report["failure"] = {"phase": self.phase, "error": type(exc).__name__}
                if self.admin is not None and self.pods:
                    try:
                        self.inspect_keys()
                    except Exception:
                        pass
            finally:
                self.finish()
            cleanup = self.report["cleanup"]
            return int(
                bool(
                    self.report["failure"]
                    or self.telemetry_bad
                    or cleanup["errors"]
                    or any((cleanup["remaining"] or {}).values())
                    or not cleanup["private_temp_removed"]
                )
            )

    return Replay(args).run_replay()


if __name__ == "__main__":
    raise SystemExit(main())
