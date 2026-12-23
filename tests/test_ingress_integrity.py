"""Verify only complete, asserted multipart bytes reach native geometry."""

import asyncio
import hashlib

import httpx
import pytest

TOKEN = "local-synthetic-token-for-worker-tests"
RAW = b"expected asset bytes"
SHA = hashlib.sha256(RAW).hexdigest()


def run(monkeypatch, scenario):
    monkeypatch.setenv("WORKER_TOKEN", TOKEN)
    from workshop_render import main

    calls = []

    def compute(action, options, assets):
        calls.append((action, assets))
        return {"accepted": True}

    monkeypatch.setattr(main, "compute", compute)

    async def execute():
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=main.app),
            base_url="http://render",
            headers={"Authorization": "Bearer " + main.TOKEN},
        ) as client:
            await scenario(main, client, calls)

    asyncio.run(execute())


def part_headers(sha=SHA, size=len(RAW)):
    return {"X-Render-Asset-Sha256": sha, "X-Render-Asset-Bytes": str(size)}


async def request(client, action="inspect", value=RAW, headers=None, request_headers=None):
    field = "file" if action == "rig" else "part"
    file = ("private-fixture.bin", value, "application/octet-stream")
    if headers is not None:
        file = (*file, headers)
    return await client.post(
        "/api/v1/render/" + action,
        files={field: file},
        data=None if action == "rig" else {"options": "{}"},
        headers=request_headers,
    )


@pytest.mark.parametrize("action", ["rig", "inspect"])
def test_spooled_short_read_is_rejected_before_compute(monkeypatch, action):
    async def scenario(app, client, calls):
        from starlette.formparsers import MultiPartParser

        monkeypatch.setattr(MultiPartParser, "spool_max_size", 1)
        original = app.UploadFile.read

        async def short(file, size=-1):
            assert not file._in_memory
            return (await original(file, size))[:-1]

        monkeypatch.setattr(app.UploadFile, "read", short)
        res = await request(client, action)
        assert res.status_code == 503
        assert res.headers["X-Render-Reject-Reason"] == "asset-integrity"
        assert res.headers["Retry-After"] == "1"
        assert res.json()["data"] is None
        assert not calls

    run(monkeypatch, scenario)


@pytest.mark.parametrize("action", ["rig", "inspect"])
def test_wrong_asserted_digest_rejected_before_compute(monkeypatch, action):
    async def scenario(_app, client, calls):
        # Same bytes/length contract except for a single-bit corruption.
        corrupted = bytes([RAW[0] ^ 1]) + RAW[1:]
        res = await request(client, action, corrupted, part_headers())
        assert res.status_code == 503
        assert res.headers["X-Render-Reject-Reason"] == "asset-integrity"
        assert res.headers["Retry-After"] == "1"
        assert res.json()["data"] is None
        assert not calls

    run(monkeypatch, scenario)


def test_asserted_length_mismatch_rejected_before_compute(monkeypatch):
    async def scenario(_app, client, calls):
        res = await request(client, headers=part_headers(size=len(RAW) + 1))
        assert res.status_code == 503
        assert res.headers["X-Render-Reject-Reason"] == "asset-integrity"
        assert res.headers["Retry-After"] == "1"
        assert res.json()["data"] is None
        assert not calls

    run(monkeypatch, scenario)


def test_correct_manifest_and_legacy_optional(monkeypatch):
    async def scenario(_app, client, calls):
        for headers in (None, part_headers()):
            res = await request(client, headers=headers)
            assert res.status_code == 200
            assert res.json()["code"] == 0
        assert len(calls) == 2
        assert all(assets == {"part": RAW} for _, assets in calls)

    run(monkeypatch, scenario)


