"""Pure unit checks; run directly from benchmarks with the pinned benchmark Python."""

import hashlib
import hmac
import io
import json
import struct
import tempfile
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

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

    def audit_fixture(self, directory):
        run = soak.Run.__new__(soak.Run)
        run.args = SimpleNamespace(cache=True)
        run.signing = b"private-signing-secret" * 2
        run.bucket = "private-bucket"
        run.report = {"cache": {}}
        run.out = Path(directory)
        run.cache_snapshot_rows = []
        source = hashlib.sha256(b"synthetic source").hexdigest()
        cases = [(team, "fab_arm", source) for team in range(1, 8)]
        run.allowed_keys = set(cases)
        run.touched = set(cases)
        keys = [
            soak.cache_key(run.signing, team, source, soak.CASE_CAPS[case])
            for team, case, source in cases
        ]
        return run, keys

    def test_audit_retains_verified_and_classifies_each_rejection_atomically(self):
        with tempfile.TemporaryDirectory() as directory:
            run, keys = self.audit_fixture(directory)
            magic = b"glTF" + b"synthetic"
            bad_magic = b"bad!" + b"synthetic"
            unknown = "private-unknown-key"
            items = [
                SimpleNamespace(object_name=unknown, size=2),
                SimpleNamespace(object_name=keys[0], size=len(magic)),
                SimpleNamespace(object_name=keys[1], size=24 * 1024**2 + 1),
                SimpleNamespace(object_name=keys[2], size=len(bad_magic)),
                SimpleNamespace(object_name=keys[3], size=len(magic) + 1),
                SimpleNamespace(object_name=keys[4], size=len(magic)),
                SimpleNamespace(object_name=keys[5], size=len(magic)),
                SimpleNamespace(object_name=keys[0], size=len(magic)),
            ]
            responses = {}
            for key, body in (
                (keys[0], magic),
                (keys[2], bad_magic),
                (keys[3], magic),
                (keys[4], magic),
            ):
                response = Mock()
                response.stream.return_value = iter((body[:2], body[2:]))
                signature = hmac.new(
                    run.signing,
                    key.encode("ascii") + b"\x00" + hashlib.sha256(body).digest(),
                    hashlib.sha256,
                ).hexdigest()
                response.headers = {
                    "x-amz-meta-proxy-mac": "bad" if key == keys[4] else signature
                }
                responses[key] = response

            def read(_bucket, key):
                if key == keys[5]:
                    raise OSError("private-read-error-secret")
                return responses[key]

            run.admin = Mock()
            run.admin.list_objects.return_value = items
            run.bounded = Mock()
            run.bounded.get_object.side_effect = read
            with self.assertRaisesRegex(RuntimeError, "shared cache audit failed"):
                run.audit_cache()
            # Atomic report is present before cleanup and before the exception escapes.
            evidence = json.loads((Path(directory) / "report.json").read_text())["cache"]
            self.assertEqual(evidence["audit_status"], "failed")
            self.assertTrue(evidence["enumeration_complete"])
            self.assertEqual(evidence["listed_objects"], 8)
            self.assertEqual(evidence["actual_verified_derivatives"], 1)
            self.assertEqual(evidence["unmatched_keys"], 1)
            self.assertEqual(evidence["rejected_object_count"], 7)
            self.assertEqual(evidence["missing_expected_keys"], 6)
            self.assertEqual(
                evidence["reason_counts"],
                {
                    "unexpected_key": 1,
                    "duplicate_key": 1,
                    "oversized_derivative": 1,
                    "bad_glb_magic": 1,
                    "size_mismatch": 1,
                    "hmac_mismatch": 1,
                    "read_error": 1,
                    "missing_expected_key": 6,
                },
            )
            self.assertEqual(
                evidence["scope_cap_counts"][0],
                {
                    "team": 1,
                    "cap": soak.CASE_CAPS["fab_arm"],
                    "allowed": 1,
                    "expected": 1,
                    "observed": 1,
                    "verified": 1,
                    "missing_expected": 0,
                },
            )
            self.assertEqual(len(evidence["object_classifications"]), 8)
            self.assertEqual(
                evidence["object_classifications"][0],
                {
                    "ordinal": 1,
                    "status": "rejected",
                    "reasons": ["unexpected_key"],
                },
            )
            read_keys = [c.args[1] for c in run.bounded.get_object.call_args_list]
            self.assertNotIn(unknown, read_keys)
            self.assertNotIn(keys[1], read_keys)
            for response in responses.values():
                response.close.assert_called_once()
                response.release_conn.assert_called_once()
            encoded = json.dumps(evidence)
            for key in keys + [
                unknown,
                "private-signing-secret",
                "private-bucket",
                "private-read-error-secret",
            ]:
                self.assertNotIn(key, encoded)

    def test_audit_keeps_verified_entries_if_listing_breaks(self):
        with tempfile.TemporaryDirectory() as directory:
            run, keys = self.audit_fixture(directory)
            body = b"glTF" + b"synthetic"
            item = SimpleNamespace(object_name=keys[0], size=len(body))

            def partial():
                yield item
                raise OSError("private-list-error-secret")

            response = Mock()
            response.stream.return_value = iter((body,))
            response.headers = {
                "x-amz-meta-proxy-mac": hmac.new(
                    run.signing,
                    keys[0].encode("ascii") + b"\x00" + hashlib.sha256(body).digest(),
                    hashlib.sha256,
                ).hexdigest()
            }
            run.admin = Mock()
            run.admin.list_objects.side_effect = [
                partial(),
                OSError("private-snapshot-error-secret"),
            ]
            run.bounded = Mock()
            run.bounded.get_object.return_value = response
            with self.assertRaisesRegex(RuntimeError, "shared cache audit failed"):
                run.audit_cache()
            evidence = json.loads((Path(directory) / "report.json").read_text())["cache"]
            self.assertFalse(evidence["enumeration_complete"])
            self.assertEqual(evidence["actual_verified_derivatives"], 1)
            self.assertEqual(
                evidence["reason_counts"],
                {"list_error": 1, "missing_expected_key": 6, "snapshot_error": 1},
            )
            self.assertNotIn("private-", json.dumps(evidence))

    def test_audit_valid_gate_and_same_size_inventory_change(self):
        for changed in (False, True):
            with self.subTest(changed=changed), tempfile.TemporaryDirectory() as directory:
                run, keys = self.audit_fixture(directory)
                run.allowed_keys = run.touched = {min(run.touched)}
                body = b"glTF" + b"synthetic"
                item = SimpleNamespace(object_name=keys[0], size=len(body), etag="original")
                later = SimpleNamespace(
                    object_name="private-replaced-key" if changed else keys[0],
                    size=len(body),
                    etag="original",
                )
                response = Mock()
                response.stream.return_value = iter((body,))
                response.headers = {
                    "x-amz-meta-proxy-mac": hmac.new(
                        run.signing,
                        keys[0].encode("ascii") + b"\x00" + hashlib.sha256(body).digest(),
                        hashlib.sha256,
                    ).hexdigest()
                }
                run.admin = Mock()
                run.admin.list_objects.side_effect = [[item], [later]]
                run.bounded = Mock()
                run.bounded.get_object.return_value = response
                if changed:
                    with self.assertRaises(RuntimeError):
                        run.audit_cache()
                else:
                    run.audit_cache()
                evidence = json.loads((Path(directory) / "report.json").read_text())["cache"]
                self.assertEqual(evidence["audit_status"], "failed" if changed else "verified")
                self.assertEqual(
                    evidence["reason_counts"], {"inventory_changed": 1} if changed else {}
                )
                self.assertEqual(evidence["actual_verified_derivatives"], 1)
                self.assertNotIn("private-replaced-key", json.dumps(evidence))

    def test_audit_rejects_stream_exceeding_size_limit(self):
        with tempfile.TemporaryDirectory() as directory:
            run, keys = self.audit_fixture(directory)
            run.allowed_keys = run.touched = {min(run.touched)}
            item = SimpleNamespace(object_name=keys[0], size=1)
            response = Mock()
            # Reuse one chunk; no 24 MiB fixture or body accumulation.
            response.stream.return_value = iter([b"x" * (256 * 1024)] * 97)
            run.admin = Mock()
            run.admin.list_objects.return_value = [item]
            run.bounded = Mock()
            run.bounded.get_object.return_value = response
            with self.assertRaises(RuntimeError):
                run.audit_cache()
            evidence = json.loads((Path(directory) / "report.json").read_text())["cache"]
            self.assertEqual(
                evidence["reason_counts"],
                {"missing_expected_key": 1, "oversized_derivative": 1},
            )
            self.assertEqual(evidence["actual_verified_derivatives"], 0)
            response.close.assert_called_once()
            response.release_conn.assert_called_once()

    def test_source_overlay_requires_exact_clean_commit_and_archives_tracked_sources(self):
        revision = "a" * 40
        binary = io.BytesIO()
        with zipfile.ZipFile(binary, "w") as archive:
            archive.writestr("src/workshop_render/main.py", b"test = True\n")
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "source"
            with patch.object(
                soak.subprocess,
                "check_output",
                side_effect=[revision.encode(), b"", binary.getvalue(), b"b" * 40],
            ):
                evidence = soak.prepare_source_overlay(Path(directory), revision, target)
            self.assertEqual(evidence["revision"], revision)
            self.assertEqual(evidence["files"], 1)
            self.assertEqual(evidence["sha256"], soak.source_fingerprint(target)["sha256"])
            self.assertTrue((target / "workshop_render/main.py").is_file())
            with (
                patch.object(soak.subprocess, "check_output", return_value=b"c" * 40),
                self.assertRaises(ValueError),
            ):
                soak.prepare_source_overlay(Path(directory), revision, target)

    def test_validation_log_extractor_never_returns_arbitrary_text(self):
        logs = "\n".join(
            [
                "INFO: render_validation action=frame cause=ValueError locations=glb.py:require:23,scene.py:compute:1",
                "INFO: render_validation action=frame cause=ValueError locations=https://private.example/token",
                "INFO: request private-secret",
                "INFO: render_validation action=unknown cause=ValueError locations=glb.py:require:23",
            ]
        )
        self.assertEqual(
            soak.validation_entries(logs),
            [
                {
                    "action": "frame",
                    "cause": "ValueError",
                    "locations": ["glb.py:require:23", "scene.py:compute:1"],
                }
            ],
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
