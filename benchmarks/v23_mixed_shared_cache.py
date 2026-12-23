"""Run the unchanged mixed-vendor workload with a disposable TLS/STS cache.

Defaults are deliberately fixed to the comparable 4-team, four 1-CPU/2GiB
workers, 60s each at 0.5 and 1 RPS.  No existing Docker services are touched.
Only benchmark source fixtures and derived static GLBs enter the disposable
bucket. Credentials and HMAC material are generated locally and never recorded.
"""

import argparse
import hashlib
import hmac
import io
import json
import secrets
import ssl
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from uuid import UUID

import boto3
import v23_mixed_vendor_soak as mixed
from minio import Minio
from minio.error import S3Error
from urllib3 import PoolManager

IMAGE = "workshop-render:v23-mixed-opt-local"
MINIO_IMAGE = "workshop-v2-minio:2025-10-15"
PREFIX = "display-proxy/v1/"
VERSION = "vtk-decimatepro-9.7.3-bounds-sampled-scoped-v2"
CASE_CAPS = {
    "fab_arm": 1_000_000 - 256485 - 40928,
    "fab_dog": 1_000_000 - 787407,
    "dual_arm": 1_000_000 - 2 * 256485 - 40928,
}


def docker(*args):
    # Don't allow subprocess tracebacks/errors containing ephemeral credentials.
    result = subprocess.run(["docker", *args], capture_output=True, text=True, timeout=90)
    if result.returncode:
        raise RuntimeError(f"Docker {args[0]} failed (exit {result.returncode})")
    return result.stdout.strip()


def report_state(ident):
    obj = json.loads(docker("inspect", ident, "--format", "{{json .State}}"))
    return {k: obj.get(k) for k in ("Running", "OOMKilled", "ExitCode", "Status")}


