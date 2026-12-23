"""Pure unit checks; run directly from benchmarks with the pinned benchmark Python."""

import hashlib
import json
import struct
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import v23_long_soak as soak


class LongSoakTest(unittest.TestCase):
    def test_total_duration_and_fixed_offered_arrivals(self):
        self.assertEqual(soak.duration_seconds("30m"), 1800)
        self.assertEqual(soak.duration_seconds("4h"), 14400)
        p = soak.segments(1800, [0.5, 1.0, 2.0])
        self.assertEqual([x["seconds"] for x in p], [600, 600, 600])
        self.assertEqual([x["scheduled_requests"] for x in p], [300, 600, 1200])
        self.assertEqual(
            sum(x["scheduled_requests"] for x in soak.segments(14400, [0.5, 1.0, 2.0])), 16800
        )
        self.assertEqual(sum(x["seconds"] for x in soak.segments(61, [0.5, 1.0, 2.0])), 61)

    def test_cold_cohort_rotates_all_75_warm_stays_four(self):
        self.assertEqual(soak.cohort(0, "cold", 600), (1, 2, 3, 4))
        self.assertEqual(soak.cohort(600, "cold", 600), (5, 6, 7, 8))
        all_teams = set(t for i in range(24) for t in soak.cohort(i * 600, "cold", 600))
        self.assertEqual(all_teams, set(range(1, 76)))
        self.assertEqual(soak.cohort(14400, "warm", 600), (1, 2, 3, 4))

    def test_cold_source_digest_changes_but_binary_stays_identical(self):
        raw = soak.fixture(19)
        tagged = [soak.tagged_glb(raw, team) for team in (1, 2)]
        self.assertNotEqual(hashlib.sha256(raw).digest(), hashlib.sha256(tagged[0]).digest())
        self.assertNotEqual(
            hashlib.sha256(tagged[0]).digest(), hashlib.sha256(tagged[1]).digest()
        )

        def bin_chunk(blob):
            magic, version, total = struct.unpack_from("<4sII", blob)
            self.assertEqual((magic, version, total), (b"glTF", 2, len(blob)))
            length, _ = struct.unpack_from("<I4s", blob, 12)
            return blob[20 + length :]

        self.assertEqual(bin_chunk(raw), bin_chunk(tagged[0]))
        self.assertEqual(bin_chunk(raw), bin_chunk(tagged[1]))

    def test_cache_isolation_key_varies_scope_source_and_cap(self):
        secret = b"x" * 32
        a = hashlib.sha256(b"a").hexdigest()
        b = hashlib.sha256(b"b").hexdigest()
        first = soak.cache_key(secret, 1, a, 212593)
        keys = {
            first,
            soak.cache_key(secret, 2, a, 212593),
            soak.cache_key(secret, 1, b, 212593),
            soak.cache_key(secret, 1, a, 702587),
        }
        self.assertEqual(len(keys), 4)
        self.assertEqual(first, soak.cache_key(secret, 1, a, 212593))
        self.assertTrue(first.startswith(soak.PREFIX))

    def test_statuses_percentiles_and_client_drop_separate(self):
        rows = [
            {
                "team": 1,
                "http": 200,
                "code": 0,
                "wall_ms": 10,
                "arrival_to_finish_ms": 15,
                "http_attempted": True,
            },
            {
                "team": 2,
                "http": 200,
                "code": 0,
                "wall_ms": 20,
                "arrival_to_finish_ms": 25,
                "http_attempted": True,
            },
            {"team": 3, "http": 503, "code": 503, "wall_ms": 5, "http_attempted": True},
            {"team": 4, "error": "TimeoutError", "http_attempted": True},
            {"team": 4, "error": "ClientBackpressure"},
            {"team": 4, "error": "SchedulerMissed"},
        ]
        result = soak.request_summary(rows, 2)
        self.assertEqual(result["successful"], 2)
        self.assertEqual(result["actual_http_requests"], 4)
        self.assertEqual(result["server_503"], 1)
        self.assertEqual(result["timeouts"], 1)
        self.assertEqual(result["client_drops"], 2)
        self.assertEqual(result["completed_success_rps"], 1)
        self.assertEqual(result["success_http_ms"]["p99"], 20)
        self.assertEqual(result["success_end_to_end_ms"]["p95"], 25)

    def test_oom_and_restart_detection(self):
        def sample(cpu, oom=0, restart=0):
            return {
                "pod": 1,
                "state": {
                    "Running": True,
                    "OOMKilled": False,
                    "StartedAt": "t",
                    "RestartCount": restart,
                },
                "cpu": {"usage_usec": cpu, "throttled_usec": 10, "nr_throttled": 1},
                "memory_peak_bytes": 1024 * 2**20,
                "rss_hwm_kib": 1024 * 1024,
                "memory_events": {"oom": oom, "oom_kill": oom},
            }

        before = sample(100)
        after = sample(1_000_100)
        row = soak.resource_delta([before], [after])[0]
        self.assertEqual(row["cpu_core_s"], 1.0)
        self.assertFalse(row["restart_or_oom"])
        self.assertTrue(
            soak.resource_delta([before], [sample(1_000_100, oom=1)])[0]["restart_or_oom"]
        )
        self.assertTrue(
            soak.resource_delta([before], [sample(1_000_100, restart=1)])[0]["restart_or_oom"]
        )

    def test_cleanup_refuses_foreign_name_and_retains_first_evidence(self):
        run = "a" * 12
        with tempfile.TemporaryDirectory() as out:
            manifest = Path(out) / "manifest.json"
            manifest.write_text(
                json.dumps({"run_id": run, "private_temp": str(Path(out) / "absent")})
            )
            owned = {"containers": ["foreign-id"], "networks": [], "volumes": []}
            with (
                patch.object(soak, "list_owned", return_value=owned),
                patch.object(soak, "docker", return_value=f"foreign-name {run}") as docker,
            ):
                first = soak.cleanup(manifest)
                second = soak.cleanup(manifest)
                self.assertTrue(first["errors"])
                self.assertTrue(second["errors"])
                self.assertNotEqual(first["evidence_file"], second["evidence_file"])
                self.assertEqual(
                    json.loads((Path(out) / "cleanup.json").read_text())["evidence_file"],
                    first["evidence_file"],
                )
                self.assertTrue(all("rm" not in call.args for call in docker.call_args_list))


if __name__ == "__main__":
    unittest.main()
