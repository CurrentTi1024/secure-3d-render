"""Private surface-cut seam checks; real Linux HTTP smoke in benchmarks/."""

import asyncio
import hashlib
import json
import subprocess
import threading
from pathlib import Path

import httpx
import pytest
import trimesh

from workshop_render import surface_edit
from workshop_render.errors import InvalidInput
from workshop_render.scheduling import PinnedWorker


def example_glb():
    return trimesh.creation.box().export(file_type="glb")


def options(data=b"input"):
    return {
        "algorithm": surface_edit.ALGORITHM,
        "sourceSha256": hashlib.sha256(data).hexdigest(),
        "cutterMinM": [-0.1, -0.1, -0.1],
        "cutterMaxM": [0.1, 0.1, 0.1],
        "view": "front",
    }


@pytest.mark.parametrize(
    "change",
    [
        {"sourceSha256": "bad"},
        {"algorithm": "solid-v1"},
        {"view": "orbit"},
        {"cutterMinM": [True, 0, 0]},
        {"cutterMaxM": [0, 0, float("nan")]},
        {"cutterMaxM": [-1, -1, -1]},
        {"cutterMaxM": [21, 1, 1]},
        {"assetId": "untrusted"},
    ],
)
def test_options_fail_closed(change):
    with pytest.raises(InvalidInput):
        surface_edit.validate({**options(), **change}, "surface-cut-preview")


def test_child_timeout_cleans_temp_and_does_not_inherit_secret(monkeypatch):
    monkeypatch.setattr(surface_edit, "enabled", lambda: True)
    monkeypatch.setenv("WORKSHOP_INTERNAL_API_KEY", "must-not-leave-parent")
    dirs = []

    def timeout(args, **kw):
        directory = Path(args[-1])
        dirs.append(directory)
        assert directory.is_dir() and (directory / "source.glb").read_bytes() == b"input"
        assert "WORKSHOP_INTERNAL_API_KEY" not in kw["env"] and kw["close_fds"]
        assert kw["timeout"] == surface_edit.HARD_TIMEOUT_S
        raise subprocess.TimeoutExpired(args, kw["timeout"])

    monkeypatch.setattr(subprocess, "run", timeout)
    with pytest.raises(surface_edit.SurfaceChildUnavailable):
        surface_edit.compute_private("surface-cut-preview", options(), {"file": b"input"})
    assert len(dirs) == 1 and not dirs[0].exists()


def test_source_digest_mismatch_prevents_child(monkeypatch):
    monkeypatch.setattr(surface_edit, "enabled", lambda: True)
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: pytest.fail("child started"))
    with pytest.raises(InvalidInput, match="Source digest mismatch"):
        surface_edit.compute_private("surface-cut-preview", options(), {"file": b"changed"})


def test_derive_mismatch_cleans_temp_and_returns_no_bytes(monkeypatch):
    monkeypatch.setattr(surface_edit, "enabled", lambda: True)
    dirs = []

    def fake(args, **kw):
        directory = Path(args[-1])
        dirs.append(directory)
        derived = example_glb()
        (directory / "derived.glb").write_bytes(derived)
        (directory / "metadata.json").write_text(
            json.dumps(
                {
                    "sourceSha256": options()["sourceSha256"],
                    "derivedSha256": hashlib.sha256(derived).hexdigest(),
                    "sourceFaces": 12,
                    "resultFaces": 20,
                    "anchorCompensationM": [0, 0, 0],
                }
            )
        )
        return subprocess.CompletedProcess(args, 0)

    monkeypatch.setattr(subprocess, "run", fake)
    opts = {k: v for k, v in options().items() if k != "view"}
    opts["expectedDerivedSha256"] = "0" * 64
    with pytest.raises(InvalidInput, match="Preview digest changed"):
        surface_edit.compute_private("surface-cut-derive", opts, {"file": b"input"})
    assert not dirs[0].exists()


def test_cancelled_request_never_releases_native_admission_early():
    worker = PinnedWorker(capacity=1)
    started = threading.Event()
    release = threading.Event()

    def operation():
        started.set()
        release.wait(3)

    async def scenario():
        async def submit():
            with worker.slot(preview=True) as slot:
                assert slot.acquired
                await slot.run(operation)

        task = asyncio.create_task(submit())
        await asyncio.to_thread(started.wait, 1)
        assert started.is_set()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        with worker.slot() as blocked:
            assert not blocked.acquired
        release.set()
        await worker.run_lifecycle(lambda: None)
        with worker.slot() as free:
            assert free.acquired

    try:
        asyncio.run(scenario())
    finally:
        release.set()
        worker.close(lambda: None)


