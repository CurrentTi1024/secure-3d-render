"""Private surface-cut seam checks; real Linux HTTP smoke in benchmarks/."""
import asyncio
import hashlib
import json
import subprocess
import threading
from pathlib import Path

import httpx
import pytest

from workshop_render import surface_edit
from workshop_render.errors import InvalidInput
from workshop_render.scheduling import PinnedWorker


def options(data=b"input"):
    return {"algorithm":surface_edit.ALGORITHM,"sourceSha256":hashlib.sha256(data).hexdigest(),
            "cutterMinM":[-.1,-.1,-.1],"cutterMaxM":[.1,.1,.1],"view":"front"}


@pytest.mark.parametrize("change",[
    {"sourceSha256":"bad"},{"algorithm":"solid-v1"},{"view":"orbit"},
    {"cutterMinM":[True,0,0]},{"cutterMaxM":[0,0,float("nan")]},
    {"cutterMaxM":[-1,-1,-1]},{"cutterMaxM":[21,1,1]},{"assetId":"untrusted"},
])
def test_options_fail_closed(change):
    with pytest.raises(InvalidInput):
        surface_edit.validate({**options(),**change},"surface-cut-preview")


def test_child_timeout_cleans_temp_and_does_not_inherit_secret(monkeypatch):
    monkeypatch.setattr(surface_edit,"enabled",lambda:True)
    monkeypatch.setenv("WORKER_TOKEN","must-not-leave-parent")
    dirs=[]
    def timeout(args,**kw):
        directory=Path(args[-1])
        dirs.append(directory)
        assert directory.is_dir() and (directory/"source.glb").read_bytes()==b"input"
        assert "WORKER_TOKEN" not in kw["env"] and kw["close_fds"]
        assert kw["timeout"]==surface_edit.HARD_TIMEOUT_S
        raise subprocess.TimeoutExpired(args,kw["timeout"])
    monkeypatch.setattr(subprocess,"run",timeout)
    with pytest.raises(surface_edit.SurfaceChildUnavailable):
        surface_edit.compute_private("surface-cut-preview",options(),{"file":b"input"})
    assert len(dirs)==1 and not dirs[0].exists()


def test_source_digest_mismatch_prevents_child(monkeypatch):
    monkeypatch.setattr(surface_edit,"enabled",lambda:True)
    monkeypatch.setattr(subprocess,"run",lambda *a,**k:pytest.fail("child started"))
    with pytest.raises(InvalidInput,match="Source digest mismatch"):
        surface_edit.compute_private("surface-cut-preview",options(),{"file":b"changed"})


def test_derive_mismatch_cleans_temp_and_returns_no_bytes(monkeypatch):
    monkeypatch.setattr(surface_edit,"enabled",lambda:True)
    dirs=[]
    def fake(args,**kw):
        directory=Path(args[-1])
        dirs.append(directory)
        (directory/"derived.glb").write_bytes(b"derived")
        (directory/"metadata.json").write_text(json.dumps({
            "sourceSha256":options()["sourceSha256"],
            "derivedSha256":hashlib.sha256(b"derived").hexdigest(),
            "sourceFaces":12,"resultFaces":20,"anchorCompensationM":[0,0,0],
        }))
        return subprocess.CompletedProcess(args,0)
    monkeypatch.setattr(subprocess,"run",fake)
    opts={k:v for k,v in options().items() if k!="view"}
    opts["expectedDerivedSha256"]="0"*64
    with pytest.raises(InvalidInput,match="Preview digest changed"):
        surface_edit.compute_private("surface-cut-derive",opts,{"file":b"input"})
    assert not dirs[0].exists()


def test_cancelled_request_never_releases_native_admission_early():
    worker=PinnedWorker(capacity=1)
    started=threading.Event()
    release=threading.Event()
    def operation():
        started.set()
        release.wait(3)
    async def scenario():
        async def submit():
            with worker.slot(preview=True) as slot:
                assert slot.acquired
                await slot.run(operation)
        task=asyncio.create_task(submit())
        await asyncio.to_thread(started.wait,1)
        assert started.is_set()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        with worker.slot() as blocked:
            assert not blocked.acquired
        release.set()
        await worker.run_lifecycle(lambda:None)
        with worker.slot() as free:
            assert free.acquired
    try:
        asyncio.run(scenario())
    finally:
        release.set()
        worker.close(lambda:None)


