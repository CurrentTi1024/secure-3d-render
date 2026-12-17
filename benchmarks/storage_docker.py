"""Disposable real PostgreSQL + TLS MinIO for the V2 integration harness.

Run from a terminal with Docker Engine access. Images must already be present;
this module never automatically pulls images, connects to non-loopback services,
opens LAN ports, or removes containers that it did not create.
"""

from __future__ import annotations

import contextlib
import os
import secrets
import shutil
import ssl
import subprocess
import time
from pathlib import Path

PG_IMAGE = "postgres:16"
MINIO_IMAGE = "workshop-v2-minio:2025-10-15"


def docker(*args, env=None, check=True):
    return subprocess.run(
        ["docker", *args],
        env=env,
        check=check,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        timeout=90,
    )


def openssl_exe():
    known = Path(os.getenv("ProgramFiles", "C:/Program Files")) / "Git/usr/bin/openssl.exe"
    result = os.getenv("OPENSSL_EXE") or shutil.which("openssl")
    if result:
        return result
    if known.is_file():
        return str(known)
    raise RuntimeError("Install OpenSSL or set OPENSSL_EXE for the local TLS fixture.")


def loopback_port(container, port):
    out = docker("port", container, f"{port}/tcp").stdout.strip()
    prefix, value = out.rsplit(":", 1)
    if prefix != "127.0.0.1" or not value.isdigit():
        raise RuntimeError("Disposable storage fixture was not bound only to loopback.")
    return int(value)


def wait_for(name, operation, timeout=60):
    until = time.monotonic() + timeout
    last = None
    while time.monotonic() < until:
        try:
            return operation()
        except Exception as exc:
            last = exc
            time.sleep(0.35)
    raise RuntimeError(f"{name} did not become ready: {last}") from last


@contextlib.contextmanager
def production_storage(root: Path):
    import minio
    import psycopg
    import urllib3

    if docker("version", "--format", "{{.Server.Version}}", check=False).returncode:
        raise RuntimeError("Docker Engine is not available to this terminal.")
    for image in (PG_IMAGE, MINIO_IMAGE):
        if docker("image", "inspect", image, check=False).returncode:
            raise RuntimeError(f"The local image {image} is missing; pre-pull it explicitly.")

    tag = secrets.token_hex(5)
    label = "workshop-v2-acceptance=" + tag
    pg_password = secrets.token_hex(18)
    access = "workshop-" + tag
    secret = secrets.token_hex(24)
    certs = root / "tls"
    certs.mkdir()
    # Self-signed only for this disposable test. Verify its certificate and hostname.
    subprocess.run(
        [
            openssl_exe(),
            "req",
            "-x509",
            "-newkey",
            "rsa:2048",
            "-nodes",
            "-sha256",
            "-days",
            "2",
            "-subj",
            "/CN=localhost",
            "-addext",
            "subjectAltName=DNS:localhost,IP:127.0.0.1",
            "-keyout",
            str(certs / "private.key"),
            "-out",
            str(certs / "public.crt"),
        ],
        check=True,
        capture_output=True,
        timeout=25,
    )
    with contextlib.ExitStack() as stack:

        def run(name, *args, env=None):
            res = docker(
                "run", "--detach", "--name", name, "--label", label, *args, env=env, check=False
            )
            if res.returncode:
                raise RuntimeError(
                    f"Docker could not start isolated fixture {name}: {res.stderr.strip()}"
                )
            container = res.stdout.strip()
            if len(container) != 64 or any(c not in "0123456789abcdef" for c in container):
                raise RuntimeError("Docker returned an unexpected container ID.")
            stack.callback(lambda: docker("rm", "--force", "--volumes", container, check=False))
            return container

        pg = run(
            f"workshop-v2-pg-{tag}",
            "--publish",
            "127.0.0.1::5432",
            "--env",
            "POSTGRES_PASSWORD",
            "--env",
            "POSTGRES_DB=workshop",
            PG_IMAGE,
            env=dict(os.environ, POSTGRES_PASSWORD=pg_password),
        )
        oss = run(
            f"workshop-v2-minio-{tag}",
            "--publish",
            "127.0.0.1::9000",
            "--env",
            "MINIO_ROOT_USER",
            "--env",
            "MINIO_ROOT_PASSWORD",
            "--mount",
            f"type=bind,source={certs},target=/certs,readonly",
            MINIO_IMAGE,
            "server",
            "/data",
            "--certs-dir",
            "/certs",
            env=dict(os.environ, MINIO_ROOT_USER=access, MINIO_ROOT_PASSWORD=secret),
        )
        pg_port, oss_port = loopback_port(pg, 5432), loopback_port(oss, 9000)
        dsn = f"postgresql://postgres:{pg_password}@127.0.0.1:{pg_port}/workshop"
        minio_endpoint = f"127.0.0.1:{oss_port}"
        bucket = "workshop-test-" + tag
        trust = ssl.create_default_context(cafile=str(certs / "public.crt"))
        oss_client = minio.Minio(
            minio_endpoint,
            access_key=access,
            secret_key=secret,
            secure=True,
            http_client=urllib3.PoolManager(ssl_context=trust),
        )

        def pg_ready():
            with psycopg.connect(dsn, connect_timeout=2) as conn:
                return conn.execute("SELECT current_database()").fetchone()

        wait_for("PostgreSQL", pg_ready)
        wait_for("MinIO private TLS", oss_client.list_buckets)
        oss_client.make_bucket(bucket)
        yield (
            {
                "DATABASE_URL": dsn,
                "MINIO_ENDPOINT": minio_endpoint,
                "MINIO_ACCESS_KEY": access,
                "MINIO_SECRET_KEY": secret,
                "MINIO_BUCKET": bucket,
                "MINIO_CA_BUNDLE": str(certs / "public.crt"),
            },
            {
                "postgres_image": PG_IMAGE,
                "minio_image": MINIO_IMAGE,
                "postgres_digest": docker(
                    "image", "inspect", "--format", "{{.Id}}", PG_IMAGE
                ).stdout.strip(),
                "minio_digest": docker(
                    "image", "inspect", "--format", "{{.Id}}", MINIO_IMAGE
                ).stdout.strip(),
            },
        )
