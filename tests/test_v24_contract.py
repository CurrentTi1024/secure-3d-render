"""V2.4 raw transport, exact frame replay, and native admission regressions."""
import asyncio
import io
import json
import struct
import threading
from zipfile import ZipFile

import httpx
import numpy as np
import pytest

from workshop_render.geometry import urdf
from workshop_render.geometry.glb import inspect_glb
from workshop_render.renderer import pixel_coordinates
from workshop_render.samples import fixture
from workshop_render.scheduling import PinnedWorker
from workshop_render.strict_json import strict_loads


def test_strict_json_scalars_and_numbers():
    assert strict_loads(b'{"name":"\\ud83d\\ude00"}') == {"name": "\U0001f600"}
    for source in (b'{"a":1,"a":2}', b'{"a":1e999}', b'{"a":"\\ud800"}', b'"\xff"'):
        with pytest.raises((ValueError, UnicodeError)):
            strict_loads(source)


def test_pixel_edge_coordinates():
    assert pixel_coordinates(0, 0, 1000, 700) == (0, 699)
    assert pixel_coordinates(1, 1, 1000, 700) == (999, 0)
    assert pixel_coordinates(.5, .5, 1000, 700) == (500, 349)


def test_raw_transport_and_exact_frame(monkeypatch):
    monkeypatch.setenv("WORKER_TOKEN", "local-synthetic-token-for-worker-tests")
    from workshop_render import main
    raw = fixture("block")
    options = {"nodes": [{"id": "box", "asset": "a", "position": [0, 0, 0],
                           "rotation": [0, 0, 0]}], "view": "front"}
    async def exercise():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app),
            base_url="http://local", headers={"Authorization": "Bearer " + main.TOKEN}) as c:
            path = "/api/v1/render/frame"
            def body(metadata):
                return (b'--x\r\nContent-Disposition: form-data; name="options"\r\n\r\n'
                        + metadata + b'\r\n--x\r\nContent-Disposition: form-data; name="a"; filename="a.glb"'
                        + b'\r\nContent-Type: application/octet-stream\r\n\r\n' + raw + b'\r\n--x--\r\n')
            headers = {"content-type": "multipart/form-data; boundary=x"}
            valid = body(json.dumps(options).encode())
            for invalid in (valid[:-6], valid+b"trailing", body(b'{"name":"\xff"}'),
                            body(b'{"name":"\\ud800"}'), body(b'{"name":1e999}')):
                r = await c.post(path, content=invalid, headers=headers)
                assert r.status_code == 400, r.text
            assert (await c.post(path+"?q=1", content=valid, headers=headers)).status_code == 400
            data = (await c.post(path, content=valid, headers=headers)).json()["data"]
            assert data["approximate"] is False and data["originalTriangles"] == data["renderedTriangles"] == 12
            options["points"] = [[.5, .5]]
            rejected = await c.post(path, content=body(json.dumps(options).encode()), headers=headers)
            assert rejected.json()["code"] == 422
            options.update(span=data["span"], center=data["center"])
            selected = (await c.post(path, content=body(json.dumps(options).encode()), headers=headers)).json()["data"]
            assert selected["selected"] == "box" and "originalTriangles" not in selected
    asyncio.run(exercise())


def test_native_timeout_does_not_release_permit_and_readiness_recovers(monkeypatch):
    monkeypatch.setenv("WORKER_COMPUTE_TIMEOUT", "0.02")
    monkeypatch.setenv("WORKER_STALL_TIMEOUT", "0.04")
    worker = PinnedWorker(1)
    started, release = threading.Event(), threading.Event()
    def slow():
        started.set()
        assert release.wait(2)
    async def exercise():
        with worker.slot() as slot:
            assert slot.acquired
            task = asyncio.create_task(slot.run(slow))
            assert await asyncio.to_thread(started.wait, 1)
            with pytest.raises(TimeoutError):
                await asyncio.wait_for(task, .02)
        with worker.slot() as busy:
            assert not busy.acquired
        await asyncio.sleep(.05)
        assert not worker.ready
        release.set()
        for _ in range(100):
            if worker.ready:
                break
            await asyncio.sleep(.01)
        assert worker.ready
    try:
        asyncio.run(exercise())
    finally:
        release.set()
        worker.close(lambda: None)