def test_http_gate_auth_before_payload_and_invalid_fields(monkeypatch):
    monkeypatch.setenv("WORKER_TOKEN","local-synthetic-token-for-surface-tests")
    from workshop_render import main
    async def scenario():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app),
                                     base_url="http://render") as c:
            path="/api/v1/render/surface-cut-preview"
            assert (await c.post(path,json={})).status_code==401
            auth={"Authorization":"Bearer "+main.TOKEN}
            monkeypatch.setattr(surface_edit,"enabled",lambda:False)
            assert (await c.post(path,json={},headers=auth)).status_code==404
            monkeypatch.setattr(surface_edit,"enabled",lambda:True)
            monkeypatch.setattr(surface_edit,"compute_private",lambda *a:pytest.fail("unexpected compute"))
            result=await c.post(path,data={"options":json.dumps({**options(),"assetId":"bad"})},
                                files={"file":("source.glb",b"input")},headers=auth)
            assert result.json()["code"]==422
            result=await c.post(path,data={"options":json.dumps(options())},
                                files={"file":("source.glb",b"input"),"other":("x",b"x")},headers=auth)
            assert result.json()["code"]==422
            assert (await c.post("/api/v1/render/solid-box",json={},headers=auth)).status_code==404
    asyncio.run(scenario())


def test_capability_contract_has_no_cutter_or_view():
    o={k:options()[k] for k in ("algorithm","sourceSha256")}
    surface_edit.validate(o,"surface-cut-capability")
    with pytest.raises(InvalidInput):
        surface_edit.validate({**o,"view":"front"},"surface-cut-capability")


def test_capability_child_returns_metadata_without_derived_file(monkeypatch):
    monkeypatch.setattr(surface_edit,"enabled",lambda:True)
    o={k:options()[k] for k in ("algorithm","sourceSha256")}
    dirs=[]
    expected={**o,"sourceFaces":12,"boundsMinM":[-1.,-1.,0.],"boundsMaxM":[1.,1.,2.]}
    def fake(args,**kw):
        directory=Path(args[-1])
        dirs.append(directory)
        (directory/"metadata.json").write_text(json.dumps(expected))
        assert not (directory/"derived.glb").exists()
        return subprocess.CompletedProcess(args,0)
    monkeypatch.setattr(subprocess,"run",fake)
    assert surface_edit.compute_private("surface-cut-capability",o,{"file":b"input"})==expected
    assert not dirs[0].exists()

def test_iso_accepted_only_as_review_view_not_cutter_or_derive_option():
    o={**options(),"view":"iso"}
    surface_edit.validate(o,"surface-cut-preview")
    derive={k:v for k,v in o.items() if k!="view"}
    derive["expectedDerivedSha256"]="0"*64
    surface_edit.validate(derive,"surface-cut-derive")
    with pytest.raises(InvalidInput):
        surface_edit.validate({**derive,"view":"iso"},"surface-cut-derive")

@pytest.mark.parametrize("case",["valid","missing","wrong-dimensions","bad-signature","over-cap"])
def test_required_png_pair_validated_and_capped(monkeypatch,case):
    import base64
    import io

    from PIL import Image
    monkeypatch.setattr(surface_edit,"enabled",lambda:True)
    def png(size,color):
        b=io.BytesIO()
        Image.new("RGB",size,color).save(b,format="PNG")
        return b.getvalue()
    after=png((1000,700),"blue")
    before=png((1000,700),"red")
    if case=="over-cap":
        monkeypatch.setattr(surface_edit,"MAX_PNG_PAIR",len(after)+len(before)-1)
    if case=="wrong-dimensions":
        before=png((10,10),"red")
    if case=="bad-signature":
        before=b"invalid PNG"
    def fake(args,**kw):
        directory=Path(args[-1])
        (directory/"derived.glb").write_bytes(b"derived")
        (directory/"metadata.json").write_text(json.dumps({
            "sourceSha256":options()["sourceSha256"],
            "derivedSha256":hashlib.sha256(b"derived").hexdigest(),
            "sourceFaces":12,"resultFaces":20,"anchorCompensationM":[0,0,0],
        }))
        (directory/"preview.png").write_bytes(after)
        if case!="missing":
            (directory/"source-preview.png").write_bytes(before)
        return subprocess.CompletedProcess(args,0)
    monkeypatch.setattr(subprocess,"run",fake)
    if case=="over-cap":
        with pytest.raises(InvalidInput,match="PNG pair exceeds limit"):
            surface_edit.compute_private("surface-cut-preview",options(),{"file":b"input"})
    elif case!="valid":
        with pytest.raises(surface_edit.SurfaceChildUnavailable):
            surface_edit.compute_private("surface-cut-preview",options(),{"file":b"input"})
    else:
        result=surface_edit.compute_private("surface-cut-preview",options(),{"file":b"input"})
        assert base64.b64decode(result["sourcePreviewPng"])==before
        assert base64.b64decode(result["previewPng"])==after
        assert "data" not in result