@pytest.mark.parametrize(
    "headers",
    [
        {"X-Render-Asset-Sha256": SHA},
        {"X-Render-Asset-Bytes": str(len(RAW))},
        part_headers(sha="g" * 64),
        part_headers(sha=SHA.upper()),
        {"X-Render-Asset-Sha256": SHA, "X-Render-Asset-Bytes": "01"},
        {"X-Render-Asset-Sha256": SHA, "X-Render-Asset-Bytes": "-1"},
        {"X-Render-Asset-Sha256": SHA, "X-Render-Asset-Bytes": "9999999999999999"},
    ],
)
def test_malformed_manifest_rejected_before_compute(monkeypatch, headers):
    async def scenario(_app, client, calls):
        res = await request(client, headers=headers)
        assert res.status_code == 200
        assert res.json()["code"] == 422
        assert "X-Render-Reject-Reason" not in res.headers
        assert not calls

    run(monkeypatch, scenario)


def test_required_manifest_opt_in(monkeypatch):
    monkeypatch.setenv("RENDER_REQUIRE_ASSET_INTEGRITY", "1")

    async def scenario(_app, client, calls):
        res = await request(client)
        assert res.status_code == 200
        assert res.json()["code"] == 422
        assert "X-Render-Reject-Reason" not in res.headers
        assert not calls
        res = await request(client, headers=part_headers())
        assert res.status_code == 200 and res.json()["code"] == 0
        assert len(calls) == 1

    run(monkeypatch, scenario)


def test_diagnostic_logs_no_sensitive_values(monkeypatch, caplog):
    monkeypatch.setenv("RENDER_INGRESS_DIAGNOSTICS", "1")
    caplog.set_level("INFO")

    async def scenario(_app, client, calls):
        res = await request(
            client,
            headers=part_headers(),
            request_headers={"X-Render-Diagnostic-Sequence": "42"},
        )
        assert res.json()["code"] == 0
        assert len(calls) == 1
        assert "render_ingress" in caplog.text
        assert "hash_match=True" in caplog.text
        assert "part_index=0" in caplog.text
        assert "diagnostic_sequence=42" in caplog.text
        for private in (SHA, RAW.decode(), "private-fixture.bin", TOKEN):
            assert private not in caplog.text

    run(monkeypatch, scenario)


def test_duplicate_assertion_rejected(monkeypatch):
    async def scenario(_app, client, calls):
        boundary = "wk-test-part"
        data = (
            (
                f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="part.bin"\r\n'
                f"X-Render-Asset-Sha256: {SHA}\r\nX-Render-Asset-Sha256: {SHA}\r\n"
                f"X-Render-Asset-Bytes: {len(RAW)}\r\n\r\n"
            ).encode()
            + RAW
            + f"\r\n--{boundary}--\r\n".encode()
        )
        response = await client.post(
            "/api/v1/render/rig",
            content=data,
            headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        )
        assert response.json()["code"] == 422
        assert not calls

    run(monkeypatch, scenario)


def test_second_part_corruption_rejects_entire_scene(monkeypatch, caplog):
    import json

    monkeypatch.setenv("RENDER_INGRESS_DIAGNOSTICS", "1")
    caplog.set_level("INFO")

    async def scenario(_app, client, calls):
        nodes = [
            {"id": n, "asset": n, "position": [0, 0, 0], "rotation": [0, 0, 0]}
            for n in ("a", "b")
        ]
        response = await client.post(
            "/api/v1/render/frame",
            data={"options": json.dumps({"nodes": nodes, "view": "front"})},
            files={
                "a": ("first.bin", RAW, "application/octet-stream", part_headers()),
                "b": ("second.bin", b"X" + RAW[1:], "application/octet-stream", part_headers()),
            },
        )
        assert response.status_code == 503 and not calls
        assert "part_index=0" in caplog.text and "hash_match=True" in caplog.text
        assert "part_index=1" in caplog.text and "hash_match=False" in caplog.text
        assert SHA not in caplog.text and "second.bin" not in caplog.text

    run(monkeypatch, scenario)


