"""Pure tests: sender protocol and protected control plane; no Docker or geometry."""

import hashlib
import json
import tempfile
import unittest
from email import policy
from email.parser import BytesParser
from pathlib import Path
from unittest.mock import Mock

import v23_linux_sender as sender

SPEC = {
    "phase": "segment-2",
    "sequence": 559,
    "team": 3,
    "case": "dual_arm",
    "pod": 4,
    "action": "preview-six",
    "angle_z_deg": 17.0,
    "hip_rad": 0.0,
}
ASSETS = {
    "machine": b"glTF-synthetic",
    "arm": b"PK-arm",
    "gripper": b"PK-gripper",
    "dog": b"PK-dog",
}
PODS = [f"wk-long-{'a' * 12}-render-{i}" for i in range(1, 5)]


class SenderTest(unittest.TestCase):
    def test_direct_request_uses_exact_internal_destination_and_body_header(self):
        callback = Mock(
            return_value={
                "http": 200,
                "code": 0,
                "message": "OK",
                "wall_ms": 20,
                "renderedTriangles": 999,
                "originalTriangles": 1200,
                "approximate": True,
            }
        )
        result = sender.send_spec(SPEC, ASSETS, PODS, "test-token", request=callback)
        host, port, token, body, boundary, action = callback.call_args.args
        self.assertEqual(
            (host, port, token, action), (PODS[3], 8921, "test-token", "preview-six")
        )
        headers = callback.call_args.kwargs["extra_headers"]
        self.assertEqual(
            headers["X-Render-Diagnostic-Body-Sha256"], hashlib.sha256(body).hexdigest()
        )
        self.assertEqual(headers["X-Render-Diagnostic-Sequence"], "200559")
        parsed = BytesParser(policy=policy.default).parsebytes(
            f"Content-Type: multipart/form-data; boundary={boundary}\r\n\r\n".encode() + body
        )
        for file, name in zip(
            (p for p in parsed.iter_parts() if p.get_filename()),
            ("machine", "arm", "gripper"),
            strict=True,
        ):
            self.assertEqual(file.get_payload(decode=True), ASSETS[name])
            self.assertEqual(
                file["X-Render-Asset-Sha256"], hashlib.sha256(ASSETS[name]).hexdigest()
            )
        self.assertEqual(result["metadata"]["expected_body_bytes"], len(body))
        self.assertEqual(
            result["metadata"]["expected_part_sizes"],
            [len(ASSETS[x]) for x in ("machine", "arm", "gripper")],
        )
        self.assertEqual(result["render"]["http"], 200)
        self.assertNotIn("glTF-synthetic", json.dumps(result))
        self.assertNotIn("test-token", json.dumps(result))

    def test_control_verified_receipt_and_corruption_rejected_no_retry(self):
        render = {
            "spec": SPEC,
            "metadata": {"diagnostic_sequence": 200559},
            "render": {"http": 200, "code": 0},
        }
        body = sender.encoded(render)
        for changed in (False, True):
            with self.subTest(changed=changed):
                connection = Mock()
                conn = connection.return_value
                response = conn.getresponse.return_value
                response.status = 200
                response.read.return_value = (
                    body.replace(b"200559", b"200558", 1) if changed else body
                )
                response.getheader.return_value = hashlib.sha256(body).hexdigest()
                if changed:
                    with self.assertRaises(sender.ControlIntegrityError):
                        sender.control_call(12345, "test-control", SPEC, connection=connection)
                else:
                    self.assertEqual(
                        sender.control_call(12345, "test-control", SPEC, connection=connection),
                        render,
                    )
                connection.assert_called_once_with("127.0.0.1", 12345, timeout=120)
                conn.request.assert_called_once()
                request = conn.request.call_args.kwargs
                self.assertEqual(
                    request["headers"]["X-Control-Sha256"],
                    hashlib.sha256(request["body"]).hexdigest(),
                )
                conn.close.assert_called_once()

    def test_fixture_fingerprint_and_spec_bounds(self):
        expected = {
            name if name != "machine" else "synthetic_machine_base": {
                "bytes": len(raw),
                "sha256": hashlib.sha256(raw).hexdigest(),
            }
            for name, raw in ASSETS.items()
        }
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name, raw in ASSETS.items():
                (root / (name + ".bin")).write_bytes(raw)
            self.assertEqual(sender.load_assets(root, expected), (ASSETS, expected))
            (root / "arm.bin").write_bytes(b"PK-aRm")
            with self.assertRaisesRegex(ValueError, "fingerprint mismatch"):
                sender.load_assets(root, expected)
        for spec in (
            {**SPEC, "pod": 5},
            {**SPEC, "address": "foreign"},
            {**SPEC, "angle_z_deg": float("nan")},
            {**SPEC, "phase": "other"},
        ):
            with self.assertRaises(ValueError):
                sender.validate_spec(spec, 4)

    def test_render_timeout_is_preserved_not_silently_retried(self):
        callback = Mock(side_effect=TimeoutError())
        result = sender.send_spec(SPEC, ASSETS, PODS, "test-token", request=callback)
        self.assertEqual(result["render"]["error"], "TimeoutError")
        self.assertTrue(result["render"]["http_attempted"])
        callback.assert_called_once()


if __name__ == "__main__":
    unittest.main()
