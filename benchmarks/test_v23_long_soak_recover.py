"""Tests for offline recovery and deliberately restricted output."""

import copy
import json
import unittest

import v23_long_soak_recover as recovery


def sample(label, elapsed, usage):
    return {
        "label": label,
        "elapsed_s": elapsed,
        "pod": 1,
        "cpu": {"usage_usec": usage, "throttled_usec": 10, "nr_throttled": 1},
        "state": {
            "Running": True,
            "OOMKilled": False,
            "RestartCount": 0,
            "StartedAt": "private-container-time",
        },
        "memory_peak_bytes": 50 * recovery.MIB,
        "memory_current_bytes": 25 * recovery.MIB,
        "rss_hwm_kib": 1024 * 100,
        "memory_events": {"oom": 0, "oom_kill": 0},
        "container": "private-container-id",
    }


def request(phase, sequence, http):
    return {
        "phase": phase,
        "sequence": sequence,
        "scheduled_s": sequence * 1.0,
        "team": 1,
        "http_attempted": True,
        "http": http,
        "code": 0 if http == 200 else 503,
        "wall_ms": 500,
        "arrival_to_finish_ms": 505,
        "message": "private-response-text",
    }


def encode_rows(rows):
    return "".join(json.dumps(r) + "\n" for r in rows).encode()


def fixture():
    requests = [
        request("segment-1", 0, 200),
        request("segment-2", 0, 503),
        request("segment-2", 1, 200),
    ]
    telemetry = [
        sample("segment-1-before", 0.0, 500),
        sample("segment-1-after", 1.0, 1000500),
        sample("segment-2-before", 1.1, 1000500),
        sample("periodic", 2.0, 1800500),
    ]
    metrics = recovery.request_metrics(requests[:1])
    pods = recovery.observed_pods(telemetry, "segment-1", True, 1)
    report = {
        "run_id": "private-run",
        "plan": {
            "segments": [
                {"index": 1, "seconds": 1, "rps": 1, "scheduled_requests": 1},
                {"index": 2, "seconds": 2, "rps": 2, "scheduled_requests": 4},
            ],
            "mode": "cold",
            "shared_cache": True,
            "total_scheduled_seconds": 3,
            "pods": 1,
            "cpu_limit_per_pod": 1,
            "memory_limit_mib_per_pod": 2048,
            "server_inflight_per_pod": 1,
            "bounded_client_inflight": 12,
            "roster_assumption": 75,
            "active_teams": 4,
            "cohort_seconds": 600,
            "periodic_sample_seconds": 15,
            "six_view_every_n": 10,
            "pose_seed": 2,
        },
        "segments": [
            {
                "index": 1,
                "stopped": False,
                "wall_seconds_with_drain": 1.0,
                "completed_success_rps": 1.0,
                "per_pod": pods,
                "cache": {"objects": 1, "bytes": 50},
                **metrics,
            }
        ],
        "environment": {"os": "Windows", "host_logical_cpus": 12, "host_name": "private-host"},
        "samples": {
            k: {"bytes": 5, "sha256": "0" * 64}
            for k in ("synthetic_machine_base", "arm", "gripper", "dog")
        },
        "image": "sha256:" + "0" * 64,
        "minio_image": "sha256:" + "1" * 64,
        "cache": {
            "tls": True,
            "sts_prefix_only": True,
            "sts_requested_seconds": 5400,
            "sts_remaining_seconds_at_setup": 5399,
            "restricted_denials": {
                k: "AccessDenied" for k in ("list", "read_original", "overwrite_original")
            },
        },
        "cleanup": None,
    }
    cleanup = {
        "run_id": report["run_id"],
        "removed": [
            {
                "kind": "container",
                "id": "private-cleanup-id",
                "state": {"ExitCode": 255, "OOMKilled": False, "RestartCount": 0},
            },
            {"kind": "network", "id": "private-network"},
            {"kind": "volume", "id": "private-volume"},
        ],
        "remaining": {"containers": [], "networks": [], "volumes": []},
        "errors": [],
        "private_temp_removed": True,
    }
    return {
        "report.json": json.dumps(report).encode(),
        "requests.jsonl": encode_rows(requests),
        "telemetry.jsonl": encode_rows(telemetry),
        "cleanup.json": json.dumps(cleanup).encode(),
    }


class RecoveryTest(unittest.TestCase):
    def test_partial_is_not_complete_and_cleanup_remains_separate(self):
        result = recovery.aggregate(fixture())
        self.assertEqual(result["status"], "interrupted")
        self.assertFalse(result["full_run_validated"])
        self.assertFalse(result["final_cache_audit_verified"])
        first, second = result["segments"]
        self.assertEqual(first["status"], "complete")
        self.assertEqual(first["cache_snapshot"], {"objects": 1, "bytes": 50})
        self.assertEqual(first["cpu_core_s_sampled_sum"], 1.0)
        self.assertEqual(second["status"], "partial")
        self.assertEqual(second["successful"], 1)
        self.assertEqual(second["server_503"], 1)
        self.assertIsNone(second["completed_success_rps"])
        self.assertIsNone(second["cache_snapshot"])
        self.assertAlmostEqual(second["cpu_core_s_sampled_sum"], 0.8)
        self.assertFalse(result["original_report_cleanup_recorded"])
        self.assertTrue(result["recovery_cleanup"]["recorded_cleanup_success"])
        self.assertEqual(result["recovery_cleanup"]["container_exit_codes"], [255])
        self.assertNotIn("private-", json.dumps(result))

    def test_missing_cleanup_does_not_infer_success(self):
        blobs = fixture()
        del blobs["cleanup.json"]
        result = recovery.aggregate(blobs)
        self.assertIsNone(result["recovery_cleanup"])
        self.assertNotIn("cleanup.json", result["source_artifacts"])

    def test_mismatched_cleanup_is_rejected(self):
        blobs = fixture()
        cleanup = json.loads(blobs["cleanup.json"])
        cleanup["run_id"] = "different"
        blobs["cleanup.json"] = json.dumps(cleanup).encode()
        with self.assertRaisesRegex(ValueError, "different run"):
            recovery.aggregate(blobs)

    def test_report_discrepancy_and_duplicate_rejected(self):
        blobs = fixture()
        rows = recovery.jsonl(blobs["requests.jsonl"])
        wrong_status = copy.deepcopy(rows)
        wrong_status[0]["http"] = 503
        wrong_status[0]["code"] = 503
        blobs["requests.jsonl"] = encode_rows(wrong_status)
        with self.assertRaisesRegex(ValueError, "report/log discrepancy"):
            recovery.aggregate(blobs)
        blobs["requests.jsonl"] = encode_rows(rows + [rows[-1]])
        with self.assertRaisesRegex(ValueError, "Duplicated"):
            recovery.aggregate(blobs)

    def test_nearest_rank_percentiles_match_runner(self):
        values = list(range(1, 142))
        stats = recovery.percentiles(values)
        self.assertEqual(stats["p95"], 134)
        self.assertEqual(stats["p99"], 140)
        self.assertEqual(stats["n"], 141)


if __name__ == "__main__":
    unittest.main()