def test_http_gate_auth_before_payload_and_invalid_fields(monkeypatch):
    monkeypatch.setenv("WORKSHOP_INTERNAL_API_KEY", "local-synthetic-token-for-surface-tests")
    from workshop_render import main

    async def scenario():
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=main.app), base_url="http://render"
        ) as c:
            path = "/api/v1/render/surface-cut-preview"
            assert (await c.post(path, json={})).status_code == 401
            auth = {"X-API-Key": main.API_KEY}
            monkeypatch.setattr(surface_edit, "enabled", lambda: False)
            assert (await c.post(path, json={}, headers=auth)).status_code == 404
            monkeypatch.setattr(surface_edit, "enabled", lambda: True)
            monkeypatch.setattr(
                surface_edit, "compute_private", lambda *a: pytest.fail("unexpected compute")
            )
            result = await c.post(
                path,
                data={"options": json.dumps({**options(), "assetId": "bad"})},
                files={"file": ("source.glb", b"input")},
                headers=auth,
            )
            assert result.json()["code"] == 422
            result = await c.post(
                path,
                data={"options": json.dumps(options())},
                files={"file": ("source.glb", b"input"), "other": ("x", b"x")},
                headers=auth,
            )
            assert result.json()["code"] == 422
            assert (
                await c.post("/api/v1/render/solid-box", json={}, headers=auth)
            ).status_code == 404

    asyncio.run(scenario())


def test_capability_contract_has_no_cutter_or_view():
    o = {k: options()[k] for k in ("algorithm", "sourceSha256")}
    surface_edit.validate(o, "surface-cut-capability")
    with pytest.raises(InvalidInput):
        surface_edit.validate({**o, "view": "front"}, "surface-cut-capability")


def test_capability_child_returns_metadata_without_derived_file(monkeypatch):
    monkeypatch.setattr(surface_edit, "enabled", lambda: True)
    o = {k: options()[k] for k in ("algorithm", "sourceSha256")}
    dirs = []
    expected = {
        **o,
        "sourceFaces": 12,
        "boundsMinM": [-1.0, -1.0, 0.0],
        "boundsMaxM": [1.0, 1.0, 2.0],
    }

    def fake(args, **kw):
        directory = Path(args[-1])
        dirs.append(directory)
        (directory / "metadata.json").write_text(json.dumps(expected))
        assert not (directory / "derived.glb").exists()
        return subprocess.CompletedProcess(args, 0)

    monkeypatch.setattr(subprocess, "run", fake)
    assert (
        surface_edit.compute_private("surface-cut-capability", o, {"file": b"input"})
        == expected
    )
    assert not dirs[0].exists()


def test_iso_accepted_only_as_review_view_not_cutter_or_derive_option():
    o = {**options(), "view": "iso"}
    surface_edit.validate(o, "surface-cut-preview")
    derive = {k: v for k, v in o.items() if k != "view"}
    derive["expectedDerivedSha256"] = "0" * 64
    surface_edit.validate(derive, "surface-cut-derive")
    with pytest.raises(InvalidInput):
        surface_edit.validate({**derive, "view": "iso"}, "surface-cut-derive")


@pytest.mark.parametrize(
    "case", ["valid", "missing", "wrong-dimensions", "bad-signature", "over-cap"]
)
def test_required_png_pair_validated_and_capped(monkeypatch, case):
    import base64
    import io

    from PIL import Image

    monkeypatch.setattr(surface_edit, "enabled", lambda: True)

    def png(size, color):
        b = io.BytesIO()
        Image.new("RGB", size, color).save(b, format="PNG")
        return b.getvalue()

    after = png((1000, 700), "blue")
    before = png((1000, 700), "red")
    if case == "over-cap":
        monkeypatch.setattr(surface_edit, "MAX_PNG_PAIR", len(after) + len(before) - 1)
    if case == "wrong-dimensions":
        before = png((10, 10), "red")
    if case == "bad-signature":
        before = b"invalid PNG"

    def fake(args, **kw):
        directory = Path(args[-1])
        derived = example_glb()
        (directory / "derived.glb").write_bytes(derived)
        (directory / "metadata.json").write_text(
            json.dumps(
                {
                    "sourceSha256": options()["sourceSha256"],
                    "derivedSha256": hashlib.sha256(derived).hexdigest(),
                    "sourceFaces": 12,
                    "resultFaces": 20,
                    "anchorCompensationM": [0, 0, 0],
                }
            )
        )
        (directory / "preview.png").write_bytes(after)
        if case != "missing":
            (directory / "source-preview.png").write_bytes(before)
        return subprocess.CompletedProcess(args, 0)

    monkeypatch.setattr(subprocess, "run", fake)
    if case == "over-cap":
        with pytest.raises(InvalidInput, match="PNG pair exceeds limit"):
            surface_edit.compute_private("surface-cut-preview", options(), {"file": b"input"})
    elif case != "valid":
        with pytest.raises(surface_edit.SurfaceChildUnavailable):
            surface_edit.compute_private("surface-cut-preview", options(), {"file": b"input"})
    else:
        result = surface_edit.compute_private(
            "surface-cut-preview", options(), {"file": b"input"}
        )
        assert base64.b64decode(result["sourcePreviewPng"]) == before
        assert base64.b64decode(result["previewPng"]) == after
        assert "data" not in result