def test_dense_profile_is_explicit_and_unknown_profile_fails_closed(monkeypatch):
    monkeypatch.setenv("GLB_SURFACE_EDIT", "1")
    monkeypatch.setattr(surface_edit.sys, "platform", "linux")
    monkeypatch.delenv("GLB_SURFACE_EDIT_PROFILE", raising=False)
    assert surface_edit.enabled()
    assert surface_edit.profile_limits().source_faces == 10_000
    monkeypatch.setenv("GLB_SURFACE_EDIT_PROFILE", "dense-100k")
    assert surface_edit.enabled()
    assert surface_edit.profile_limits() == surface_edit.SurfaceLimits(100_000, 150_000, 4_000)
    monkeypatch.setenv("GLB_SURFACE_EDIT_PROFILE", "100000000")
    assert not surface_edit.enabled()
    with pytest.raises(InvalidInput):
        surface_edit.profile_limits()
    monkeypatch.setenv("GLB_SURFACE_EDIT", "0")
    monkeypatch.setenv("GLB_SURFACE_EDIT_PROFILE", "dense-100k")
    assert not surface_edit.enabled()


def test_output_regular_file_only_without_symlinks_or_hardlinks_or_fifos(tmp_path):
    import os
    import sys

    if sys.platform != "linux":
        pytest.skip("Linux candidate only")
    work = tmp_path / "work"
    work.mkdir()
    outside = tmp_path / "outside"
    outside.write_bytes(b"not-a-worker-result")
    result = work / "result"
    fd = os.open(work, os.O_RDONLY | os.O_DIRECTORY)
    try:
        result.write_bytes(b"valid")
        assert surface_edit._read_bounded(result, 100, directory_fd=fd) == b"valid"
        result.unlink()
        result.symlink_to(outside)
        with pytest.raises(surface_edit.SurfaceChildUnavailable):
            surface_edit._read_bounded(result, 100, directory_fd=fd)
        result.unlink()
        os.link(outside, result)
        with pytest.raises(surface_edit.SurfaceChildUnavailable):
            surface_edit._read_bounded(result, 100, directory_fd=fd)
        result.unlink()
        os.mkfifo(result)
        with pytest.raises(surface_edit.SurfaceChildUnavailable):
            surface_edit._read_bounded(result, 100, directory_fd=fd)
        result.unlink()
        result.write_bytes(b"original-dir")
        work.rename(tmp_path / "old")
        work.mkdir()
        result.write_bytes(b"replacement-dir")
        assert surface_edit._read_bounded(result, 100, directory_fd=fd) == b"original-dir"
    finally:
        os.close(fd)


def _png_chunk(name, payload):
    import struct
    import zlib

    return (struct.pack(">I4s", len(payload), name) + payload
            + struct.pack(">I", zlib.crc32(name + payload)))


def _minimal_png(raw):
    import struct
    import zlib

    return (b"\x89PNG\r\n\x1a\n" + _png_chunk(b"IHDR", struct.pack(">IIBBBBB", 1000,700,8,2,0,0,0))
            + _png_chunk(b"IDAT", zlib.compress(raw)) + _png_chunk(b"IEND", b""))


def test_strict_png_rejects_hidden_payloads_and_oversized_raster():
    import zlib

    rows = bytes(3001 * 700)
    valid = _minimal_png(rows)
    surface_edit._validate_png(valid)
    for invalid in [
        valid + b"hidden trailing content",
        valid[:33] + _png_chunk(b"tEXt", b"hidden\0metadata") + valid[33:],
        _minimal_png(rows + b"x"),
        _minimal_png(rows[:-1]),
        _minimal_png(b"\x05" + rows[1:]),
        (valid[:33] + _png_chunk(b"IDAT", zlib.compress(rows) + zlib.compress(b"hidden"))
         + _png_chunk(b"IEND", b"")),
        valid[:-1] + bytes([valid[-1] ^ 1]),
    ]:
        with pytest.raises(surface_edit.SurfaceChildUnavailable):
            surface_edit._validate_png(invalid)