@pytest.mark.parametrize("correct", [True, False])
def test_whole_body_diagnostic_stream_hash(monkeypatch, caplog, correct):
    monkeypatch.setenv("RENDER_INGRESS_DIAGNOSTICS", "1")
    caplog.set_level("INFO")

    async def scenario(_app, client, calls):
        boundary = "wk-diagnostic-body"
        body = (
            (
                f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="secret.bin"\r\n'
                f"X-Render-Asset-Sha256: {SHA}\r\nX-Render-Asset-Bytes: {len(RAW)}\r\n\r\n"
            ).encode()
            + RAW
            + f"\r\n--{boundary}--\r\n".encode()
        )
        body_sha = hashlib.sha256(body).hexdigest() if correct else "0" * 64

        async def stream():
            for i in range(0, len(body), 7):
                yield body[i : i + 7]

        response = await client.post(
            "/api/v1/render/rig",
            content=stream(),
            headers={
                "Content-Type": f"multipart/form-data; boundary={boundary}",
                "Content-Length": str(len(body)),
                "X-Render-Diagnostic-Sequence": "117",
                "X-Render-Diagnostic-Body-Sha256": body_sha,
            },
        )
        if correct:
            assert response.status_code == 200 and response.json()["code"] == 0
            assert len(calls) == 1
            assert "hash_match=True" in caplog.text
        else:
            assert response.status_code == 503 and not calls
        assert "render_ingress_body" in caplog.text
        assert f"body_hash_match={correct}" in caplog.text
        assert "diagnostic_sequence=117" in caplog.text
        assert body_sha not in caplog.text and SHA not in caplog.text
        assert "secret.bin" not in caplog.text

    run(monkeypatch, scenario)


@pytest.mark.parametrize(
    "headers",
    [
        {"X-Render-Diagnostic-Body-Sha256": SHA},
        {"X-Render-Diagnostic-Sequence": "01"},
        {"X-Render-Diagnostic-Sequence": "1", "X-Render-Diagnostic-Body-Sha256": "g" * 64},
    ],
)
def test_malformed_opt_in_diagnostic_rejected(monkeypatch, headers):
    monkeypatch.setenv("RENDER_INGRESS_DIAGNOSTICS", "1")

    async def scenario(_app, client, calls):
        response = await request(client, request_headers=headers)
        assert response.status_code == 200 and response.json()["code"] == 422
        assert not calls

    run(monkeypatch, scenario)


def test_default_off_does_not_hash_diagnostic_body(monkeypatch, caplog):
    monkeypatch.delenv("RENDER_INGRESS_DIAGNOSTICS", raising=False)
    caplog.set_level("INFO")

    async def scenario(_app, client, calls):
        response = await request(
            client,
            request_headers={
                "X-Render-Diagnostic-Body-Sha256": "invalid-ignored-when-off",
                "X-Render-Diagnostic-Sequence": "invalid-ignored-when-off",
            },
        )
        assert response.json()["code"] == 0 and len(calls) == 1
        assert "render_ingress_body" not in caplog.text
        assert "invalid-ignored-when-off" not in caplog.text

    run(monkeypatch, scenario)


def test_integrity_retry_marker_not_on_other_errors(monkeypatch):
    from workshop_render.scheduling import PinnedWorker

    async def scenario(app, client, calls):
        # Infrastructure failure after native dispatch must not be mislabeled.
        def failed(*_args):
            raise RuntimeError("synthetic internal error")

        monkeypatch.setattr(app, "compute", failed)
        response = await request(client, headers=part_headers())
        assert response.status_code == 503
        assert "X-Render-Reject-Reason" not in response.headers

        # Admission rejection before reading any body is not an integrity mismatch.
        worker = PinnedWorker(capacity=1)
        monkeypatch.setattr(app.app.state, "worker", worker, raising=False)
        try:
            with worker.slot() as slot:
                assert slot.acquired
                busy = await request(client, headers=part_headers())
                assert busy.status_code == 503
                assert busy.headers["Retry-After"] == "1"
                assert "X-Render-Reject-Reason" not in busy.headers
        finally:
            worker.close(lambda: None)
        unauthorized = await client.post(
            "/api/v1/render/rig", headers={"Authorization": "Bearer wrong"}
        )
        assert unauthorized.status_code == 401
        assert "X-Render-Reject-Reason" not in unauthorized.headers

    run(monkeypatch, scenario)