def restricted_denials(client, bucket):
    checks = (
        ("list", lambda: list(client.list_objects(bucket))),
        ("read_original", lambda: client.get_object(bucket, "original-only.glb")),
        (
            "overwrite_original",
            lambda: client.put_object(bucket, "original-only.glb", io.BytesIO(b"bad"), 3),
        ),
    )
    results = {}
    for label, operation in checks:
        try:
            value = operation()
        except S3Error as exc:
            assert exc.code == "AccessDenied", (label, exc.code)
            results[label] = "AccessDenied"
        else:
            if label == "read_original":
                value.close()
                value.release_conn()
            raise AssertionError(f"Cache credential unexpectedly permitted {label}")
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("fixtures", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--image", default=IMAGE)
    args = parser.parse_args()
    if args.output.exists():
        raise ValueError("Use a new output file")

    report = {
        "enabled": True,
        "tls": True,
        "sts_prefix_only": True,
        "image": None,
        "cache_snapshots": [],
        "cache_objects": [],
        "cleanup": [],
        "network_cleanup": None,
        "error": None,
        "method": "Exact baseline main; only cache endpoint/env + isolated network added",
    }
    phase = "init"
    suffix = secrets.token_hex(6)
    network_name = "wk-mixed-cache-" + suffix
    minio_name = "wk-proxy-minio-" + suffix
    bucket = "workshop-render-proxy-" + suffix
    access, password = "localcache" + suffix, secrets.token_hex(24)
    signing = secrets.token_bytes(32)
    containers = {}
    network_id = None
    admin = None
    original_docker, original_summarize = mixed.docker, mixed.summarize
    argv = sys.argv
    temp = tempfile.TemporaryDirectory(prefix="workshop-mixed-cache-tls-")
    path = Path(temp.name)
    ca = path / "public.crt"
    envfile = path / "cache.env"
    output = args.output.resolve()

    def clean_container(ident, name):
        actual = docker("inspect", ident, "--format", "{{.Name}}")
        assert actual == "/" + name, ("wrong container", ident)
        state = report_state(ident)
        docker("rm", "-f", ident)
        containers[ident]["removed"] = True
        containers[ident]["state"] = state

    def snapshot(label):
        objects = list(admin.list_objects(bucket, prefix=PREFIX, recursive=True))
        report["cache_snapshots"].append(
            {
                "phase": label,
                "object_count": len(objects),
                "total_bytes": sum(item.size for item in objects),
                "sizes_bytes": sorted(item.size for item in objects),
            }
        )
        # Baseline timing and cgroup counters are already sampled before summarize.
        return objects

    def mixed_docker(*parameters):
        if parameters[0] == "run":
            name = parameters[parameters.index("--name") + 1]
            assert name.startswith("wk-v23-mixed-") and len(containers) < 5
            ident = docker(
                *parameters[:-1],
                "--network",
                network_id,
                "--env-file",
                str(envfile),
                "-v",
                str(ca) + ":/cache-ca.pem:ro",
                parameters[-1],
            )
            containers[ident] = {"id": ident, "name": name, "role": "render", "removed": False}
            return ident
        if parameters[0] == "rm":
            # Baseline already verifies exact container names before requesting removal.
            ident = parameters[-1]
            assert ident in containers and containers[ident]["role"] == "render"
            # Check container state and name again; never remove anything untracked.
            clean_container(ident, containers[ident]["name"])
            return ident
        return docker(*parameters)

    def mixed_summarize(rows, elapsed):
        value = original_summarize(rows, elapsed)
        snapshot("offered_" + str((0.5, 1.0)[len(report["cache_snapshots"])]))
        return value

    try:
        phase = "tls-certificate"
        report["image"] = docker("image", "inspect", args.image, "--format", "{{.Id}}")
        docker(
            "run",
            "--rm",
            "--user",
            "0:0",
            "--network",
            "none",
            "-v",
            str(path) + ":/certs",
            "--entrypoint",
            "openssl",
            args.image,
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
            "/CN=" + minio_name,
            "-addext",
            f"subjectAltName=DNS:{minio_name},IP:127.0.0.1",
        )
        assert ca.is_file()

        phase = "minio-start"
        network_id = docker("network", "create", network_name)
        minio_id = docker(
            "run",
            "-d",
            "--name",
            minio_name,
            "--network",
            network_id,
            "-v",
            str(path) + ":/certs:ro",
            "-p",
            "127.0.0.1::9000",
            "-e",
            "MINIO_ROOT_USER=" + access,
            "-e",
            "MINIO_ROOT_PASSWORD=" + password,
            MINIO_IMAGE,
            "--certs-dir",
            "/certs",
            "server",
            "/data",
        )
        containers[minio_id] = {
            "id": minio_id,
            "name": minio_name,
            "role": "minio",
            "removed": False,
        }
        minio_port = int(docker("port", minio_id, "9000/tcp").rsplit(":", 1)[-1])
        endpoint = f"127.0.0.1:{minio_port}"

        def pool():
            return PoolManager(ssl_context=ssl.create_default_context(cafile=str(ca)))

        admin = Minio(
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
                admin.make_bucket(bucket)
                break
            except Exception:
                time.sleep(0.5)
        else:
            raise RuntimeError("Disposable TLS MinIO not ready")

        phase = "sts-policy"
        admin.put_object(bucket, "original-only.glb", io.BytesIO(b"synthetic sentinel"), 18)
        policy = {
            "Version": "2012-10-17",
            "Statement": [
                {
                    "Effect": "Allow",
                    "Action": ["s3:GetObject", "s3:PutObject"],
                    "Resource": [f"arn:aws:s3:::{bucket}/{PREFIX}*"],
                }
            ],
        }
        sts = boto3.client(
            "sts",
            endpoint_url="https://" + endpoint,
            region_name="us-east-1",
            aws_access_key_id=access,
            aws_secret_access_key=password,
            verify=str(ca),
        )
        cred = sts.assume_role(
            RoleArn="arn:aws:iam::123456789012:role/test",
            RoleSessionName="mixed-cache-test",
            DurationSeconds=900,
            Policy=json.dumps(policy),
        )["Credentials"]
        bounded = Minio(
            endpoint,
            access_key=cred["AccessKeyId"],
            secret_key=cred["SecretAccessKey"],
            session_token=cred["SessionToken"],
            secure=True,
            region="us-east-1",
            http_client=pool(),
        )
        report["restricted_denials"] = restricted_denials(bounded, bucket)
        env = {
            "RENDER_PROXY_CACHE_ENABLED": "1",
            "RENDER_PROXY_CACHE_ENDPOINT": minio_name + ":9000",
            "RENDER_PROXY_CACHE_BUCKET": bucket,
            "RENDER_PROXY_CACHE_ACCESS_KEY": cred["AccessKeyId"],
            "RENDER_PROXY_CACHE_SECRET_KEY": cred["SecretAccessKey"],
            "RENDER_PROXY_CACHE_SESSION_TOKEN": cred["SessionToken"],
            "RENDER_PROXY_CACHE_HMAC_HEX": signing.hex(),
            "RENDER_PROXY_CACHE_CA_FILE": "/cache-ca.pem",
        }
        envfile.write_text(
            "\n".join(f"{k}={v}" for k, v in env.items()) + "\n", encoding="ascii"
        )

        phase = "mixed-workload"
        mixed.docker, mixed.summarize = mixed_docker, mixed_summarize
        sys.argv = [
            argv[0],
            str(args.fixtures),
            str(output),
            "--image",
            args.image,
            "--seconds",
            "60",
            "--memory-mib",
            "2048",
            "--rates",
            "0.5",
            "1",
            "--teams",
            "4",
        ]
        mixed.main()

        phase = "cache-validation"
        raw_report = json.loads(output.read_text(encoding="utf8"))
        source = bytes.fromhex(raw_report["samples"]["machine"]["sha256"])
        scopes = [UUID(int=0x11111111111141118111111111111111 + i).bytes for i in range(4)]
        expected_keys = {}
        for scope, scope_bytes in enumerate(scopes):
            for case, cap in CASE_CAPS.items():
                claim = (
                    VERSION.encode() + b"\x00" + scope_bytes + source + cap.to_bytes(4, "big")
                )
                key = PREFIX + hmac.new(signing, claim, hashlib.sha256).hexdigest() + ".glb"
                expected_keys[key] = {"team": scope + 1, "case": case, "face_cap": cap}
        objects = snapshot("final")
        assert objects, "No shared cache objects: configuration or writes did not work"
        for obj in objects:
            key = obj.object_name
            assert key in expected_keys, "Unexpected derivative key"
            response = bounded.get_object(bucket, key)
            try:
                data = response.read()
                signature = response.headers.get("x-amz-meta-proxy-mac", "")
                actual = hmac.new(
                    signing,
                    key.encode("ascii") + b"\x00" + hashlib.sha256(data).digest(),
                    hashlib.sha256,
                ).hexdigest()
                assert data.startswith(b"glTF") and len(data) == obj.size
                assert hmac.compare_digest(signature, actual), "Bad persisted derivative HMAC"
                report["cache_objects"].append(
                    {
                        **expected_keys[key],
                        "bytes": obj.size,
                        "hmac_verified": True,
                        "sts_read": True,
                    }
                )
            finally:
                response.close()
                response.release_conn()
        report["cache_objects"].sort(key=lambda row: (row["team"], row["case"]))
        report["unique_expected_keys"] = len(expected_keys)
        report["cache_object_notes"] = (
            "Actual persisted derived GLBs, independently read using restricted STS and checked by HMAC. "
            "Object count is not a request-level hit rate; source preflight and native URDF still run."
        )
        print(
            "cache",
            {
                "objects": len(objects),
                "verified_hmac": len(report["cache_objects"]),
                "teams": sorted({row["team"] for row in report["cache_objects"]}),
            },
            flush=True,
        )

    except Exception as exc:
        report["error"] = {"phase": phase, "type": type(exc).__name__}
        # Avoid logging exception text from SDKs or subprocesses with credentials.
        print("benchmark failure", report["error"], file=sys.stderr, flush=True)
    finally:
        sys.argv = argv
        mixed.docker, mixed.summarize = original_docker, original_summarize
        # Any render left by a baseline exception is still tracked by exact ID/name.
        for ident, info in reversed(list(containers.items())):
            if not info["removed"]:
                try:
                    clean_container(ident, info["name"])
                except Exception as exc:
                    info["cleanup_error"] = type(exc).__name__
            report["cleanup"].append(info)
        if network_id:
            try:
                assert (
                    docker("network", "inspect", network_id, "--format", "{{.Name}}")
                    == network_name
                )
                docker("network", "rm", network_id)
                report["network_cleanup"] = {
                    "id": network_id,
                    "name": network_name,
                    "removed": True,
                }
            except Exception as exc:
                report["network_cleanup"] = {
                    "id": network_id,
                    "name": network_name,
                    "removed": False,
                    "error": type(exc).__name__,
                }
        temp.cleanup()
        result = json.loads(output.read_text(encoding="utf8")) if output.exists() else {}
        result["shared_cache"] = report
        output.write_text(json.dumps(result, indent=2), encoding="utf8")
    if (
        report["error"]
        or any(not row["removed"] for row in report["cleanup"])
        or (network_id and not report["network_cleanup"]["removed"])
    ):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