@pytest.mark.parametrize("name", ["../x", "/a", "a/../x", "a//x", "a\\x", "nested.zip"])
def test_zip_path_rejection(name):
    stream = io.BytesIO()
    with ZipFile(stream, "w") as archive:
        archive.writestr("model.urdf", b"<robot/>")
        archive.writestr(name, b"x")
    with pytest.raises(ValueError):
        raw = stream.getvalue()
        if "\\" in name:
            raw = raw.replace(b"a/x", b"a\\x")
        urdf.bundle(raw)


def test_native_nonuniform_prismatic_frame_and_forward_kinematics():
    from defusedxml.ElementTree import fromstring
    root = fromstring(b"""<robot name="fixture">
      <link name="base"/><link name="arm"/><link name="tool"/>
      <joint name="turn" type="revolute"><parent link="base"/><child link="arm"/>
        <origin xyz="1 0 0"/><axis xyz="0 0 1"/><limit lower="-3" upper="3"/></joint>
      <joint name="slide" type="prismatic"><parent link="arm"/><child link="tool"/>
        <origin xyz="0 1 0"/><axis xyz="1 0 0"/><limit lower="0" upper="1"/></joint>
    </robot>""")
    world, _, _ = urdf.poses(root, {"turn": np.pi / 2, "slide": .5}, np.array([2., 3., 4.]))
    # Device axes: ROS +X -> world +X and ROS +Y -> world -Z.
    # The arm rotates around ROS Z; authored Y offset therefore points -X.
    # With nonuniform calibration in neutral axes, offset 4 and slide 1,
    # resulting tool translation (-2, 0, -1) in world coordinates.
    assert world["arm"][:3, 3] == pytest.approx([2, 0, 0])
    assert world["tool"][:3, 3] == pytest.approx([-2, 0, -1], abs=1e-9)
    assert world["tool"][:3, :3].T @ world["tool"][:3, :3] == pytest.approx(np.eye(3))


def test_glb_accessor_bounds_rejected_before_native_decode():
    glb = fixture("block")
    size = struct.unpack_from("<I", glb, 12)[0]
    document = json.loads(glb[20:20+size])
    document["accessors"][0]["byteOffset"] = 999_999_999
    metadata = json.dumps(document, separators=(",", ":")).encode()
    metadata += b" " * (-len(metadata) % 4)
    suffix = glb[20+size:]
    malformed = struct.pack("<4sIII4s", b"glTF", 2, 20+len(metadata)+len(suffix),
                            len(metadata), b"JSON") + metadata + suffix
    with pytest.raises(ValueError):
        inspect_glb(malformed)


@pytest.mark.parametrize(("window", "driver", "expected"), [
    ("vtkOSOpenGLRenderWindow", "llvmpipe (LLVM 15.0)", "llvmpipe"),
    ("vtkEGLRenderWindow", "ANGLE SwiftShader Device", "software"),
    ("vtkEGLRenderWindow", "NVIDIA GeForce RTX 4070", "gpu"),
    ("vtkEGLRenderWindow", "Unknown virtual renderer", "unknown"),
])
def test_backend_classification_and_gpu_fallback(monkeypatch, window, driver, expected):
    from workshop_render import runtime
    assert runtime.classify_backend(window, driver) == expected
    class Capability:
        def ReportCapabilities(self):
            return "OpenGL renderer string: " + driver
        def GetClassName(self):
            return window
    monkeypatch.setattr(runtime.renderer, "render", lambda *a: {})
    monkeypatch.setattr(runtime.renderer, "current_window", Capability)
    assert runtime.warm_worker("auto") == expected
    if expected == "gpu":
        assert runtime.warm_worker("gpu") == "gpu"
    else:
        with pytest.raises(RuntimeError, match="verified hardware"):
            runtime.warm_worker("gpu")
