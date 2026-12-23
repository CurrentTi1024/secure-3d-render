"""Bounded local anonymous pipe/direct copy controls; no TCP, no model."""

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

from benchmarks.transport_echo_probe import EXPECTED, SIZE, Compare

CHUNK = 64 * 1024


def checked(data):
    compare = Compare()
    # Distinct byte-wise and three algorithm checks in controlled chunks.
    view = memoryview(data)
    for i in range(0, len(view), CHUNK):
        compare.feed(view[i : i + CHUNK])
    return compare.result()


def child(rounds):
    for i in range(rounds):
        compare = Compare()
        while compare.count < SIZE:
            data = os.read(0, min(CHUNK, SIZE - compare.count))
            if not data:
                return 0 if compare.count == 0 else 1
            compare.feed(data)
        result = compare.result()
        print(json.dumps({"round": i, "child": result}), flush=True)
        if not result["match"]:
            return 1
    return 0


def parent(args):
    rows = []
    phases = {}

    def save():
        result = {
            "body_bytes": SIZE,
            "rounds_per_phase": args.rounds,
            "rps_cap": args.rps,
            "phases": phases,
            "rows": rows,
        }
        args.output.write_text(json.dumps(result, indent=2))

    def record(row):
        rows.append(row)
        save()
        if len(rows) % 10 == 0 or not row["ok"]:
            print(
                json.dumps({"phase": row["phase"], "completed": len(rows), "ok": row["ok"]}),
                flush=True,
            )
        return row["ok"]

    start = time.monotonic()
    phases["copy"] = "started"
    for i in range(args.rounds):
        before = checked(EXPECTED)
        copied = bytes(bytearray(memoryview(EXPECTED)))
        assert copied is not EXPECTED
        result = checked(copied)
        after = checked(EXPECTED)
        row = {
            "phase": "copy",
            "round": i,
            "source_before": before,
            "copy": result,
            "source_after": after,
            "ok": before["match"] and result["match"] and after["match"],
        }
        if not record(row):
            phases["copy"] = "mismatch"
            save()
            return 1
        delay = start + (i + 1) / args.rps - time.monotonic()
        if delay > 0:
            time.sleep(delay)
    phases["copy"] = "pass"
    save()

    start = time.monotonic()
    phases["pipe"] = "started"
    # Actual independent interpreter/process and an anonymous OS pipe, no sockets.
    proc = subprocess.Popen(
        [
            sys.executable,
            "-u",
            "-m",
            "benchmarks.transport_nonnetwork_probe",
            "child",
            "--rounds",
            str(args.rounds),
        ],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        close_fds=True,
    )
    assert proc.stdin is not None and proc.stdout is not None
    result_code = 0
    try:
        for i in range(args.rounds):
            before = checked(EXPECTED)
            view = memoryview(EXPECTED)
            sent = 0
            while sent < SIZE:
                n = os.write(proc.stdin.fileno(), view[sent : sent + CHUNK])
                if n <= 0:
                    raise RuntimeError("pipe write failed")
                sent += n
            after = checked(EXPECTED)
            raw = proc.stdout.readline(2048)
            result = json.loads(raw)
            assert result["round"] == i
            child_result = result["child"]
            row = {
                "phase": "pipe",
                "round": i,
                "source_before": before,
                "sent_bytes": sent,
                "child": child_result,
                "source_after": after,
                "ok": before["match"]
                and sent == SIZE
                and child_result["match"]
                and after["match"],
            }
            if not record(row):
                phases["pipe"] = "mismatch"
                result_code = 1
                break
            delay = start + (i + 1) / args.rps - time.monotonic()
            if delay > 0:
                time.sleep(delay)
        else:
            phases["pipe"] = "pass"
    except Exception as exc:
        rows.append({"phase": "pipe", "error": type(exc).__name__, "ok": False})
        phases["pipe"] = "infrastructure_error"
        result_code = 1
    finally:
        proc.stdin.close()
        try:
            child_exit = proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
            child_exit = proc.wait()
        proc.stdout.close()
        if child_exit != 0:
            result_code = 1
        phases["child_exit"] = child_exit
        save()
    summary = {"phases": phases, "observed": len(rows), "pass": sum(r["ok"] for r in rows)}
    print(json.dumps(summary), flush=True)
    return result_code


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("parent", "child"))
    parser.add_argument("--rounds", type=int, default=100)
    parser.add_argument("--rps", type=float, default=2.0, choices=(1.0, 2.0))
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if not 1 <= args.rounds <= 300:
        raise ValueError("bounded rounds")
    if args.mode == "child":
        return child(args.rounds)
    if args.output is None:
        raise ValueError("output required")
    return parent(args)


if __name__ == "__main__":
    raise SystemExit(main())
