"""Isolated Linux sibling sender for Render benchmark data plane (stdlib only)."""

import hashlib
import http.client
import json
import math
import os
import platform
import re
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from v23_sender_protocol import (
    CASES,
    diagnostic_sequence,
    integrity_headers,
    make_payload,
    request_render,
)

MAX_CONTROL_BYTES = 4096
MAX_CONTROL_RESPONSE = 16384
SPEC_KEYS = ("phase", "sequence", "team", "case", "pod", "action", "angle_z_deg", "hip_rad")


def encoded(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode(
        "utf-8"
    )


def validate_spec(spec, pod_count):
    if not isinstance(spec, dict) or set(spec) != set(SPEC_KEYS):
        raise ValueError("invalid control shape")
    if not isinstance(spec["phase"], str) or not re.fullmatch(
        r"warmup|segment-[1-9][0-9]*", spec["phase"]
    ):
        raise ValueError("invalid control phase")
    if (
        any(type(spec[k]) is not int for k in ("sequence", "team", "pod"))
        or not 0 <= spec["sequence"] < 100_000
        or not 1 <= spec["team"] <= 4
        or not 1 <= spec["pod"] <= pod_count
    ):
        raise ValueError("invalid control index")
    if spec["case"] not in CASES or spec["action"] not in ("frame", "preview-six"):
        raise ValueError("invalid control case")
    if (
        any(
            type(spec[k]) not in (int, float) or not math.isfinite(spec[k])
            for k in ("angle_z_deg", "hip_rad")
        )
        or abs(spec["angle_z_deg"]) > 360
        or not 0 <= spec["hip_rad"] <= 0.4
    ):
        raise ValueError("invalid control pose")
    diagnostic_sequence(spec)
    return spec


def load_assets(root, expected):
    names = ("machine", "arm", "dog", "gripper")
    assets = {name: (root / (name + ".bin")).read_bytes() for name in names}
    actual = {
        name if name != "machine" else "synthetic_machine_base": {
            "bytes": len(raw),
            "sha256": hashlib.sha256(raw).hexdigest(),
        }
        for name, raw in assets.items()
    }
    if actual != expected:
        raise ValueError("sender fixture fingerprint mismatch")
    return assets, actual


def send_spec(spec, assets, pod_names, render_token, *, request=request_render):
    spec = validate_spec(spec, len(pod_names))
    build_start = time.monotonic()
    body, boundary = make_payload(
        assets,
        spec["case"],
        spec["team"],
        spec["angle_z_deg"],
        spec["hip_rad"],
        spec["action"],
        integrity=True,
    )
    seq = diagnostic_sequence(spec)
    headers = integrity_headers(body, seq)
    # Exact immutable body is constructed, hashed and sent inside the Linux sibling.
    metadata = {
        "diagnostic_sequence": seq,
        "sender_body_build_ms": (time.monotonic() - build_start) * 1000,
        "expected_body_bytes": len(body),
        "expected_part_sizes": [
            len(assets[name]) for name in dict.fromkeys(CASES[spec["case"]])
        ],
    }
    metadata["sender_dispatch_monotonic_s"] = time.monotonic()
    try:
        result = request(
            pod_names[spec["pod"] - 1],
            8921,
            render_token,
            body,
            boundary,
            spec["action"],
            extra_headers=headers,
        )
    except TimeoutError:
        result = {"error": "TimeoutError"}
    except Exception:
        result = {"error": "SenderRenderRequestError"}
    result["http_attempted"] = True
    # Only fixed public classifications are needed; no image, model, headers or body is returned.
    message = result.get("message")
    allowed_messages = {
        "Render worker busy",
        "Asset transfer integrity check failed",
        "Unsupported model or scene",
        "Topology-preserving display reduction could not reach its safe budget",
    }
    result["message"] = message if message in allowed_messages else None
    result.pop("dimensionsMm", None)
    return {"spec": spec, "metadata": metadata, "render": result}


class ControlIntegrityError(RuntimeError):
    """The small authenticated orchestration payload or receipt was invalid."""


def control_call(port, control_token, spec, *, connection=http.client.HTTPConnection):
    raw = encoded({k: spec[k] for k in SPEC_KEYS})
    conn = connection("127.0.0.1", port, timeout=120)
    try:
        conn.request(
            "POST",
            "/send",
            body=raw,
            headers={
                "Authorization": "Bearer " + control_token,
                "Content-Type": "application/json",
                "X-Control-Sha256": hashlib.sha256(raw).hexdigest(),
            },
        )
        response = conn.getresponse()
        body = response.read(MAX_CONTROL_RESPONSE + 1)
        expected = response.getheader("X-Control-Sha256") or ""
        if len(body) > MAX_CONTROL_RESPONSE or not secrets.compare_digest(
            hashlib.sha256(body).hexdigest(), expected
        ):
            raise ControlIntegrityError("sender control receipt mismatch")
        if response.status != 200:
            raise ControlIntegrityError("sender control rejected request")
        result = json.loads(body)
        if encoded(result.get("spec")) != raw or result.get("metadata", {}).get(
            "diagnostic_sequence"
        ) != diagnostic_sequence(spec):
            raise ControlIntegrityError("sender control correlation mismatch")
        return result
    finally:
        conn.close()


def handler_factory(assets, fingerprints, pod_names, render_token, control_token):
    slots = threading.BoundedSemaphore(12)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            # No client request/path, headers, or digest logging.
            return

        def reply(self, status, value):
            raw = encoded(value)
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("X-Control-Sha256", hashlib.sha256(raw).hexdigest())
            self.end_headers()
            self.wfile.write(raw)

        def authorized(self):
            value = self.headers.get("Authorization", "")
            return value.isascii() and secrets.compare_digest(value, "Bearer " + control_token)

        def do_GET(self):
            if self.path != "/health" or not self.authorized():
                self.reply(404, {"ok": False})
                return
            self.reply(200, {"ok": True, "os": platform.system(), "samples": fingerprints})

        def do_POST(self):
            if self.path != "/send" or not self.authorized():
                self.reply(404, {"ok": False})
                return
            length = self.headers.get("Content-Length", "")
            if (
                not length.isascii()
                or not length.isdigit()
                or len(length) > 4
                or not 0 < int(length) <= MAX_CONTROL_BYTES
                or self.headers.get("Transfer-Encoding")
            ):
                self.reply(400, {"ok": False})
                return
            if not slots.acquire(blocking=False):
                self.reply(503, {"ok": False})
                return
            try:
                self.connection.settimeout(120)
                raw = self.rfile.read(int(length))
                if len(raw) != int(length) or not secrets.compare_digest(
                    hashlib.sha256(raw).hexdigest(), self.headers.get("X-Control-Sha256", "")
                ):
                    self.reply(400, {"ok": False})
                    return
                spec = json.loads(raw)
                result = send_spec(spec, assets, pod_names, render_token)
                self.reply(200, result)
            except Exception:
                self.reply(502, {"ok": False})
            finally:
                slots.release()

    return Handler


def main():
    root = Path("/benchmark-sender")
    manifest = json.loads((root / "manifest.json").read_bytes())
    assets, fingerprints = load_assets(root, manifest["samples"])
    pods = manifest["pod_names"]
    if len(pods) != 4 or any(
        not re.fullmatch(r"wk-long-[0-9a-f]{12}-render-[1-4]", name) for name in pods
    ):
        raise ValueError("invalid private render destinations")
    handler = handler_factory(
        assets,
        fingerprints,
        pods,
        os.environ["WORKER_TOKEN"],
        os.environ["SENDER_CONTROL_TOKEN"],
    )
    server = ThreadingHTTPServer(("0.0.0.0", 9921), handler)
    server.daemon_threads = True
    server.serve_forever()


if __name__ == "__main__":
    main()
