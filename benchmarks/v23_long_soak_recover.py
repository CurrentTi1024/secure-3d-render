"""Recover sanitized aggregates from a v23_long_soak run.

Offline, standard library only. Never reads the crash-recovery manifest,
temporary credentials or model bytes, and never outputs raw Docker IDs, paths,
or unfiltered response messages.
The input logs must be stable snapshots; do not run against active writers.
"""

import argparse
import collections
import hashlib
import json
import math
import re
import statistics
from pathlib import Path

INPUTS = ("report.json", "requests.jsonl", "telemetry.jsonl")
OPTIONAL_CLEANUP = "cleanup.json"
MIB = 2**20


def sha_info(data):
    return {"bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}


def jsonl(data):
    return [json.loads(line) for line in data.decode("utf-8").splitlines() if line.strip()]


def percentiles(values):
    ordered = sorted(values)
    return {
        "n": len(ordered),
        "p50": statistics.median(ordered) if ordered else None,
        **{
            f"p{p}": ordered[math.ceil(p / 100 * len(ordered)) - 1] if ordered else None
            for p in (95, 99)
        },
        "max": ordered[-1] if ordered else None,
    }


def request_metrics(rows):
    good = [
        r for r in rows if r.get("http") == 200 and r.get("code") == 0 and not r.get("error")
    ]
    counts = collections.Counter(
        f"{r['http']}:{r.get('code')}"
        if "http" in r and not r.get("error")
        else r.get("error", "unknown")
        for r in rows
    )
    allowed_errors = {
        "TimeoutError",
        "SocketTimeout",
        "ClientBackpressure",
        "SchedulerMissed",
        "AssetIntegrityMismatch",
        "Unexpected503",
        "InvalidGeometryEvidence",
        "ControlIntegrityError",
        "SenderRenderRequestError",
        "unknown",
    }
    # Unknown exception names may contain sensitive details; aggregate separately.
    counts = {
        k: v
        for k, v in counts.items()
        if k in allowed_errors or (":" in k and all(p.isdigit() for p in k.split(":")))
    }
    other = len(rows) - sum(counts.values())
    if other:
        counts["other_error"] = other
    return {
        "counts": dict(counts),
        "attempted_arrivals": len(rows),
        "actual_http_requests": sum(bool(r.get("http_attempted")) for r in rows),
        "successful": len(good),
        "server_503": sum(r.get("http") == 503 for r in rows),
        "timeouts": sum(r.get("error") in ("TimeoutError", "SocketTimeout") for r in rows),
        "client_drops": sum(
            counts.get(k, 0) for k in ("ClientBackpressure", "SchedulerMissed")
        ),
        "success_http_ms": percentiles([r["wall_ms"] for r in good]),
        "success_end_to_end_ms": percentiles([r["arrival_to_finish_ms"] for r in good]),
        "all_http_ms": percentiles([r["wall_ms"] for r in rows if "http" in r]),
        "teams": sorted({r["team"] for r in rows}),
    }


def observed_pods(telemetry, phase, completed, pod_count):
    before_label = phase + "-before"
    after_label = phase + "-after"
    before = {r["pod"]: r for r in telemetry if r["label"] == before_label}
    if not before:
        return []
    expected = set(range(1, pod_count + 1))
    if set(before) != expected:
        raise ValueError("Incomplete before telemetry")
    if completed:
        after = {r["pod"]: r for r in telemetry if r["label"] == after_label}
        if set(after) != expected:
            raise ValueError("Complete segment missing after telemetry")
    else:
        after = {}
        for r in telemetry:
            pod = r["pod"]
            if r["elapsed_s"] >= before[pod]["elapsed_s"]:
                after[pod] = r
    result = []
    for pod in sorted(before):
        a, b = before[pod], after[pod]
        sa, sb = a["state"], b["state"]
        oom = b["memory_events"].get("oom", 0) - a["memory_events"].get("oom", 0)
        kill = b["memory_events"].get("oom_kill", 0) - a["memory_events"].get("oom_kill", 0)
        result.append(
            {
                "pod": pod,
                "sample_start_elapsed_s": a["elapsed_s"],
                "sample_end_elapsed_s": b["elapsed_s"],
                "cpu_core_s": (b["cpu"]["usage_usec"] - a["cpu"]["usage_usec"]) / 1e6,
                "cpu_throttled_s": (
                    b["cpu"].get("throttled_usec", 0) - a["cpu"].get("throttled_usec", 0)
                )
                / 1e6,
                "cpu_throttled_periods": b["cpu"].get("nr_throttled", 0)
                - a["cpu"].get("nr_throttled", 0),
                "memory_peak_mib_cumulative": b["memory_peak_bytes"] / MIB,
                "memory_current_mib_at_last_sample": b["memory_current_bytes"] / MIB,
                "rss_hwm_mib_cumulative": b["rss_hwm_kib"] / 1024,
                "memory_oom_delta": oom,
                "memory_oom_kill_delta": kill,
                "restart_or_oom": (
                    not sb["Running"]
                    or bool(sb["OOMKilled"])
                    or sa["RestartCount"] != sb["RestartCount"]
                    or sa["StartedAt"] != sb["StartedAt"]
                    or oom > 0
                    or kill > 0
                ),
            }
        )
    return result


def cleanup_summary(data, expected_run_id):
    if data is None:
        return None
    evidence = json.loads(data)
    if evidence["run_id"] != expected_run_id:
        raise ValueError("Cleanup evidence is for a different run")
    counts = collections.Counter(resource["kind"] for resource in evidence["removed"])
    if not set(counts) <= {"container", "network", "volume"}:
        raise ValueError("Unexpected cleanup resource type")
    remaining = {
        resource_type: len(evidence["remaining"][resource_type])
        for resource_type in ("containers", "networks", "volumes")
    }
    states = [
        resource.get("state") or {}
        for resource in evidence["removed"]
        if resource["kind"] == "container"
    ]
    return {
        "recorded_removed_counts": {k: counts[k] for k in ("container", "network", "volume")},
        "remaining_counts": remaining,
        "error_count": len(evidence["errors"]),
        "private_temp_removed": evidence["private_temp_removed"] is True,
        "container_exit_codes": sorted(s["ExitCode"] for s in states if "ExitCode" in s),
        "container_oom_killed_count": sum(s.get("OOMKilled") is True for s in states),
        "container_restart_count_sum": sum(s.get("RestartCount", 0) for s in states),
        "recorded_cleanup_success": (
            len(evidence["errors"]) == 0
            and not any(remaining.values())
            and evidence["private_temp_removed"] is True
        ),
    }


def aggregate(blobs):
    report = json.loads(blobs["report.json"])
    requests = jsonl(blobs["requests.jsonl"])
    telemetry = jsonl(blobs["telemetry.jsonl"])
    plan = report["plan"]
    expected_phases = {f"segment-{s['index']}" for s in plan["segments"]}
    if plan["mode"] == "warm":
        expected_phases.add("warmup")
    if not {r["phase"] for r in requests} <= expected_phases:
        raise ValueError("Unexpected request phase")
    persisted = {s["index"]: s for s in report["segments"]}
    segments = []
    for spec in plan["segments"]:
        index = spec["index"]
        phase = f"segment-{index}"
        rows = [r for r in requests if r["phase"] == phase]
        seq = [r["sequence"] for r in rows]
        if len(set(seq)) != len(seq) or any(
            i < 0 or i >= spec["scheduled_requests"] for i in seq
        ):
            raise ValueError("Duplicated/out-of-range request sequence")
        recovered = request_metrics(rows)
        saved = persisted.get(index)
        completed = bool(
            saved and not saved["stopped"] and len(rows) == spec["scheduled_requests"]
        )
        if saved:
            for key, value in recovered.items():
                if saved[key] != value:
                    raise ValueError(f"{phase} report/log discrepancy: {key}")
        pods = observed_pods(telemetry, phase, bool(saved), plan["pods"])
        if saved:
            for original, rebuilt in zip(saved["per_pod"], pods, strict=True):
                for key in (
                    "pod",
                    "cpu_core_s",
                    "cpu_throttled_s",
                    "memory_peak_mib_cumulative",
                    "rss_hwm_mib_cumulative",
                    "cpu_throttled_periods",
                    "memory_oom_delta",
                    "memory_oom_kill_delta",
                    "restart_or_oom",
                ):
                    if original[key] != rebuilt[key]:
                        raise ValueError(f"{phase} report/telemetry discrepancy: {key}")
        cache = None
        if saved and saved.get("cache"):
            cache = {k: saved["cache"][k] for k in ("objects", "bytes")}
        segments.append(
            {
                "index": index,
                "planned_seconds": spec["seconds"],
                "offered_rps": spec["rps"],
                "planned_arrivals": spec["scheduled_requests"],
                "status": "complete" if completed else ("partial" if rows else "not_observed"),
                "logged_sequence_gaps": sorted(set(range(max(seq) + 1)) - set(seq))
                if seq
                else [],
                "last_logged_scheduled_s": max((r["scheduled_s"] for r in rows), default=None),
                "last_logged_completion_phase_s": max(
                    (
                        r["scheduled_s"] + r["arrival_to_finish_ms"] / 1000
                        for r in rows
                        if "arrival_to_finish_ms" in r
                    ),
                    default=None,
                ),
                "wall_seconds_with_drain": saved["wall_seconds_with_drain"] if saved else None,
                "completed_success_rps": saved["completed_success_rps"] if completed else None,
                **recovered,
                "per_pod": pods,
                "cpu_core_s_sampled_sum": sum(p["cpu_core_s"] for p in pods) if pods else None,
                "cpu_throttled_s_sampled_sum": sum(p["cpu_throttled_s"] for p in pods)
                if pods
                else None,
                "maximum_pod_cgroup_peak_mib": max(
                    (p["memory_peak_mib_cumulative"] for p in pods), default=None
                ),
                "maximum_pod_rss_hwm_mib": max(
                    (p["rss_hwm_mib_cumulative"] for p in pods), default=None
                ),
                "cache_snapshot": cache,
            }
        )
    overall_complete = all(s["status"] == "complete" for s in segments)
    cache = report["cache"]
    expected_denials = ("list", "read_original", "overwrite_original")
    cleanup = cleanup_summary(blobs.get(OPTIONAL_CLEANUP), report["run_id"])
    result = {
        "schema": "workshop-v23-long-soak-recovered-v1",
        "source_artifacts": {
            name: sha_info(blobs[name]) for name in (*INPUTS, OPTIONAL_CLEANUP) if name in blobs
        },
        "status": "all_segments_logged" if overall_complete else "interrupted",
        "full_run_validated": False,
        "original_report_cleanup_recorded": report.get("cleanup") is not None,
        "recovery_cleanup": cleanup,
        "final_cache_audit_verified": False,
        "request_rows": len(requests),
        "telemetry_rows": len(telemetry),
        "last_telemetry_elapsed_s": max((r["elapsed_s"] for r in telemetry), default=None),
        "plan": {
            k: plan[k]
            for k in (
                "mode",
                "shared_cache",
                "total_scheduled_seconds",
                "pods",
                "cpu_limit_per_pod",
                "memory_limit_mib_per_pod",
                "server_inflight_per_pod",
                "bounded_client_inflight",
                "roster_assumption",
                "active_teams",
                "cohort_seconds",
                "periodic_sample_seconds",
                "six_view_every_n",
                "pose_seed",
            )
        },
        "environment": {k: report["environment"][k] for k in ("os", "host_logical_cpus")},
        "sample_fingerprints": {
            k: {key: report["samples"][k][key] for key in ("bytes", "sha256")}
            for k in ("synthetic_machine_base", "arm", "gripper", "dog")
        },
        "image_digest": report["image"],
        "minio_image_digest": report["minio_image"],
        "security_setup": {
            "tls": cache["tls"],
            "sts_prefix_only": cache["sts_prefix_only"],
            "sts_requested_seconds": cache["sts_requested_seconds"],
            "sts_remaining_seconds_at_setup": cache["sts_remaining_seconds_at_setup"],
            "restricted_access_denied": {
                k: cache["restricted_denials"].get(k) == "AccessDenied"
                for k in expected_denials
            },
        },
        "segments": segments,
    }
    if plan["mode"] == "warm":
        warm_rows = [r for r in requests if r["phase"] == "warmup"]
        warm = report.get("warmup") or {}
        metrics = request_metrics(warm_rows)
        if sorted(r["sequence"] for r in warm_rows) != list(range(len(warm_rows))):
            raise ValueError("Warmup sequence mismatch")
        if warm.get("performed") and warm["request_count"] != len(warm_rows):
            raise ValueError("Warmup report/log discrepancy")
        warm_valid = bool(
            warm.get("performed") is True
            and len(warm_rows) == plan["active_teams"] * 3
            and metrics["successful"] == len(warm_rows)
            and warm.get("expected_derivatives") == len(warm_rows)
            and warm.get("observed_derivatives", 0) >= len(warm_rows)
        )
        result["warmup"] = {
            "verified": warm_valid,
            "elapsed_s": warm.get("elapsed_s"),
            "expected_derivatives": warm.get("expected_derivatives"),
            "observed_derivatives": warm.get("observed_derivatives"),
            **metrics,
        }
        result["timed_request_rows"] = len(requests) - len(warm_rows)
        verified = cache.get("verified", [])
        result["final_cache_audit"] = {
            "expected_keys_from_success": cache.get("expected_keys_from_success"),
            "allowed_keys_from_requests": cache.get("allowed_keys_from_requests"),
            "actual_verified_derivatives": cache.get("actual_verified_derivatives"),
            "missing_expected_keys": cache.get("missing_expected_keys"),
            "all_verified_objects_hmac_and_sts": bool(verified)
            and all(
                r.get("hmac_verified") is True and r.get("sts_read") is True for r in verified
            ),
            "verified_object_bytes": sum(r["bytes"] for r in verified) if verified else None,
        }
        audit = result["final_cache_audit"]
        result["final_cache_audit_verified"] = bool(
            audit["all_verified_objects_hmac_and_sts"]
            and cache.get("audit_status", "verified") == "verified"
            and audit["missing_expected_keys"] == 0
            and audit["actual_verified_derivatives"]
            == audit["expected_keys_from_success"]
            == len(verified)
            and len(verified) >= (warm.get("observed_derivatives") or 0)
            and audit["allowed_keys_from_requests"] is not None
            and audit["allowed_keys_from_requests"] >= len(verified)
        )
        report_hashes = report.get("artifact_sha256", {})
        final_hashes_match = all(
            name in blobs and report_hashes.get(name) == sha_info(blobs[name])["sha256"]
            for name in ("requests.jsonl", "telemetry.jsonl", OPTIONAL_CLEANUP)
        )
        telemetry_valid = bool(telemetry) and all(
            "telemetry_error" not in r
            and r.get("state", {}).get("Running") is True
            and r["state"].get("OOMKilled") is False
            and r["state"].get("RestartCount") == 0
            and all(
                k in r
                for k in ("cpu", "memory_current_bytes", "memory_peak_bytes", "rss_hwm_kib")
            )
            and r.get("memory_events", {}).get("oom") == 0
            and r.get("memory_events", {}).get("oom_kill") == 0
            for r in telemetry
        )
        result["final_report_hashes_verified"] = final_hashes_match
        result["periodic_telemetry_verified"] = telemetry_valid
        failure = report.get("failure")
        result["recorded_failure"] = (
            {"phase": "cache-audit", "error": "RuntimeError"}
            if failure == {"phase": "cache-audit", "error": "RuntimeError"}
            else {"phase": "other", "error": "redacted_error"}
            if failure
            else None
        )
        result["full_run_validated"] = bool(
            overall_complete
            and warm_valid
            and result["final_cache_audit_verified"]
            and final_hashes_match
            and telemetry_valid
            and result["original_report_cleanup_recorded"]
            and cleanup
            and cleanup["recorded_cleanup_success"]
            and cleanup["container_oom_killed_count"] == 0
            and cleanup["container_restart_count_sum"] == 0
            and report.get("failure") is None
            and report.get("stopped") is False
            and report.get("periodic_telemetry_fault") is False
            and all(
                not phase["timeouts"]
                and not phase["client_drops"]
                and all(key == "200:0" or key.startswith("503:") for key in phase["counts"])
                and not any(pod["restart_or_oom"] for pod in phase["per_pod"])
                for phase in segments
            )
        )
        if overall_complete:
            result["status"] = (
                "complete_verified_local_experiment"
                if result["full_run_validated"]
                else "complete_timed_schedule_failed_gate"
            )
    if "audit_status" in cache:
        allowed_reasons = {
            "unexpected_key",
            "duplicate_key",
            "oversized_derivative",
            "bad_glb_magic",
            "size_mismatch",
            "hmac_mismatch",
            "read_error",
            "list_error",
            "snapshot_error",
            "inventory_changed",
            "missing_expected_key",
        }
        counts = cache["reason_counts"]
        if not set(counts) <= allowed_reasons or any(
            type(n) is not int or n < 0 for n in counts.values()
        ):
            raise ValueError("Invalid diagnostic reason counts")
        scope_fields = (
            "team",
            "cap",
            "allowed",
            "expected",
            "observed",
            "verified",
            "missing_expected",
        )
        scopes = [{k: row[k] for k in scope_fields} for row in cache["scope_cap_counts"]]
        if any(type(n) is not int or n < 0 for row in scopes for n in row.values()):
            raise ValueError("Invalid diagnostic scope counts")
        result["audit_diagnostics"] = {
            "status": "verified" if cache["audit_status"] == "verified" else "failed",
            "enumeration_complete": cache["enumeration_complete"] is True,
            "reason_counts": counts,
            "scope_cap_counts": scopes,
            **{
                k: int(cache[k])
                for k in ("listed_objects", "unmatched_keys", "rejected_object_count")
            },
        }
    if "source_overlay" in report:
        overlay = report["source_overlay"]
        if not all(
            re.fullmatch(pattern, overlay[key])
            for key, pattern in (
                ("revision", r"[0-9a-f]{40}"),
                ("git_tree", r"[0-9a-f]{40}"),
                ("sha256", r"[0-9a-f]{64}"),
            )
        ):
            raise ValueError("Invalid source overlay fingerprint")
        source_verified = (
            type(overlay["files"]) is int
            and overlay["files"] > 0
            and overlay["read_only_verified_pods"] == list(range(1, plan["pods"] + 1))
        )
        result["source_overlay"] = {
            k: overlay[k]
            for k in ("revision", "git_tree", "files", "sha256", "read_only_verified_pods")
        }
        result["source_overlay"]["verified"] = source_verified
        if "trace_wrapper_sha256" in overlay:
            if not re.fullmatch(r"[0-9a-f]{64}", overlay["trace_wrapper_sha256"]):
                raise ValueError("Invalid diagnostic wrapper digest")
            result["source_overlay"].update(
                {
                    "trace_wrapper_sha256": overlay["trace_wrapper_sha256"],
                    "trace_read_only_verified_pods": overlay["trace_read_only_verified_pods"],
                    "trace_wrapper_verified": overlay["trace_read_only_verified_pods"]
                    == list(range(1, plan["pods"] + 1)),
                }
            )
        allowed_actions = {
            "frame",
            "preview-six",
            "inspect",
            "resize",
            "export",
            "demo",
            "urdf",
            "rig",
        }
        diagnostics = []
        for row in report.get("validation_logs", []):
            if type(row["pod"]) is not int or not 1 <= row["pod"] <= plan["pods"]:
                raise ValueError("Invalid validation pod")
            entries = []
            for entry in row["entries"]:
                if (
                    entry["action"] not in allowed_actions
                    or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", entry["cause"])
                    or not all(
                        re.fullmatch(r"[A-Za-z0-9_.-]+\.py:[A-Za-z0-9_<>.]+:[0-9]+", frame)
                        for frame in entry["locations"]
                    )
                ):
                    raise ValueError("Invalid validation diagnostic")
                entries.append({k: entry[k] for k in ("action", "cause", "locations")})
            diagnostics.append(
                {"pod": row["pod"], "complete": row["complete"] is True, "entries": entries}
            )
        result["validation_logs"] = diagnostics
        # Recipe metadata comes from the synthetic load plan, never model content or raw response text.
        error_rows = []
        for row in requests:
            if row.get("http") == 200 and row.get("code") == 422:
                if (
                    row["case"] not in ("fab_arm", "fab_dog", "dual_arm")
                    or row["action"] not in allowed_actions
                ):
                    raise ValueError("Invalid synthetic error recipe")
                error_rows.append(
                    {
                        k: row[k]
                        for k in (
                            "phase",
                            "sequence",
                            "team",
                            "case",
                            "pod",
                            "action",
                            "angle_z_deg",
                            "hip_rad",
                            "code",
                        )
                    }
                )
        result["synthetic_business_422_recipes"] = error_rows
        if result["full_run_validated"] and not source_verified:
            result["full_run_validated"] = False
            result["status"] = "complete_timed_schedule_failed_gate"
    if "sender" in report:
        sender = report["sender"]
        result["sender"] = {
            "path": "linux_sibling_private_docker_dns",
            "sender_os": "Linux" if sender.get("sender_os") == "Linux" else "unverified",
            "read_only_verified": sender.get("read_only_verified") is True,
            "fixture_fingerprints_verified": sender.get("fixture_fingerprints_verified")
            is True,
            "sender_cpu_limit": sender.get("sender_cpu_limit"),
            "sender_mem_limit_mib": sender.get("sender_mem_limit_mib"),
            "code_fingerprints": {
                k: v
                for k, v in sender.get("code_fingerprints", {}).items()
                if k in ("v23_linux_sender.py", "v23_sender_protocol.py")
                and re.fullmatch(r"[0-9a-f]{64}", v)
            },
            "final_state": {
                k: sender.get("final_state", {}).get(k)
                for k in ("Running", "OOMKilled", "RestartCount")
            },
            "final_telemetry_unavailable": sender.get("final_telemetry_unavailable") is True,
            "final_cgroup_stats": sender.get("final_cgroup_stats"),
        }
        result["plan"]["data_plane"] = "linux_sibling_private_docker_dns"
        for phase in result["segments"]:
            matched = [
                row
                for row in requests
                if row["phase"] == f"segment-{phase['index']}"
                and "sender_dispatch_monotonic_s" in row
            ]
            stamps = [row["sender_dispatch_monotonic_s"] for row in matched]
            phase["sender_dispatch"] = {
                "requests": len(stamps),
                "span_seconds": max(stamps) - min(stamps) if len(stamps) >= 2 else None,
                "body_build_ms": percentiles([row["sender_body_build_ms"] for row in matched]),
                "control_round_trip_ms": percentiles(
                    [row["sender_control_round_trip_ms"] for row in matched]
                ),
            }
        if not (
            result["sender"]["read_only_verified"]
            and result["sender"]["fixture_fingerprints_verified"]
            and result["sender"]["sender_os"] == "Linux"
            and result["sender"]["final_state"]
            == {"Running": True, "OOMKilled": False, "RestartCount": 0}
            and not result["sender"]["final_telemetry_unavailable"]
        ):
            result["full_run_validated"] = False
            if overall_complete:
                result["status"] = "complete_timed_schedule_failed_gate"
    # The opt-in ingress probe stores only pre-sanitized numeric/boolean entries and enumerated reasons.
    # Preserve counts and anomalies without raw request headers, SHA strings, or storage keys.
    if "ingress_integrity" in report:
        probe = report["ingress_integrity"]
        result["ingress_integrity"] = {
            "verified": probe["verified"] is True,
            "logs_complete": probe["logs_complete"] is True,
            "counts": {
                k: int(v) for k, v in probe["counts"].items() if re.fullmatch(r"[a-z_]+", k)
            },
            "anomaly_count": len(probe["anomalies"]),
            "anomalous_sequences": [
                row["diagnostic_sequence"]
                for row in probe["anomalies"]
                if type(row["diagnostic_sequence"]) is int
            ],
        }
        # Preserve exact synthetic integrity failure recipe and verified raw-body lengths/flags,
        # without response text, asserted/actual digest values, header values, or source bytes.
        failures = []
        for row in requests:
            if row.get("error") != "AssetIntegrityMismatch":
                continue
            seq = row["diagnostic_sequence"]
            match = [
                entry for entry in probe["anomalies"] if entry["diagnostic_sequence"] == seq
            ]
            if len(match) != 1:
                raise ValueError("Integrity failure missing exact anomaly correlation")
            if row["case"] not in ("fab_arm", "fab_dog", "dual_arm") or row["action"] not in (
                "frame",
                "preview-six",
            ):
                raise ValueError("Invalid integrity diagnostic synthetic recipe")
            failures.append(
                {
                    **{
                        k: row[k]
                        for k in (
                            "diagnostic_sequence",
                            "phase",
                            "sequence",
                            "team",
                            "case",
                            "pod",
                            "action",
                            "http",
                            "code",
                            "expected_body_bytes",
                            "expected_part_sizes",
                            "planned_cap",
                        )
                    },
                    "body_evidence": [
                        {k: e[k] for k in ("declared_bytes", "actual_bytes", "body_hash_match")}
                        for e in match[0]["entries"]
                        if e["kind"] == "body"
                    ],
                    "part_log_count": sum(e["kind"] == "part" for e in match[0]["entries"]),
                    "proxy_log_count": (
                        sum(
                            e["diagnostic_sequence"] == seq
                            for e in report["proxy_trace"]["entries"]
                        )
                        if "proxy_trace" in report
                        else None
                    ),
                }
            )
        result["ingress_integrity"]["failures"] = failures
        if probe["verified"] is not True:
            result["full_run_validated"] = False
            if overall_complete:
                result["status"] = "complete_timed_schedule_failed_gate"
            elif failures and report.get("stopped") is True:
                result["status"] = "stopped_on_integrity_mismatch"
    if "proxy_trace" in report:
        probe = report["proxy_trace"]
        result["proxy_trace"] = {
            "counts": {
                k: int(v) for k, v in probe["counts"].items() if re.fullmatch(r"[a-z_]+", k)
            },
            "anomaly_count": len(probe["anomalies"]),
            "anomalous_sequences": [
                row["diagnostic_sequence"]
                for row in probe["anomalies"]
                if type(row["diagnostic_sequence"]) is int
            ],
        }
        # The wrapper is a diagnostic, not an uninstrumented capacity result.
        result["full_run_validated"] = False
        if overall_complete and result["status"] != "complete_timed_schedule_failed_gate":
            result["status"] = "complete_diagnostic_schedule_not_capacity_acceptance"
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input_dir", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    blobs = {name: (args.input_dir / name).read_bytes() for name in INPUTS}
    if (args.input_dir / OPTIONAL_CLEANUP).is_file():
        blobs[OPTIONAL_CLEANUP] = (args.input_dir / OPTIONAL_CLEANUP).read_bytes()
    if any((args.input_dir / name).read_bytes() != data for name, data in blobs.items()):
        raise SystemExit("Input changed during read; use a stable snapshot")
    result = json.dumps(aggregate(blobs), indent=2, sort_keys=True) + "\n"
    if args.output:
        with args.output.open("x", encoding="utf-8", newline="\n") as stream:
            stream.write(result)
    else:
        print(result, end="")


if __name__ == "__main__":
    main()
