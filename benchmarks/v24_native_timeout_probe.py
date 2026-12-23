"""Exercise actual slow native render, timeout and circuit readiness on a disposable Linux worker."""
import argparse
import http.client
import json
import secrets
import time
from pathlib import Path

from v23_four_pod_capacity import docker, health
from v24_dense_capacity import payload


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--image", required=True)
    args = parser.parse_args()
    assert not args.output.exists()
    token, name = secrets.token_hex(24), "wk-v24-stall-" + secrets.token_hex(5)
    ident = docker("run", "-d", "--name", name, "--cpus=1", "--memory=1g",
                   "--memory-swap=1g", "-p", "127.0.0.1::8921",
                   "-e", "WORKER_TOKEN=" + token, "-e", "WORKER_COMPUTE_TIMEOUT=0.05",
                   "-e", "WORKER_STALL_TIMEOUT=0.2", args.image)
    report = {"image": docker("image", "inspect", args.image, "--format", "{{.Id}}")}
    try:
        port = int(docker("port", ident, "8921/tcp").rsplit(":", 1)[-1])
        until = time.monotonic() + 40
        while time.monotonic() < until:
            ready = health(port)
            if ready:
                break
            time.sleep(.3)
        else:
            raise RuntimeError("worker not ready")
        report["ready_before"] = ready
        body, boundary, _ = payload()

        def call(method, path, data=None, content_type=None):
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
            headers = {"Authorization": "Bearer " + token}
            if content_type:
                headers["Content-Type"] = content_type
            start = time.perf_counter()
            try:
                conn.request(method, path, body=data, headers=headers)
                response = conn.getresponse()
                obj = json.loads(response.read())
                return {"status": response.status, "code": obj["code"], "message": obj["message"],
                        "integrity_marker": response.getheader("X-Render-Reject-Reason"),
                        "wall_ms": (time.perf_counter() - start) * 1000}
            finally:
                conn.close()

        report["dense_timeout"] = call("POST", "/api/v1/render/frame", body,
                                      "multipart/form-data; boundary=" + boundary)
        assert report["dense_timeout"]["status"] == 503
        assert report["dense_timeout"]["message"] == "Render compute timed out"
        assert report["dense_timeout"]["integrity_marker"] is None
        time.sleep(.3)
        report["health_during"] = call("GET", "/health")
        # Small invalid body is deliberately used: admission happens before parse.
        report["new_admission"] = call("POST", "/api/v1/render/frame", b"x",
                                       "multipart/form-data; boundary=x")
        assert report["health_during"]["status"] == 503
        assert report["new_admission"]["status"] == 503
        assert report["new_admission"]["message"] == "Render worker busy"
        until = time.monotonic() + 25
        while time.monotonic() < until:
            ready = health(port)
            if ready:
                break
            time.sleep(.3)
        else:
            raise RuntimeError("native worker did not recover in 25 seconds")
        report["ready_after"] = ready
    except Exception as exc:
        report["failure"] = type(exc).__name__ + ": " + str(exc)
        raise
    finally:
        assert docker("inspect", ident, "--format", "{{.Name}}") == "/" + name
        report["state"] = json.loads(docker("inspect", ident, "--format", "{{json .State}}"))
        docker("rm", "-f", ident)
        report["removed"] = True
        args.output.write_text(json.dumps(report, indent=2), encoding="utf8")
    print(json.dumps(report), flush=True)


if __name__ == "__main__":
    main()