@pytest.mark.parametrize("action", ["surface-cut-capability","surface-cut-preview","surface-cut-derive"])
def test_private_surface_multipart_requires_and_verifies_integrity(monkeypatch,action):
    monkeypatch.setenv("WORKER_TOKEN","local-synthetic-token-for-surface-tests")
    monkeypatch.setenv("RENDER_REQUIRE_ASSET_INTEGRITY","1")
    from starlette.responses import Response

    from workshop_render import main

    monkeypatch.setattr(surface_edit,"enabled",lambda:True)
    accepted=[]
    def checked(action, opts, payloads):
        accepted.append((action,payloads))
        if action=="surface-cut-derive":
            return Response(b"glTF-synthetic-test-result",media_type="model/gltf-binary")
        return {"accepted":True}
    monkeypatch.setattr(surface_edit,"compute_private",checked)
    source=b"input"
    correct={"X-Render-Asset-Sha256":hashlib.sha256(source).hexdigest(),
             "X-Render-Asset-Bytes":str(len(source))}
    opts=options(source)
    if action=="surface-cut-capability":
        opts={k:opts[k] for k in ("algorithm","sourceSha256")}
    elif action=="surface-cut-derive":
        opts.pop("view")
        opts["expectedDerivedSha256"]="0"*64

    async def scenario():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app),
            base_url="http://render", headers={"Authorization":"Bearer "+main.TOKEN}) as client:
            path="/api/v1/render/"+action
            async def submit(value,manifest=None):
                file=("source.glb",value,"model/gltf-binary")
                if manifest is not None:
                    file=(*file,manifest)
                return await client.post(path,data={"options":json.dumps(opts)},files={"file":file})
            missing=await submit(source)
            assert missing.status_code==200 and missing.json()["code"]==422 and not accepted
            assert "X-Render-Reject-Reason" not in missing.headers
            corrupt=await submit(b"Input",correct)
            assert corrupt.status_code==503 and corrupt.json()["code"]==503 and not accepted
            assert corrupt.headers["Retry-After"]=="1"
            assert corrupt.headers["X-Render-Reject-Reason"]=="asset-integrity"
            invalid=await submit(source,{**correct,"X-Render-Asset-Bytes":"01"})
            assert invalid.json()["code"]==422 and not accepted
            assert "X-Render-Reject-Reason" not in invalid.headers
            good=await submit(source,correct)
            assert good.status_code==200
            if action=="surface-cut-derive":
                assert good.headers["content-type"]=="model/gltf-binary"
            else:
                assert good.json()["code"]==0
            assert accepted==[(action,{"file":source})]
            assert "X-Render-Reject-Reason" not in good.headers
            # The private child was dispatched with actual verified bytes.
            # Any subsequent child failure must not be labelled precompute.
            def unavailable(*_):
                raise surface_edit.SurfaceChildUnavailable("synthetic child")
            monkeypatch.setattr(surface_edit,"compute_private",unavailable)
            child=await submit(source,correct)
            assert child.status_code==503
            assert child.headers["Retry-After"]=="1"
            assert "X-Render-Reject-Reason" not in child.headers
            def invalid_digest(*_):
                raise InvalidInput("Source digest mismatch")
            monkeypatch.setattr(surface_edit,"compute_private",invalid_digest)
            invalid_child=await submit(source,correct)
            assert invalid_child.status_code==200 and invalid_child.json()["code"]==422
            assert "X-Render-Reject-Reason" not in invalid_child.headers
    asyncio.run(scenario())


def test_required_integrity_does_not_enable_surface_routes(monkeypatch):
    monkeypatch.setenv("WORKER_TOKEN","local-synthetic-token-for-surface-tests")
    monkeypatch.setenv("RENDER_REQUIRE_ASSET_INTEGRITY","1")
    monkeypatch.delenv("GLB_SURFACE_EDIT",raising=False)
    from workshop_render import main

    async def scenario():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app),
            base_url="http://render", headers={"Authorization":"Bearer "+main.TOKEN}) as client:
            for action in surface_edit.ACTIONS:
                result=await client.post("/api/v1/render/"+action,json={})
                assert result.status_code==404
                assert "X-Render-Reject-Reason" not in result.headers
    asyncio.run(scenario())
