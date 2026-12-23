"""Local, disposable 30m/4h mixed-vendor Render soak. See docs/v23-long-soak.md."""

import argparse
import collections
import concurrent.futures
import datetime as dt
import functools
import hashlib
import hmac
import io
import json
import math
import os
import platform
import random
import re
import secrets
import shutil
import signal
import ssl
import statistics
import struct
import subprocess
import tempfile
import threading
import time
import zipfile
from pathlib import Path
from uuid import UUID

import boto3
from minio import Minio
from urllib3 import PoolManager
from v23_four_pod_capacity import fixture, health
from v23_lod_capacity import req
from v23_mixed_shared_cache import CASE_CAPS, MINIO_IMAGE, PREFIX, VERSION, restricted_denials
from v23_mixed_vendor_soak import SAMPLES

IMAGE = "workshop-render:v23-mixed-opt-local"
LABEL = "org.workshop.benchmark.run"
TEAM_COUNT = 75
ACTIVE_TEAMS = 4
CASES = {
    "fab_arm": ("machine", "arm", "gripper"),
    "fab_dog": ("machine", "dog"),
    "dual_arm": ("machine", "arm", "arm", "gripper"),
}
BASE_SCOPE = 0x11111111111141118111111111111111
CLIENT_LIMIT = 12


def docker(*args, timeout=90):
    result = subprocess.run(
        ["docker", *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )
    if result.returncode:
        # No command arguments or credentials in diagnostics.
        raise RuntimeError(f"Docker {args[0]} failed ({result.returncode})")
    return result.stdout.strip()


def source_fingerprint(root):
    """Hash every archived source file including its relative name, never export source bytes."""
    digest = hashlib.sha256()
    files = sorted(
        (p for p in root.rglob("*") if p.is_file()),
        key=lambda p: p.relative_to(root).as_posix(),
    )
    for path in files:
        digest.update(path.relative_to(root).as_posix().encode("utf-8") + b"\x00")
        digest.update(hashlib.sha256(path.read_bytes()).digest())
    return {"files": len(files), "sha256": digest.hexdigest()}


def prepare_source_overlay(checkout, revision, target):
    """Export tracked source from the exact immutable commit, not working-tree pyc files."""
    if not re.fullmatch(r"[0-9a-f]{40}", revision):
        raise ValueError("source revision must be a full Git commit SHA")

    def git(*args):
        return subprocess.check_output(["git", "-C", str(checkout), *args], timeout=30)

    if (
        git("rev-parse", "HEAD").decode("ascii").strip() != revision
        or git("status", "--porcelain", "--", "src").strip()
    ):
        raise ValueError("source checkout must match the clean requested revision")
    archive = git("archive", "--format=zip", revision, "src")
    target.mkdir()
    with zipfile.ZipFile(io.BytesIO(archive)) as z:
        for info in z.infolist():
            relative = Path(info.filename)
            if relative.is_absolute() or ".." in relative.parts or relative.parts[0] != "src":
                raise ValueError("unexpected source archive path")
            if not info.is_dir():
                output = target.joinpath(*relative.parts[1:])
                output.parent.mkdir(parents=True, exist_ok=True)
                output.write_bytes(z.read(info))
    fingerprint = source_fingerprint(target)
    if not fingerprint["files"]:
        raise ValueError("empty source archive")
    return {
        "revision": revision,
        "git_tree": git("rev-parse", revision + ":src").decode("ascii").strip(),
        **fingerprint,
    }


_SOURCE_CHECK = """import hashlib,json,pathlib
root=pathlib.Path('/app/src'); d=hashlib.sha256()
files=sorted((p for p in root.rglob('*') if p.is_file()),key=lambda p:p.relative_to(root).as_posix())
for p in files:
 d.update(p.relative_to(root).as_posix().encode('utf-8')+bytes([0])); d.update(hashlib.sha256(p.read_bytes()).digest())
print(json.dumps({'files':len(files),'sha256':d.hexdigest()}))"""


def validation_entries(text):
    # Code-owned identifiers only; omit access lines, arbitrary response text and raw stderr.
    pattern = re.compile(
        r"render_validation action=(frame|preview-six|inspect|resize|export|demo|urdf|rig) cause=([A-Za-z_][A-Za-z0-9_]*) locations=([A-Za-z0-9_.,:<>-]*)$"
    )
    rows = []
    for line in text.splitlines():
        match = pattern.search(line)
        if match:
            action, cause, locations = match.groups()
            frames = locations.split(",") if locations else []
            if all(
                re.fullmatch(r"[A-Za-z0-9_.-]+\.py:[A-Za-z0-9_<>.]+:[0-9]+", frame)
                for frame in frames
            ):
                rows.append({"action": action, "cause": cause, "locations": frames})
    return rows


def atomic_json(path, value):
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(value, indent=2) + "\n", encoding="utf8")
    os.replace(tmp, path)


def duration_seconds(value):
    match = re.fullmatch(r"([1-9][0-9]*)([smh])", value)
    if not match:
        raise argparse.ArgumentTypeError("duration must be like 30m or 4h")
    sec = int(match[1]) * {"s": 1, "m": 60, "h": 3600}[match[2]]
    if not 3 <= sec <= 14400:
        raise argparse.ArgumentTypeError("duration must be 3s through 4h")
    return sec


def segments(seconds, rates):
    if not rates or seconds < len(rates):
        raise ValueError("duration too short for rates")
    size, remainder = divmod(seconds, len(rates))
    return [
        {
            "index": i + 1,
            "seconds": size + (i < remainder),
            "rps": rate,
            "scheduled_requests": int(rate * (size + (i < remainder))),
        }
        for i, rate in enumerate(rates)
    ]


