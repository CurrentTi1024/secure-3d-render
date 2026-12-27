"""Run a disposable local editor integration against the two original sibling repos."""

import os
import secrets
import socket
import subprocess
import sys
import tempfile
import time
from contextlib import ExitStack
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
API = ROOT.with_name("secure-3d-render-api")


def start(stack, env, directory, endpoint, check, expected_assets=0):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    url = f"http://127.0.0.1:{port}"
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "--app-dir",
            "src",
            endpoint,
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--log-level",
            "warning",
        ],
        cwd=directory,
        env=env,
    )
    stack.callback(proc.wait, timeout=10)
    stack.callback(proc.terminate)
    with httpx.Client(trust_env=False, timeout=httpx.Timeout(5, connect=0.4)) as client:
        for _ in range(80):
            if proc.poll() is not None:
                raise RuntimeError(f"{endpoint} failed to start")
            try:
                response = client.get(url + check) if check == "/health" else client.post(url + check, json={})
                response.raise_for_status()
                expected = (
                    {"ready": True, "backend": "llvmpipe"}
                    if check == "/health"
                    else {"demo": True}
                )
                envelope = response.json()
                if envelope["code"] != 0:
                    raise RuntimeError(envelope["message"])
                payload = envelope["data"]
                if not expected.items() <= payload.items():
                    raise RuntimeError(f"Unexpected {endpoint} environment")
                if (
                    check == "/api/legacy/v1/state"
                    and len(payload["assets"]) != expected_assets
                ):
                    raise RuntimeError("Unexpected fixture count")
                return port
            except (httpx.ConnectError, httpx.ConnectTimeout):
                time.sleep(0.1)
    raise TimeoutError(endpoint)


def main():
    scratch = ROOT / ".local"
    scratch.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=scratch) as temp, ExitStack() as stack:
        env = dict(
            os.environ,
            LOCAL_DEMO="1",
            RENDER_DEVICE="cpu",
            WORKSHOP_INTERNAL_API_KEY=secrets.token_hex(32),
            DATA_ROOT=temp,
            PYTHONDONTWRITEBYTECODE="1",
        )
        for key in ("DATABASE_URL", "MINIO_ENDPOINT", "AI_TOKEN", "AI_URL"):
            env.pop(key, None)
        port = start(stack, env, ROOT, "workshop_render.main:app", "/health")
        env["RENDER_URL"] = f"http://127.0.0.1:{port}"
        env["DEMO_API_PORT"] = str(
            start(stack, env, API, "workshop_api.main:app", "/api/legacy/v1/state")
        )
        subprocess.run(
            [
                sys.executable,
                "-m",
                "pytest",
                "-q",
                "--tb=short",
                "-p",
                "no:cacheprovider",
                "--basetemp",
                str(Path(temp) / "tests"),
                "tests",
            ],
            env=env,
            cwd=API,
            check=True,
        )
        env.pop("WORKSHOP_INTERNAL_API_KEY")
        subprocess.run(["node", "benchmarks/host_compat.mjs"], env=env, cwd=ROOT, check=True)
        frontend = ROOT.with_name("secure-3d-render-frontend")
        env["WORKSHOP_API_PORT"] = env["DEMO_API_PORT"]
        subprocess.run(["node", "tests/e2e/studio.test.mjs"], env=env, cwd=frontend, check=True)


if __name__ == "__main__":
    main()