def test_invalid_derived_binary_rejected_even_with_matching_digest(monkeypatch):
    monkeypatch.setattr(surface_edit, "enabled", lambda: True)
    forged = b"not a GLB"
    digest = hashlib.sha256(forged).hexdigest()

    def fake(args, **kw):
        directory = Path(args[-1])
        (directory / "derived.glb").write_bytes(forged)
        (directory / "metadata.json").write_text(
            json.dumps(
                {
                    "sourceSha256": options()["sourceSha256"],
                    "derivedSha256": digest,
                    "sourceFaces": 12,
                    "resultFaces": 20,
                    "anchorCompensationM": [0, 0, 0],
                }
            )
        )
        return subprocess.CompletedProcess(args, 0)

    monkeypatch.setattr(subprocess, "run", fake)
    opts = {k: v for k, v in options().items() if k != "view"}
    opts["expectedDerivedSha256"] = digest
    with pytest.raises(surface_edit.SurfaceChildUnavailable, match="Invalid surface child GLB"):
        surface_edit.compute_private("surface-cut-derive", opts, {"file": b"input"})


def test_surface_routes_enforce_existing_part_integrity_and_no_retry_on_business(monkeypatch):
    monkeypatch.setenv("RENDER_REQUIRE_ASSET_INTEGRITY", "1")
    monkeypatch.setenv("WORKSHOP_INTERNAL_API_KEY", "local-synthetic-token-for-surface-tests")
    monkeypatch.setattr(surface_edit, "enabled", lambda: True)
    from workshop_render import main

    data = example_glb()
    opts = options(data)
    called = []

    def compute(action, options, payloads):
        called.append((action, options, payloads))
        raise InvalidInput("Source digest mismatch")

    monkeypatch.setattr(surface_edit, "compute_private", compute)

    async def scenario():
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=main.app), base_url="http://render"
        ) as client:
            auth = {"X-API-Key": main.API_KEY}
            path = "/api/v1/render/surface-cut-preview"
            common = dict(data={"options": json.dumps(opts)}, headers=auth)
            missing = await client.post(path, files={"file": ("source.glb", data)}, **common)
            assert missing.json()["code"] == 422 and not called
            part = {"X-Render-Asset-Bytes": str(len(data)), "X-Render-Asset-SHA256": "0" * 64}
            bad = await client.post(
                path, files={"file": ("source.glb", data, "model/gltf-binary", part)}, **common
            )
            assert (
                bad.status_code == 503
                and bad.headers["x-render-reject-reason"] == "asset-integrity"
            )
            assert not called
            part["X-Render-Asset-SHA256"] = hashlib.sha256(data).hexdigest()
            mismatch = await client.post(
                path, files={"file": ("source.glb", data, "model/gltf-binary", part)}, **common
            )
            assert mismatch.status_code == 200 and mismatch.json()["code"] == 422
            assert "x-render-reject-reason" not in mismatch.headers and len(called) == 1

    asyncio.run(scenario())


@pytest.mark.parametrize("limit", ["0", "1000001", "-1", "1e6", "99999999", "１"])
def test_invalid_deployment_face_limit_fails_closed(monkeypatch, limit):
    monkeypatch.setenv("GLB_SURFACE_MAX_FACES", limit)
    with pytest.raises(RuntimeError, match="Invalid GLB_SURFACE_MAX_FACES"):
        surface_edit.face_limit()


def test_output_absolute_limit_never_exceeds_exact_render_and_configuration(monkeypatch):
    monkeypatch.delenv("GLB_SURFACE_MAX_FACES", raising=False)
    assert surface_edit.face_limit() == 1_000_000
    monkeypatch.setenv("GLB_SURFACE_MAX_FACES", "250000")
    assert surface_edit.face_limit() == 250000
    assert surface_edit.output_face_limit(250000) == 550000
    monkeypatch.setenv("GLB_SURFACE_MAX_FACES", "1000000")
    assert surface_edit.face_limit() == 1000000
    assert surface_edit.output_face_limit(1000000) == 1000000
    assert surface_edit.output_face_limit(10000) == 100000


def test_feature_gate_requires_opt_in_linux_finite_memory_and_one_slot(monkeypatch, tmp_path):
    path = tmp_path / "memory.max"
    monkeypatch.setattr(surface_edit, "CGROUP_MEMORY_PATHS", (path,))
    monkeypatch.setattr(surface_edit.sys, "platform", "linux")
    monkeypatch.setenv("WORKER_MAX_INFLIGHT", "1")
    monkeypatch.delenv("GLB_SURFACE_EDIT", raising=False)
    path.write_text(str(2 * 1024**3))
    assert not surface_edit.enabled()
    monkeypatch.setenv("GLB_SURFACE_EDIT", "1")
    assert surface_edit.enabled()
    for value in ("max", str(1024**3), str(2**62), "garbage"):
        path.write_text(value)
        assert not surface_edit.enabled()
    path.write_text(str(2 * 1024**3))
    monkeypatch.setenv("WORKER_MAX_INFLIGHT", "2")
    assert not surface_edit.enabled()
