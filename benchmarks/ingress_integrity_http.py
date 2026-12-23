"""Actual Linux Render HTTP integrity gate. Synthetic/public inputs only."""

import argparse
import hashlib
import http.client
import io
import json
import os
import secrets
import threading
import time
from pathlib import Path

import py7zr
import uvicorn

from workshop_render.geometry import scene_budget
from workshop_render.samples import fixture

TOKEN = "synthetic-local-ingress-integrity-gate"
XML = b'<robot name="test"><link name="base"><visual><geometry><mesh filename="meshes/body.obj"/></geometry></visual></link></robot>'
OBJ = b"v 0 0 0\nv .1 0 0\nv 0 .2 0\nv 0 0 .3\nf 1 2 3\nf 1 4 2\nf 1 3 4\nf 3 2 4\n"


def sevenzip():
    output = io.BytesIO()
    with py7zr.SevenZipFile(output, "w") as archive:
        archive.writestr(XML, "model.urdf")
        archive.writestr(OBJ, "meshes/body.obj")
    return output.getvalue()


def node(name, pos=0):
    return {"id": name, "asset": name, "position": [pos, 0, 0], "rotation": [0, 0, 0]}


def multipart(options, files, asserted=None, missing=None):
    boundary = "wk" + secrets.token_hex(12)
    pieces = []
    if options is not None:
        pieces.append(
            f'--{boundary}\r\nContent-Disposition: form-data; name="options"\r\n\r\n'.encode()
            + json.dumps(options).encode()
            + b"\r\n"
        )
    for name, (ext, data) in files.items():
        expected = asserted.get(name, data) if asserted else data
        manifest = (
            b""
            if name == missing
            else (
                f"X-Render-Asset-Sha256: {hashlib.sha256(expected).hexdigest()}\r\n"
                f"X-Render-Asset-Bytes: {len(expected)}\r\n"
            ).encode()
        )
        pieces.append(
            f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"; filename="{name}.{ext}"\r\n'
            "Content-Type: application/octet-stream\r\n".encode()
            + manifest
            + b"\r\n"
            + data
            + b"\r\n"
        )
    pieces.append(f"--{boundary}--\r\n".encode())
    return b"".join(pieces), boundary


def cache_state():
    return (
        tuple(scene_budget._stats_cache),
        tuple((k, hashlib.sha256(v).digest()) for k, v in scene_budget._proxy_cache.items()),
        scene_budget._proxy_bytes,
    )


