"""Measure file-size admission with identical geometry; use only a disposable loopback API."""

import argparse
import json
import socket
import struct
import time
from pathlib import Path

import httpx

from workshop_render.samples import fixture

MIB = 1024**2


def pad_glb(original, size):
    _, version, _, old_json_len, _ = struct.unpack_from("<4sIII4s", original)
    assert version == 2 and size % 4 == 0
    meta = json.loads(original[20 : 20 + old_json_len])
    old_bin_len, _ = struct.unpack_from("<I4s", original, 20 + old_json_len)
    payload = original[28 + old_json_len :]
    assert len(payload) == old_bin_len
    new_json_len = old_json_len
    for _ in range(12):
        new_len = size - 28 - new_json_len
        meta["buffers"][0]["byteLength"] = new_len
        header = json.dumps(meta, separators=(",", ":")).encode()
        header += b" " * (-len(header) % 4)
        if len(header) == new_json_len:
            break
        new_json_len = len(header)
    else:
        raise RuntimeError("Cannot align fixture")
    assert new_len >= old_bin_len
    return (
        struct.pack("<4sIII4s", b"glTF", 2, size, new_json_len, b"JSON")
        + header
        + struct.pack("<I4s", new_len, b"BIN\0")
        + payload
        + bytes(new_len - old_bin_len)
    )


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("origin")
    ap.add_argument("output", type=Path)
    args = ap.parse_args()
    from urllib.parse import urlparse

    url = urlparse(args.origin)
    if url.scheme != "http" or url.hostname != "127.0.0.1" or url.path not in ("", "/"):
        ap.error("A disposable loopback preview origin is required")
    bundle = fixture("block")
    data = []
    with httpx.Client(
        base_url=args.origin, trust_env=False, timeout=35, headers={"X-Workshop": "1"}
    ) as client:
        for mb in (20, 32):
            body = pad_glb(bundle, mb * MIB)
            catalog = client.post("/api/assets/v1/list", json={"scope": "single"}).json()
            revision = catalog["data"]["revision"]
            t0 = time.perf_counter()
            response = client.post(
                "/api/assets/v1/import",
                files={"file": ("release-size-check.glb", body, "model/gltf-binary")},
                data={
                    "name": f"Size-boundary-test-{mb}-{time.time_ns()}",
                    "revision": str(revision),
                    "kind": "single",
                },
            )
            ms = (time.perf_counter() - t0) * 1000
            result = response.json()
            data.append(
                dict(mib=mb, bytes=len(body), code=result["code"], elapsed_ms=round(ms, 1))
            )
            assert result["code"] == 0, result
            print(json.dumps(data[-1]), flush=True)
    # Send headers only for an over-budget request. The loopback gateway must
    # reject before buffering; streaming a rejected body races TCP shutdown.
    t0 = time.perf_counter()
    with socket.create_connection((url.hostname, url.port), timeout=10) as stream:
        stream.sendall(
            (
                f"POST /api/assets/v1/import HTTP/1.1\r\nHost: {url.netloc}\r\n"
                f"Content-Length: {40 * MIB + 512}\r\n"
                "Content-Type: multipart/form-data; boundary=fixture\r\n"
                "X-Workshop: 1\r\nConnection: close\r\n\r\n"
            ).encode("ascii")
        )
        status = stream.makefile("rb").readline().decode("ascii")
    assert status.split()[1] == "413", status
    data.append(
        dict(
            mib=40,
            code=413,
            elapsed_ms=round((time.perf_counter() - t0) * 1000, 1),
            scope="Gateway rejects announced size before uploading body",
        )
    )
    report = dict(
        workload="Same small valid GLB, unused embedded BIN padding for file-size isolation",
        scope="local API with real worker, one request per size, not comparable to dense-mesh rendering",
        samples=data,
    )
    args.output.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report))


if __name__ == "__main__":
    main()
