"""Shared immutable request construction and HTTP client for host and isolated Linux sender."""

import base64
import hashlib
import http.client
import json
import secrets
import time
from uuid import UUID

TEAM_COUNT = 75
CASES = {
    "fab_arm": ("machine", "arm", "gripper"),
    "fab_dog": ("machine", "dog"),
    "dual_arm": ("machine", "arm", "arm", "gripper"),
}
BASE_SCOPE = 0x11111111111141118111111111111111


def scope_for(team):
    return str(UUID(int=BASE_SCOPE + team - 1))


def make_payload(assets, case, team, angle, hip, action, *, integrity=False):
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
        raw = assets[name]
        headers = f'\r\n--{boundary}\r\nContent-Disposition: form-data; name="{name}"; filename="{name}.{ext}"\r\nContent-Type: {mime}\r\n'
        if integrity:
            headers += f"X-Render-Asset-Bytes: {len(raw)}\r\nX-Render-Asset-Sha256: {hashlib.sha256(raw).hexdigest()}\r\n"
        parts.append((headers + "\r\n").encode() + raw)
    parts.append(f"\r\n--{boundary}--\r\n".encode())
    return b"".join(parts), boundary


def diagnostic_sequence(spec):
    phase = spec["phase"]
    segment = 0 if phase == "warmup" else int(phase.removeprefix("segment-"))
    index = spec["sequence"]
    if not 0 <= segment < 10_000 or not 0 <= index < 100_000:
        raise ValueError("diagnostic sequence out of bounds")
    return segment * 100_000 + index


def integrity_headers(body, sequence):
    if type(sequence) is not int or not 0 <= sequence <= 999_999_999:
        raise ValueError("diagnostic sequence out of bounds")
    return {
        "X-Render-Diagnostic-Sequence": str(sequence),
        "X-Render-Diagnostic-Body-Sha256": hashlib.sha256(body).hexdigest(),
    }


def request_render(host, port, token, payload, boundary, action, *, extra_headers=None):
    start = time.perf_counter()
    conn = http.client.HTTPConnection(host, port, timeout=90)
    try:
        conn.request(
            "POST",
            "/api/v1/render/" + action,
            body=payload,
            headers={
                "Authorization": "Bearer " + token,
                "Content-Type": "multipart/form-data; boundary=" + boundary,
                **(extra_headers or {}),
            },
        )
        response = conn.getresponse()
        obj = json.loads(response.read(12 * 1024**2 + 1024))
        elapsed = 1000 * (time.perf_counter() - start)
        data = obj.get("data") or {}
        if response.status == 200 and obj["code"] == 0:
            pictures = [data["image"]] if action == "frame" else list(data["views"].values())
            if len(pictures) != (1 if action == "frame" else 6) or not all(
                base64.b64decode(pic).startswith(b"\x89PNG\r\n\x1a\n") for pic in pictures
            ):
                raise ValueError("invalid protected PNG response")
        return {
            "http": response.status,
            "code": obj["code"],
            "message": obj.get("message"),
            "wall_ms": elapsed,
            **{
                k: data[k]
                for k in (
                    "approximate",
                    "originalTriangles",
                    "renderedTriangles",
                    "dimensionsMm",
                )
                if k in data
            },
        }
    finally:
        conn.close()