def metrics():
    output = {}
    for k in ("memory.peak", "memory.max", "memory.events", "cpu.stat"):
        p = Path("/sys/fs/cgroup") / k
        if p.exists():
            output[k] = p.read_text().strip()
    return output


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--machine", type=Path, required=True)
    p.add_argument("--dog", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    args = p.parse_args()
    machine = args.machine.read_bytes()
    dog = args.dog.read_bytes()
    assert (
        hashlib.sha256(machine).hexdigest()
        == "ecdd56fa08198917bbedcc544fa71fcd20a6f44648196664a3ddb44bf100fe30"
    )
    assert (
        hashlib.sha256(dog).hexdigest()
        == "d28ef53886117a85f15eb249e72a314d61acf8ce80dbd54f2bc37a92e6638504"
    )
    os.environ.update(
        WORKER_TOKEN=TOKEN,
        RENDER_DEVICE="cpu",
        RENDER_PROXY_CACHE_ENABLED="0",
        RENDER_INGRESS_DIAGNOSTICS="1",
        RENDER_REQUIRE_ASSET_INTEGRITY="1",
    )
    from workshop_render.main import app

    cfg = uvicorn.Config(app, host="127.0.0.1", port=18928, log_level="info")
    server = uvicorn.Server(cfg)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    rows = []
    try:
        for _ in range(100):
            if server.started:
                break
            if not thread.is_alive():
                raise RuntimeError("server failed")
            time.sleep(0.1)
        else:
            raise RuntimeError("server not ready")

        def req(
            label,
            action,
            opts,
            files,
            *,
            expected_http=200,
            expected_code=0,
            binary=False,
            asserted=None,
            missing=None,
            body_mismatch=False,
        ):
            body, boundary = multipart(opts, files, asserted, missing)
            seq = len(rows)
            headers = {
                "Authorization": "Bearer " + TOKEN,
                "Content-Type": "multipart/form-data; boundary=" + boundary,
                "X-Render-Diagnostic-Sequence": str(seq),
                "X-Render-Diagnostic-Body-Sha256": "0" * 64
                if body_mismatch
                else hashlib.sha256(body).hexdigest(),
            }
            start = time.monotonic()
            conn = http.client.HTTPConnection("127.0.0.1", 18928, timeout=60)
            try:
                conn.request("POST", "/api/v1/render/" + action, body=body, headers=headers)
                res = conn.getresponse()
                data = res.read((32 if binary else 12) * 1024**2 + 1024)
                row = {
                    "case": label,
                    "action": action,
                    "diagnostic_sequence": seq,
                    "http": res.status,
                    "elapsed_s": time.monotonic() - start,
                }
                assert res.status == expected_http, (label, res.status)
                if binary:
                    assert res.getheader(
                        "content-type"
                    ) == "model/gltf-binary" and data.startswith(b"glTF")
                    assert 0 < len(data) <= 32 * 1024**2
                    assert int(res.getheader("Content-Length")) == len(data)
                    assert int.from_bytes(data[8:12], "little") == len(data)
                    row["binary_bytes"] = len(data)
                else:
                    obj = json.loads(data)
                    assert obj["code"] == expected_code, (label, obj["code"])
                    row["code"] = obj["code"]
                    if not expected_code:
                        value = obj["data"]
                        if "originalTriangles" in value:
                            row.update(
                                {
                                    k: value[k]
                                    for k in (
                                        "originalTriangles",
                                        "renderedTriangles",
                                        "approximate",
                                    )
                                }
                            )
                        if action == "preview-six":
                            assert len(value["views"]) == 6
                        if action == "frame":
                            assert value["image"]
                    else:
                        assert obj["data"] is None
                        if expected_http == 503:
                            assert res.getheader("Retry-After") == "1"
                rows.append(row)
                args.output.write_text(
                    json.dumps({"requests": rows, "cgroup": metrics()}, indent=2)
                )
                print(json.dumps(row), flush=True)
            finally:
                conn.close()

        glb = fixture("block")
        archive = sevenzip()
        scope = "11111111-1111-4111-8111-111111111111"
        req("inspect-glb", "inspect", {}, {"part": ("glb", glb)})
        req(
            "resize-glb",
            "resize",
            {"dimensions": [100, 200, 300]},
            {"part": ("glb", glb)},
            binary=True,
        )
        for ext, raw in (("zip", dog), ("7z", archive)):
            req("rig-" + ext, "rig", None, {"file": (ext, raw)})
            req("urdf-" + ext, "urdf", None, {"file": (ext, raw)}, binary=True)
        small_opts = {"nodes": [node("part"), node("rig", 1600)], "rigs": ["rig"]}
        small_files = {"part": ("glb", glb), "rig": ("7z", archive)}
        req("mixed-7z-frame", "frame", {**small_opts, "view": "iso"}, small_files)
        req("mixed-7z-six", "preview-six", small_opts, small_files)
        req("mixed-7z-export", "export", small_opts, small_files, binary=True)
        big_opts = {
            "nodes": [node("machine"), node("dog", 1600)],
            "rigs": ["dog"],
            "interactionProxy": True,
            "cacheScope": scope,
            "view": "iso",
        }
        big_files = {"machine": ("glb", machine), "dog": ("zip", dog)}
        req("mixed-vendor-first", "frame", big_opts, big_files)
        before = cache_state()
        assert len(before[1]) == 1 and before[2] > 0
        broken = bytearray(dog)
        index = dog.rfind(b"PK\x05\x06")
        assert index > 0
        broken[index] ^= 1
        bad_files = {**big_files, "dog": ("zip", bytes(broken))}
        req(
            "corrupt-zip-digest",
            "frame",
            big_opts,
            bad_files,
            expected_http=503,
            expected_code=503,
            asserted={"dog": dog},
        )
        assert cache_state() == before
        changed = bytes([machine[0] ^ 1]) + machine[1:]
        req(
            "corrupt-glb-digest",
            "frame",
            big_opts,
            {**big_files, "machine": ("glb", changed)},
            expected_http=503,
            expected_code=503,
            asserted={"machine": machine},
        )
        assert cache_state() == before
        req("missing-manifest", "frame", big_opts, big_files, expected_code=422, missing="dog")
        assert cache_state() == before
        req(
            "whole-wire-mismatch",
            "frame",
            big_opts,
            big_files,
            expected_http=503,
            expected_code=503,
            body_mismatch=True,
        )
        assert cache_state() == before
        req(
            "valid-assertion-invalid-zip",
            "rig",
            None,
            {"file": ("zip", bytes(broken))},
            expected_code=422,
        )
        assert cache_state() == before
        req("valid-followup-after-faults", "frame", big_opts, big_files)
        assert len(scene_budget._proxy_cache) == len(before[1])
        args.output.write_text(
            json.dumps(
                {
                    "requests": rows,
                    "cgroup": metrics(),
                    "fault_cache_unchanged": True,
                    "local_derivatives": len(scene_budget._proxy_cache),
                },
                indent=2,
            )
        )
    finally:
        server.should_exit = True
        thread.join(15)
        if thread.is_alive():
            raise RuntimeError("server failed to stop")


if __name__ == "__main__":
    main()