def cohort(elapsed, mode, cohort_seconds, count=ACTIVE_TEAMS):
    start = int(elapsed // cohort_seconds) * count if mode == "cold" else 0
    return tuple((start + i) % TEAM_COUNT + 1 for i in range(count))


def scope_for(team):
    return str(UUID(int=BASE_SCOPE + team - 1))


def tagged_glb(raw, team):
    """Different source hash, same geometry: change only synthetic JSON extras."""
    magic, version, total = struct.unpack_from("<4sII", raw)
    length, typ = struct.unpack_from("<I4s", raw, 12)
    if magic != b"glTF" or version != 2 or total != len(raw) or typ != b"JSON":
        raise ValueError("unexpected synthetic GLB layout")
    obj = json.loads(raw[20 : 20 + length])
    obj["extras"] = {"benchmark_team_source": team}
    js = json.dumps(obj, separators=(",", ":")).encode()
    js += b" " * (-len(js) % 4)
    body = struct.pack("<I4s", len(js), b"JSON") + js + raw[20 + length :]
    return struct.pack("<4sII", b"glTF", 2, 12 + len(body)) + body


def cache_key(signing, team, source_sha, cap):
    claim = (
        VERSION.encode()
        + b"\x00"
        + UUID(scope_for(team)).bytes
        + bytes.fromhex(source_sha)
        + cap.to_bytes(4, "big")
    )
    return PREFIX + hmac.new(signing, claim, hashlib.sha256).hexdigest() + ".glb"


def make_payload(assets, case, team, angle, hip, action):
    aliases = CASES[case]
    names = tuple(dict.fromkeys(aliases))
    boundary = "wk" + secrets.token_hex(12)
    opts = {
        "nodes": [
            {
                "id": f"m{i}",
                "asset": name,
                "position": [i * 1600, 0, 0],
                "rotation": [0, 0, angle],
                **({"joints": {"FR_hip_joint": hip}} if name == "dog" else {}),
            }
            for i, name in enumerate(aliases)
        ],
        "rigs": [name for name in names if name != "machine"],
        "interactionProxy": True,
        "cacheScope": scope_for(team),
    }
    if action == "frame":
        opts["view"] = "iso"
    parts = [
        f'--{boundary}\r\nContent-Disposition: form-data; name="options"\r\n\r\n'.encode()
        + json.dumps(opts).encode()
    ]
    for name in names:
        ext, mime = (
            ("glb", "model/gltf-binary") if name == "machine" else ("zip", "application/zip")
        )
        parts.append(
            f'\r\n--{boundary}\r\nContent-Disposition: form-data; name="{name}"; filename="{name}.{ext}"\r\nContent-Type: {mime}\r\n\r\n'.encode()
            + assets[name]
        )
    parts.append(f"\r\n--{boundary}--\r\n".encode())
    return b"".join(parts), boundary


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


def request_summary(rows, elapsed):
    good = [
        r for r in rows if r.get("http") == 200 and r.get("code") == 0 and not r.get("error")
    ]
    counts = collections.Counter(
        f"{r['http']}:{r.get('code')}"
        if "http" in r and not r.get("error")
        else r.get("error", "unknown")
        for r in rows
    )
    return {
        "counts": dict(counts),
        "attempted_arrivals": len(rows),
        "actual_http_requests": sum(bool(r.get("http_attempted")) for r in rows),
        "successful": len(good),
        "completed_success_rps": len(good) / max(elapsed, 0.001),
        "server_503": sum(r.get("http") == 503 for r in rows),
        "timeouts": sum(r.get("error") in ("TimeoutError", "SocketTimeout") for r in rows),
        "client_drops": counts["ClientBackpressure"] + counts["SchedulerMissed"],
        "success_http_ms": percentiles([r["wall_ms"] for r in good]),
        "success_end_to_end_ms": percentiles([r["arrival_to_finish_ms"] for r in good]),
        "all_http_ms": percentiles([r["wall_ms"] for r in rows if "http" in r]),
        "teams": sorted({r["team"] for r in rows}),
    }


class Jsonl:
    def __init__(self, path):
        self.stream = path.open("x", encoding="utf8")
        self.lock = threading.Lock()

    def write(self, row):
        with self.lock:
            self.stream.write(json.dumps(row, separators=(",", ":")) + "\n")
            self.stream.flush()

    def close(self):
        self.stream.close()


def list_owned(run_id):
    label = f"label={LABEL}={run_id}"
    return {
        "containers": docker("ps", "--no-trunc", "-aq", "--filter", label).splitlines(),
        "networks": docker("network", "ls", "--no-trunc", "-q", "--filter", label).splitlines(),
        "volumes": docker("volume", "ls", "-q", "--filter", label).splitlines(),
    }


def state(ident):
    value = docker(
        "inspect", ident, "--format", "{{json .State}} {{.RestartCount}}", timeout=12
    )
    body, restarts = value.rsplit(" ", 1)
    status = json.loads(body)
    return {
        **{
            k: status.get(k)
            for k in (
                "Running",
                "OOMKilled",
                "ExitCode",
                "Status",
                "StartedAt",
                "FinishedAt",
                "Pid",
            )
        },
        "RestartCount": int(restarts),
    }


def cleanup(manifest_path):
    """Recover after a crash using exact run label+name; refuse foreign resources."""
    manifest = json.loads(manifest_path.read_text(encoding="utf8"))
    run_id = manifest["run_id"]
    if not re.fullmatch(r"[0-9a-f]{12}", run_id):
        raise ValueError("invalid run ID")
    prefix = "wk-long-" + run_id
    evidence = {
        "run_id": run_id,
        "removed": [],
        "errors": [],
        "remaining": None,
        "private_temp_removed": False,
    }
    owned = list_owned(run_id)
    for kind in ("containers", "networks", "volumes"):
        singular = {"containers": "container", "networks": "network", "volumes": "volume"}[kind]
        for ident in owned[kind]:
            try:
                # Query only ownership metadata; full inspect JSON can contain ephemeral secrets.
                label_expr = ".Config.Labels" if kind == "containers" else ".Labels"
                fmt = "{{.Name}} {{index " + label_expr + ' "' + LABEL + '"}}'
                name, owner = docker(
                    singular, "inspect", ident, "--format", fmt, timeout=20
                ).split()
                name = name.lstrip("/")
                if (
                    not (
                        name.startswith(prefix + "-") or (kind == "networks" and name == prefix)
                    )
                    or owner != run_id
                ):
                    raise RuntimeError("ownership mismatch")
                row = {"kind": singular, "id": ident, "name": name}
                if kind == "containers":
                    row["state"] = state(ident)
                    docker("rm", "-f", "-v", ident)
                else:
                    docker(singular, "rm", ident)
                evidence["removed"].append(row)
            except Exception as exc:
                evidence["errors"].append(
                    {"kind": singular, "id": ident, "error": type(exc).__name__}
                )
    evidence["remaining"] = list_owned(run_id)
    # Exact resolved temporary target + run-specific marker before recursive deletion.
    target = Path(manifest["private_temp"]).resolve()
    if not any(evidence["remaining"].values()):
        if not target.exists():
            evidence["private_temp_removed"] = True
        elif (
            target.parent == Path(tempfile.gettempdir()).resolve()
            and target.name.startswith(prefix + "-")
            and (target / ".owned-run").is_file()
            and (target / ".owned-run").read_text(encoding="ascii") == run_id
        ):
            shutil.rmtree(target)
            evidence["private_temp_removed"] = not target.exists()
        else:
            evidence["errors"].append({"kind": "private_temp", "error": "ownership mismatch"})
    # Preserve original evidence and hashes on subsequent idempotent recovery.
    destination = manifest_path.parent / "cleanup.json"
    if destination.exists():
        destination = manifest_path.parent / f"cleanup-recovery-{secrets.token_hex(4)}.json"
    evidence["evidence_file"] = destination.name
    atomic_json(destination, evidence)
    return evidence


def resource_delta(before, after):
    result = []
    for a, b in zip(before, after):
        row = {"pod": b["pod"], "state_before": a.get("state"), "state_after": b.get("state")}
        if "cpu" not in a or "cpu" not in b:
            row["telemetry_unavailable"] = True
        else:
            row.update(
                {
                    "cpu_core_s": (b["cpu"]["usage_usec"] - a["cpu"]["usage_usec"]) / 1e6,
                    "cpu_throttled_s": (
                        b["cpu"].get("throttled_usec", 0) - a["cpu"].get("throttled_usec", 0)
                    )
                    / 1e6,
                    "cpu_throttled_periods": b["cpu"].get("nr_throttled", 0)
                    - a["cpu"].get("nr_throttled", 0),
                    "memory_peak_mib_cumulative": b["memory_peak_bytes"] / 2**20,
                    "rss_hwm_mib_cumulative": b["rss_hwm_kib"] / 1024,
                    "memory_oom_delta": b["memory_events"].get("oom", 0)
                    - a["memory_events"].get("oom", 0),
                    "memory_oom_kill_delta": b["memory_events"].get("oom_kill", 0)
                    - a["memory_events"].get("oom_kill", 0),
                }
            )
        first, last = a.get("state") or {}, b.get("state") or {}
        row["restart_or_oom"] = (
            not last.get("Running")
            or bool(last.get("OOMKilled"))
            or first.get("RestartCount") != last.get("RestartCount")
            or first.get("StartedAt") != last.get("StartedAt")
            or row.get("memory_oom_delta", 0) > 0
            or row.get("memory_oom_kill_delta", 0) > 0
        )
        result.append(row)
    return result


def plan(args):
    return {
        "mode": args.mode,
        "shared_cache": args.cache,
        "total_scheduled_seconds": args.duration,
        "segments": segments(args.duration, args.rates),
        "pods": args.pods,
        "cpu_limit_per_pod": 1,
        "memory_limit_mib_per_pod": 2048,
        "server_inflight_per_pod": 1,
        "bounded_client_inflight": CLIENT_LIMIT,
        "roster_assumption": TEAM_COUNT,
        "active_teams": args.active_teams,
        "cohort_seconds": args.cohort_seconds if args.mode == "cold" else None,
        "pose_seed": args.seed,
        "periodic_sample_seconds": args.sample_interval,
        "source_policy": "same synthetic geometry, per-team distinct GLB bytes"
        if args.mode == "cold"
        else "shared original synthetic GLB, independent scope keys",
        "smoke": args.smoke,
        "six_view_every_n": 10,
        "notes": "Cold=no prewarm, rotate cohorts; later requests may hit cache. Warm=four fixed prewarmed teams, not 75 simultaneous.",
    }


class Run:
    def __init__(self, args):
        self.args = args
        self.out = args.output.resolve()
        self.out.mkdir(parents=True, exist_ok=False)
        self.run_id = secrets.token_hex(6)
        self.prefix = "wk-long-" + self.run_id
        self.tag = LABEL + "=" + self.run_id
        self.secret_dir = Path(tempfile.mkdtemp(prefix=self.prefix + "-")).resolve()
        (self.secret_dir / ".owned-run").write_text(self.run_id, encoding="ascii")
        self.manifest_path = self.out / "manifest.json"
        self.manifest = {
            "run_id": self.run_id,
            "private_temp": str(self.secret_dir),
            "containers": [],
            "network": None,
            "volume": None,
        }
        self.persist()
        self.stop = threading.Event()
        self.monitor_stop = threading.Event()
        self.metric_lock = threading.Lock()
        self.touched_lock = threading.Lock()
        self.request_log = Jsonl(self.out / "requests.jsonl")
        self.metrics_log = Jsonl(self.out / "telemetry.jsonl")
        self.mon_origin = time.monotonic()
        self.pods = []
        self.admin = self.bounded = None
        self.signing = self.bucket = self.envfile = self.ca = None
        self.cache_snapshot_rows = []
        self.touched = set()
        self.allowed_keys = set()
        self.monitor = None
        self.warm_rows = []
        self.telemetry_bad = False
        self.report = {
            "plan": plan(args),
            "run_id": self.run_id,
            "environment": {"os": platform.platform(), "host_logical_cpus": os.cpu_count()},
            "segments": [],
            "warmup": None,
            "cache": {},
            "failure": None,
            "cleanup": None,
        }
        self.phase = "init"

    def persist(self):
        atomic_json(self.manifest_path, self.manifest)

    def update(self):
        atomic_json(self.out / "report.json", self.report)

    def new_container(self, name, role, *params):
        ident = docker(
            "run", "-d", "--name", name, "--label", self.tag, "--restart", "no", *params
        )
        self.manifest["containers"].append({"id": ident, "name": name, "role": role})
        self.persist()
        return ident

    def setup_cache(self):
        self.phase = "tls-sts-cache"
        cert_dir = self.secret_dir / "certs"
        cert_dir.mkdir()
        self.ca = cert_dir / "public.crt"
        name = self.prefix + "-minio"
        # Label transient certificate helper for exact-owner crash cleanup.
        docker(
            "run",
            "--rm",
            "--name",
            self.prefix + "-cert",
            "--label",
            self.tag,
            "--user",
            "0:0",
            "--network",
            "none",
            "-v",
            str(cert_dir) + ":/certs",
            "--entrypoint",
            "openssl",
            self.image,
            "req",
            "-x509",
            "-newkey",
            "rsa:2048",
            "-nodes",
            "-keyout",
            "/certs/private.key",
            "-out",
            "/certs/public.crt",
            "-days",
            "1",
            "-subj",
            "/CN=" + name,
            "-addext",
            f"subjectAltName=DNS:{name},IP:127.0.0.1",
        )
        self.bucket = "workshop-render-proxy-" + self.run_id
        access, password = "localcache" + self.run_id, secrets.token_hex(24)
        self.signing = secrets.token_bytes(32)
        volume_name = self.prefix + "-data"
        docker("volume", "create", "--label", self.tag, volume_name)
        self.manifest["volume"] = volume_name
        self.persist()
        ident = self.new_container(
            name,
            "minio",
            "--network",
            self.network,
            "-v",
            str(cert_dir) + ":/certs:ro",
            "-v",
            volume_name + ":/data",
            "-p",
            "127.0.0.1::9000",
            "-e",
            "MINIO_ROOT_USER=" + access,
            "-e",
            "MINIO_ROOT_PASSWORD=" + password,
            self.minio_image,
            "--certs-dir",
            "/certs",
            "server",
            "/data",
        )
        port = int(docker("port", ident, "9000/tcp").rsplit(":", 1)[-1])
        endpoint = f"127.0.0.1:{port}"

        def pool():
            return PoolManager(ssl_context=ssl.create_default_context(cafile=str(self.ca)))

        self.admin = Minio(
            endpoint,
            access_key=access,
            secret_key=password,
            secure=True,
            region="us-east-1",
            http_client=pool(),
        )
        deadline = time.monotonic() + 40
        while time.monotonic() < deadline:
            try:
                self.admin.make_bucket(self.bucket)
                break
            except Exception:
                if self.stop.wait(0.5):
                    raise RuntimeError("stopped before cache ready")
        else:
            raise RuntimeError("TLS MinIO not ready")
        self.admin.put_object(
            self.bucket, "original-only.glb", io.BytesIO(b"synthetic sentinel"), 18
        )
        policy = {
            "Version": "2012-10-17",
            "Statement": [
                {
                    "Effect": "Allow",
                    "Action": ["s3:GetObject", "s3:PutObject"],
                    "Resource": [f"arn:aws:s3:::{self.bucket}/{PREFIX}*"],
                }
            ],
        }
        sts = boto3.client(
            "sts",
            endpoint_url="https://" + endpoint,
            region_name="us-east-1",
            aws_access_key_id=access,
            aws_secret_access_key=password,
            verify=str(self.ca),
        )
        # Prior 900s short-benchmark token is insufficient for 30min or 4h.
        # Reserve for prewarm, drain and post-run full object verification.
        # Short smoke also requests the planned 4h+1h lifetime, without running heavy load.
        lifetime = (4 * 3600 if self.args.smoke else self.args.duration) + 3600
        cred = sts.assume_role(
            RoleArn="arn:aws:iam::123456789012:role/test",
            RoleSessionName="long-soak-test",
            DurationSeconds=lifetime,
            Policy=json.dumps(policy),
        )["Credentials"]
        remaining = (cred["Expiration"] - dt.datetime.now(dt.timezone.utc)).total_seconds()
        if remaining < (4 * 3600 if self.args.smoke else self.args.duration) + 900:
            raise RuntimeError("STS lifetime insufficient for planned soak")
        self.bounded = Minio(
            endpoint,
            access_key=cred["AccessKeyId"],
            secret_key=cred["SecretAccessKey"],
            session_token=cred["SessionToken"],
            secure=True,
            region="us-east-1",
            http_client=pool(),
        )
        self.report["cache"].update(
            {
                "tls": True,
                "sts_prefix_only": True,
                "sts_requested_seconds": lifetime,
                "sts_remaining_seconds_at_setup": int(remaining),
                "restricted_denials": restricted_denials(self.bounded, self.bucket),
            }
        )
        self.envfile = self.secret_dir / "cache.env"
        env = {
            "RENDER_PROXY_CACHE_ENABLED": "1",
            "RENDER_PROXY_CACHE_ENDPOINT": name + ":9000",
            "RENDER_PROXY_CACHE_BUCKET": self.bucket,
            "RENDER_PROXY_CACHE_ACCESS_KEY": cred["AccessKeyId"],
            "RENDER_PROXY_CACHE_SECRET_KEY": cred["SecretAccessKey"],
            "RENDER_PROXY_CACHE_SESSION_TOKEN": cred["SessionToken"],
            "RENDER_PROXY_CACHE_HMAC_HEX": self.signing.hex(),
            "RENDER_PROXY_CACHE_CA_FILE": "/cache-ca.pem",
        }
        self.envfile.write_text(
            "\n".join(f"{k}={v}" for k, v in env.items()) + "\n", encoding="ascii"
        )
        if self.cache_snapshot("empty")["objects"] != 0:
            raise RuntimeError("cache is not freshly empty")

    def cache_snapshot(self, label):
        if self.admin is None:
            return {"label": label, "objects": 0, "bytes": 0, "disabled": True}
        objects = list(self.admin.list_objects(self.bucket, prefix=PREFIX, recursive=True))
        row = {"label": label, "objects": len(objects), "bytes": sum(x.size for x in objects)}
        self.cache_snapshot_rows.append(row)
        return row

    def setup(self):
        self.phase = "preflight"
        self.image = docker("image", "inspect", self.args.image, "--format", "{{.Id}}")
        self.report["image"] = self.image  # exact existing local digest, not mutable tag pull
        self.minio_image = (
            docker("image", "inspect", MINIO_IMAGE, "--format", "{{.Id}}")
            if self.args.cache
            else None
        )
        self.report["minio_image"] = self.minio_image
        self.base = fixture(19 if self.args.smoke else 707)
        self.machine_faces = 2 * (19 if self.args.smoke else 707) ** 2
        self.rigs = {
            name: (self.args.fixtures / filename).read_bytes()
            for name, (filename, _) in SAMPLES.items()
            if name != "humanoid"
        }
        self.report["samples"] = {
            name: {"bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}
            for name, data in {"synthetic_machine_base": self.base, **self.rigs}.items()
        }
        self.token = secrets.token_hex(24)
        self.network = docker("network", "create", "--label", self.tag, self.prefix)
        self.manifest["network"] = self.network
        self.persist()
        if self.args.cache:
            self.setup_cache()
        self.phase = "render-start"
        source = None
        log_config = None
        if getattr(self.args, "source_checkout", None):
            source = self.secret_dir / "render-source"
            self.report["source_overlay"] = prepare_source_overlay(
                self.args.source_checkout, self.args.source_revision, source
            )
            self.report["source_overlay"].update(
                {
                    "read_only_verified_pods": [],
                    "logging": "production logger INFO, no compute instrumentation",
                }
            )
            log_config = self.secret_dir / "render-log-config.json"
            # Preserve Uvicorn's standard config and enable only the production validation logger.
            config = {
                "version": 1,
                "disable_existing_loggers": False,
                "formatters": {
                    "default": {
                        "()": "uvicorn.logging.DefaultFormatter",
                        "fmt": "%(levelprefix)s %(message)s",
                        "use_colors": None,
                    },
                    "access": {
                        "()": "uvicorn.logging.AccessFormatter",
                        "fmt": '%(levelprefix)s %(client_addr)s - "%(request_line)s" %(status_code)s',
                    },
                },
                "handlers": {
                    "default": {
                        "formatter": "default",
                        "class": "logging.StreamHandler",
                        "stream": "ext://sys.stderr",
                    },
                    "access": {
                        "formatter": "access",
                        "class": "logging.StreamHandler",
                        "stream": "ext://sys.stdout",
                    },
                },
                "loggers": {
                    "uvicorn": {"handlers": ["default"], "level": "INFO", "propagate": False},
                    "uvicorn.error": {"level": "INFO"},
                    "uvicorn.access": {
                        "handlers": ["access"],
                        "level": "INFO",
                        "propagate": False,
                    },
                    "workshop_render.http": {
                        "handlers": ["default"],
                        "level": "INFO",
                        "propagate": False,
                    },
                },
            }
            atomic_json(log_config, config)
        for i in range(self.args.pods):
            extra = (
                ["--env-file", str(self.envfile), "-v", str(self.ca) + ":/cache-ca.pem:ro"]
                if self.args.cache
                else ["-e", "RENDER_PROXY_CACHE_ENABLED=0"]
            )
            args_after_image = []
            if source is not None:
                extra.extend(
                    [
                        "-v",
                        str(source) + ":/app/src:ro",
                        "-v",
                        str(log_config) + ":/benchmark-log-config.json:ro",
                    ]
                )
                args_after_image = [
                    "python",
                    "-m",
                    "uvicorn",
                    "workshop_render.main:app",
                    "--host",
                    "0.0.0.0",
                    "--port",
                    "8921",
                    "--log-config",
                    "/benchmark-log-config.json",
                ]
            name = f"{self.prefix}-render-{i + 1}"
            ident = self.new_container(
                name,
                "render",
                "--network",
                self.network,
                "--cpus=1",
                "--memory=2048m",
                "--memory-swap=2048m",
                "-p",
                "127.0.0.1::8921",
                "-e",
                "WORKER_TOKEN=" + self.token,
                "-e",
                "WORKER_MAX_INFLIGHT=1",
                "-e",
                "OPENBLAS_NUM_THREADS=1",
                *extra,
                self.image,
                *args_after_image,
            )
            port = int(docker("port", ident, "8921/tcp").rsplit(":", 1)[-1])
            self.pods.append({"index": i + 1, "id": ident, "name": name, "port": port})
            if source is not None:
                mount = json.loads(docker("inspect", ident, "--format", "{{json .Mounts}}"))
                if (
                    sum(
                        m["Destination"] == "/app/src"
                        and m["RW"] is False
                        and m["Type"] == "bind"
                        for m in mount
                    )
                    != 1
                ):
                    raise RuntimeError("source mount is not read-only")
                fingerprint = json.loads(docker("exec", ident, "python", "-c", _SOURCE_CHECK))
                expected = self.report["source_overlay"]
                if fingerprint != {key: expected[key] for key in ("files", "sha256")}:
                    raise RuntimeError("mounted source fingerprint mismatch")
                expected["read_only_verified_pods"].append(i + 1)
                self.update()
        deadline = time.monotonic() + 90
        while time.monotonic() < deadline:
            if all((health(p["port"]) or {}).get("ready") for p in self.pods):
                break
            if self.stop.wait(0.5):
                raise RuntimeError("stopped before Render ready")
        else:
            raise RuntimeError("Render not ready")
        self.report["cache"]["enabled"] = self.args.cache
        self.update()

    @functools.lru_cache(maxsize=8)
    def machine(self, team):
        # Host retains at most eight tagged GLBs, rather than all 75.
        raw = tagged_glb(self.base, team) if self.args.mode == "cold" else self.base
        return raw, hashlib.sha256(raw).hexdigest()

    def expected_faces(self, case):
        return self.machine_faces + sum(SAMPLES[n][1] for n in CASES[case] if n != "machine")

    def send(self, spec, origin, target):
        start = time.monotonic()
        row = {**spec, "start_s": start - origin, "schedule_lag_ms": (start - target) * 1000}
        try:
            raw, digest = self.machine(spec["team"])
            row["source_sha256"] = digest
            if self.expected_faces(spec["case"]) > 1_000_000:
                with self.touched_lock:
                    self.allowed_keys.add((spec["team"], spec["case"], digest))
            body, boundary = make_payload(
                {"machine": raw, **self.rigs},
                spec["case"],
                spec["team"],
                spec["angle_z_deg"],
                spec["hip_rad"],
                spec["action"],
            )
            row["http_attempted"] = True
            row.update(
                req(
                    self.pods[spec["pod"] - 1]["port"],
                    self.token,
                    body,
                    boundary,
                    spec["action"],
                )
            )
            if row.get("http") == 200 and row.get("code") == 0:
                expected = self.expected_faces(spec["case"])
                if (
                    row.get("originalTriangles") != expected
                    or not 0 < row.get("renderedTriangles", 0) <= 1_000_000
                    or (expected > 1_000_000 and not row.get("approximate"))
                ):
                    row["error"] = "InvalidGeometryEvidence"
                elif expected > 1_000_000:
                    with self.touched_lock:
                        self.touched.add((spec["team"], spec["case"], digest))
        except Exception as exc:
            row["error"] = type(exc).__name__
        row["arrival_to_finish_ms"] = (time.monotonic() - target) * 1000
        return row

    def sample(self, label):
        with self.metric_lock:
            rows = []
            for pod in self.pods:
                row = {
                    "label": label,
                    "pod": pod["index"],
                    "container": pod["id"],
                    "elapsed_s": time.monotonic() - self.mon_origin,
                    "utc": dt.datetime.now(dt.timezone.utc).isoformat(),
                }
                try:
                    row["state"] = state(pod["id"])
                    if (
                        not row["state"]["Running"]
                        or row["state"]["OOMKilled"]
                        or row["state"]["RestartCount"]
                    ):
                        self.telemetry_bad = True
                    if row["state"]["Running"]:
                        raw = docker(
                            "exec",
                            pod["id"],
                            "sh",
                            "-c",
                            "echo CPU; cat /sys/fs/cgroup/cpu.stat; echo MEM; "
                            "cat /sys/fs/cgroup/memory.current /sys/fs/cgroup/memory.peak; "
                            "echo EVENTS; cat /sys/fs/cgroup/memory.events; echo RSS; "
                            "grep VmHWM /proc/1/status",
                            timeout=12,
                        ).splitlines()
                        c, m, e, rss = [raw.index(v) for v in ("CPU", "MEM", "EVENTS", "RSS")]
                        row["cpu"] = dict(
                            (r.split()[0], int(r.split()[1])) for r in raw[c + 1 : m]
                        )
                        row["memory_current_bytes"], row["memory_peak_bytes"] = map(
                            int, raw[m + 1 : e]
                        )
                        row["memory_events"] = dict(
                            (r.split()[0], int(r.split()[1])) for r in raw[e + 1 : rss]
                        )
                        row["rss_hwm_kib"] = int(raw[rss + 1].split()[1])
                        if row["memory_events"].get("oom", 0) or row["memory_events"].get(
                            "oom_kill", 0
                        ):
                            self.telemetry_bad = True
                except Exception as exc:
                    row["telemetry_error"] = type(exc).__name__
                    self.telemetry_bad = True
                self.metrics_log.write(row)
                rows.append(row)
            return rows

    def sample_loop(self):
        while not self.monitor_stop.wait(self.args.sample_interval):
            self.sample("periodic")

    def warmup(self):
        self.phase = "warmup"
        if self.args.mode != "warm":
            self.report["warmup"] = {
                "performed": False,
                "reason": "fresh pods and empty bucket",
            }
            return
        start = time.monotonic()
        index = 0
        for team in range(1, self.args.active_teams + 1):
            for case in CASES:
                if self.stop.is_set() or (self.out / "STOP").exists():
                    self.stop.set()
                    raise RuntimeError("stopped during warmup")
                spec = {
                    "phase": "warmup",
                    "sequence": index,
                    "team": team,
                    "case": case,
                    "pod": index % self.args.pods + 1,
                    "action": "frame",
                    "angle_z_deg": 0.0,
                    "hip_rad": 0.0,
                }
                row = self.send(spec, start, time.monotonic())
                self.request_log.write(row)
                self.warm_rows.append(row)
                if row.get("http") != 200 or row.get("code") != 0 or row.get("error"):
                    raise RuntimeError("warmup request failed")
                index += 1
        expected = self.args.active_teams * len(CASES)
        deadline = time.monotonic() + 15
        while self.cache_snapshot("warmup-check")["objects"] < expected:
            if time.monotonic() >= deadline or self.stop.wait(0.3):
                raise RuntimeError("warmup persisted cache incomplete")
        self.report["warmup"] = {
            "performed": True,
            "elapsed_s": time.monotonic() - start,
            "request_count": len(self.warm_rows),
            "expected_derivatives": expected,
            "observed_derivatives": self.cache_snapshot("warmup-complete")["objects"],
        }

    def run_segment(self, segment, global_offset, rng):
        self.phase = f"segment-{segment['index']}"
        before = self.sample(self.phase + "-before")
        rows = []
        semaphore = threading.BoundedSemaphore(CLIENT_LIMIT)
        row_lock = threading.Lock()
        period = 1 / segment["rps"]
        start = time.monotonic()

        def save(row):
            with row_lock:
                rows.append(row)
                self.request_log.write(row)

        def work(spec, target):
            try:
                save(self.send(spec, start, target))
            finally:
                semaphore.release()

        futures = []
        with concurrent.futures.ThreadPoolExecutor(max_workers=CLIENT_LIMIT) as executor:
            for i in range(segment["scheduled_requests"]):
                target = start + i * period
                if (
                    self.stop.wait(max(0, target - time.monotonic()))
                    or (self.out / "STOP").exists()
                ):
                    self.stop.set()
                    break
                relative = i * period
                active = cohort(
                    global_offset + relative,
                    self.args.mode,
                    self.args.cohort_seconds,
                    self.args.active_teams,
                )
                spec = {
                    "phase": self.phase,
                    "sequence": i,
                    "offered_rps": segment["rps"],
                    "scheduled_s": relative,
                    "global_scheduled_s": global_offset + relative,
                    "team": active[(i // 4 + i) % len(active)],
                    "pod": i % self.args.pods + 1,
                    "case": "fab_arm" if self.args.smoke else tuple(CASES)[(i // 4 + i) % 3],
                    "action": "preview-six" if i % 10 == 9 else "frame",
                    "angle_z_deg": round(rng.uniform(-15.0, 32.0), 3),
                    "hip_rad": round(rng.uniform(0.0, 0.4), 4),
                }
                if time.monotonic() - target > max(0.1, period):
                    save({**spec, "error": "SchedulerMissed"})
                elif not semaphore.acquire(blocking=False):
                    # Explicit offered arrival drop, never enqueue arbitrary backlog.
                    save({**spec, "error": "ClientBackpressure"})
                else:
                    futures.append(executor.submit(work, spec, target))
            # Hold last fixed-arrival interval to match scheduled duration when requests are fast,
            # then drain bounded outstanding real HTTP work. STOP/signal skips remaining idle time.
            if not self.stop.is_set():
                self.stop.wait(max(0, start + segment["seconds"] - time.monotonic()))
        # Propagate worker/log-disk failures rather than losing offered arrivals silently.
        for future in futures:
            future.result()
        elapsed = time.monotonic() - start
        after = self.sample(self.phase + "-after")
        result = {
            **segment,
            "wall_seconds_with_drain": elapsed,
            "stopped": self.stop.is_set(),
            **request_summary(rows, elapsed),
            "per_pod": resource_delta(before, after),
            "cache": self.cache_snapshot(self.phase),
        }
        print(json.dumps(result, ensure_ascii=True), flush=True)
        return result

    def audit_cache(self):
        """Fail closed while preserving sanitized diagnostic evidence before teardown."""
        self.phase = "cache-audit"
        if not self.args.cache:
            return

        def mapped(items):
            return {
                cache_key(self.signing, t, digest, CASE_CAPS[c]): {
                    "team": t,
                    "case": c,
                    "source_sha256": digest,
                    "cap": CASE_CAPS[c],
                }
                for t, c, digest in items
            }

        allowed = mapped(self.allowed_keys)
        expected = mapped(self.touched)
        seen = set()
        actual = set()
        verified = []
        classified = []
        reasons = collections.Counter()
        max_bytes = 24 * 1024**2
        inventory = {}
        enumeration_complete = False
        try:
            for obj in self.admin.list_objects(self.bucket, prefix=PREFIX, recursive=True):
                key = obj.object_name
                meta = allowed.get(key)
                detail = {"ordinal": len(classified) + 1}
                if meta is not None:
                    detail.update({k: meta[k] for k in ("team", "case", "cap")})
                inventory[key] = (obj.size, getattr(obj, "etag", None))
                problems = []
                actual_size = None
                if key in seen:
                    problems.append("duplicate_key")
                elif meta is None:
                    # Never read unexpected, unverified keys and never export their names.
                    problems.append("unexpected_key")
                elif obj.size > max_bytes:
                    problems.append("oversized_derivative")
                else:
                    response = None
                    try:
                        response = self.bounded.get_object(self.bucket, key)
                        digest = hashlib.sha256()
                        first = bytearray()
                        size = 0
                        for chunk in response.stream(256 * 1024, decode_content=False):
                            if len(first) < 4:
                                first.extend(chunk[: 4 - len(first)])
                            size += len(chunk)
                            if size > max_bytes:
                                problems.append("oversized_derivative")
                                break
                            digest.update(chunk)
                        if not problems:
                            actual_size = size
                            actual_sig = hmac.new(
                                self.signing,
                                key.encode("ascii") + b"\x00" + digest.digest(),
                                hashlib.sha256,
                            ).hexdigest()
                            if bytes(first) != b"glTF":
                                problems.append("bad_glb_magic")
                            if size != obj.size:
                                problems.append("size_mismatch")
                            if not hmac.compare_digest(
                                actual_sig, response.headers.get("x-amz-meta-proxy-mac", "")
                            ):
                                problems.append("hmac_mismatch")
                    except Exception:
                        # Exception text can carry a key, URL, or credential; omit it.
                        problems.append("read_error")
                    finally:
                        if response is not None:
                            try:
                                response.close()
                            except Exception:
                                problems.append("read_error")
                            try:
                                response.release_conn()
                            except Exception:
                                problems.append("read_error")
                seen.add(key)
                if problems:
                    status = sorted(set(problems))
                    reasons.update(status)
                    detail["status"] = "rejected"
                    detail["reasons"] = status
                else:
                    assert meta is not None and actual_size is not None
                    actual.add(key)
                    verified.append(
                        {**meta, "bytes": actual_size, "hmac_verified": True, "sts_read": True}
                    )
                    detail["status"] = "verified"
                classified.append(detail)
            enumeration_complete = True
        except Exception:
            # Keep the classifications gathered before an iterator/list failure.
            reasons["list_error"] += 1

        missing = set(expected) - actual
        if missing:
            reasons["missing_expected_key"] += len(missing)
        try:
            final_objects = list(
                self.admin.list_objects(self.bucket, prefix=PREFIX, recursive=True)
            )
            self.cache_snapshot_rows.append(
                {
                    "label": "final",
                    "objects": len(final_objects),
                    "bytes": sum(obj.size for obj in final_objects),
                }
            )
            # Compare identities and metadata in memory, not just counts/bytes. Never export keys.
            final_inventory = {
                obj.object_name: (obj.size, getattr(obj, "etag", None)) for obj in final_objects
            }
            if enumeration_complete and (
                len(final_objects) != len(classified) or final_inventory != inventory
            ):
                reasons["inventory_changed"] += 1
        except Exception:
            reasons["snapshot_error"] += 1

        scope_counts = {}
        for label, keys in (
            ("allowed", set(allowed)),
            ("expected", set(expected)),
            ("observed", seen & set(allowed)),
            ("verified", actual),
            ("missing_expected", missing),
        ):
            for key in keys:
                meta = allowed.get(key) or expected[key]
                scope = (meta["team"], meta["cap"])
                counts = scope_counts.setdefault(
                    scope,
                    dict.fromkeys(
                        ("allowed", "expected", "observed", "verified", "missing_expected"), 0
                    ),
                )
                counts[label] += 1
        self.report["cache"].update(
            {
                "snapshots": self.cache_snapshot_rows,
                "expected_keys_from_success": len(expected),
                "allowed_keys_from_requests": len(allowed),
                "actual_verified_derivatives": len(verified),
                "missing_expected_keys": len(missing),
                "verified": sorted(
                    verified, key=lambda x: (x["team"], x["case"], x["source_sha256"])
                ),
                "audit_status": "failed" if reasons else "verified",
                "enumeration_complete": enumeration_complete,
                "listed_objects": len(classified),
                "unmatched_keys": len(seen - set(allowed)),
                "rejected_object_count": sum(row["status"] == "rejected" for row in classified),
                "reason_counts": dict(sorted(reasons.items())),
                "object_classifications": classified,
                "scope_cap_counts": [
                    {"team": team, "cap": cap, **scope_counts[team, cap]}
                    for team, cap in sorted(scope_counts)
                ],
                "meaning": (
                    "Only verified entries passed TLS/STS+HMAC; rejected or missing entries fail audit. "
                    "Not request-level hit rate. Unknown raw keys and error details are omitted."
                ),
            }
        )
        self.update()  # Atomic partial evidence exists even if cleanup or transport later fails.
        if reasons:
            raise RuntimeError("shared cache audit failed; see sanitized reason counts")

    def collect_validation_logs(self):
        if not getattr(self.args, "source_checkout", None):
            return
        evidence = []
        for pod in self.pods:
            try:
                logs = subprocess.run(
                    ["docker", "logs", pod["id"]],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=15,
                )
                if logs.returncode:
                    raise RuntimeError("log retrieval failed")
                evidence.append(
                    {
                        "pod": pod["index"],
                        "complete": True,
                        "entries": validation_entries(logs.stdout + "\n" + logs.stderr),
                    }
                )
            except Exception:
                evidence.append({"pod": pod["index"], "complete": False, "entries": []})
        self.report["validation_logs"] = evidence
        self.update()

    def finish(self):
        self.monitor_stop.set()
        if self.monitor:
            self.monitor.join()
        self.request_log.close()
        self.metrics_log.close()
        try:
            self.collect_validation_logs()
        except Exception:
            # Diagnostics failure must never block exact fixture cleanup.
            self.report["validation_logs_error"] = True
        try:
            self.report["cleanup"] = cleanup(self.manifest_path)
        except Exception as exc:
            self.report["cleanup"] = {
                "errors": [{"error": type(exc).__name__}],
                "private_temp_removed": False,
                "remaining": None,
            }
        self.report["stopped"] = self.stop.is_set()
        self.report["periodic_telemetry_fault"] = self.telemetry_bad
        self.report["artifact_sha256"] = {
            name: hashlib.sha256((self.out / name).read_bytes()).hexdigest()
            for name in ("requests.jsonl", "telemetry.jsonl", "manifest.json", "cleanup.json")
            if (self.out / name).is_file()
        }
        self.update()

    def execute(self):
        for sig in (signal.SIGINT, signal.SIGTERM):
            signal.signal(sig, lambda *_: self.stop.set())
        try:
            self.setup()
            self.monitor = threading.Thread(target=self.sample_loop, daemon=True)
            self.monitor.start()
            self.warmup()
            self.update()
            rng = random.Random(self.args.seed)
            offset = 0
            for segment in self.report["plan"]["segments"]:
                if self.stop.is_set():
                    break
                self.report["segments"].append(self.run_segment(segment, offset, rng))
                offset += segment["seconds"]
                self.update()
                if any(s["counts"].get("200:422") for s in self.report["segments"]):
                    self.collect_validation_logs()
            # Let last bounded asynchronous cache write finish; full audit is outside timed phases.
            time.sleep(0.75)
            self.audit_cache()
        except BaseException as exc:
            self.report["failure"] = {"phase": self.phase, "error": type(exc).__name__}
            print("benchmark failure", self.report["failure"], flush=True)
        finally:
            self.finish()
        cleanup_result = self.report["cleanup"]
        failed = (
            self.report["failure"]
            or self.report["stopped"]
            or self.telemetry_bad
            or cleanup_result["errors"]
            or not cleanup_result["private_temp_removed"]
            or any((cleanup_result["remaining"] or {}).values())
        )
        # Server 503 is legitimate controlled overload evidence. Timeouts, client drops,
        # invalid geometry, OOM/restart and unavailable telemetry invalidate soak gate.
        failed = failed or any(
            s["attempted_arrivals"] != s["scheduled_requests"]
            or s["timeouts"]
            or s["client_drops"]
            or any(k != "200:0" and not k.startswith("503:") for k in s["counts"])
            or any(
                p.get("telemetry_unavailable") or p.get("restart_or_oom") for p in s["per_pod"]
            )
            for s in self.report["segments"]
        )
        return 1 if failed else 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixtures", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--image", default=IMAGE)
    parser.add_argument("--source-checkout", type=Path)
    parser.add_argument("--source-revision")
    parser.add_argument("--duration", type=duration_seconds, default=1800)
    parser.add_argument(
        "--rates", type=float, nargs="+", choices=(0.5, 1.0, 2.0), default=[0.5, 1.0, 2.0]
    )
    parser.add_argument("--mode", choices=("cold", "warm"), default="cold")
    parser.add_argument("--cache", choices=("on", "off"), default="on")
    parser.add_argument("--cohort-seconds", type=int, default=600)
    parser.add_argument("--sample-interval", type=int, default=15)
    parser.add_argument("--seed", type=int, default=20261223)
    parser.add_argument("--plan-only", action="store_true")
    parser.add_argument("--cleanup-only", action="store_true")
    parser.add_argument(
        "--smoke",
        action="store_true",
        help="One pod/team, 4s/.5RPS, tiny synthetic GLB, not capacity evidence",
    )
    args = parser.parse_args()
    args.cache = args.cache == "on"
    if bool(args.source_checkout) != bool(args.source_revision):
        parser.error("source-checkout and source-revision must be supplied together")
    args.pods, args.active_teams = 4, ACTIVE_TEAMS
    if args.smoke:
        args.pods, args.active_teams, args.duration, args.rates, args.mode = (
            1,
            1,
            4,
            [0.5],
            "cold",
        )
    if not 60 <= args.cohort_seconds <= 3600 or not 5 <= args.sample_interval <= 120:
        parser.error("cohort-seconds 60..3600; sample-interval 5..120")
    if args.plan_only:
        print(json.dumps(plan(args), indent=2))
        return 0
    if args.output is None:
        parser.error("--output is required")
    if args.cleanup_only:
        evidence = cleanup(args.output.resolve() / "manifest.json")
        print(json.dumps(evidence, indent=2))
        return int(
            bool(
                evidence["errors"]
                or any(evidence["remaining"].values())
                or not evidence["private_temp_removed"]
            )
        )
    if args.fixtures is None:
        parser.error("--fixtures is required")
    if args.duration < 60 and not args.smoke:
        parser.error("use --smoke for runs shorter than 60s")
    if args.mode == "warm" and not args.cache:
        parser.error("warm requires --cache on")
    return Run(args).execute()


if __name__ == "__main__":
    raise SystemExit(main())
