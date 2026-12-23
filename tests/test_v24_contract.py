"""V2.4 raw transport, exact frame replay, and native admission regressions."""
import asyncio
import io
import json
import threading
from zipfile import ZipFile

import httpx
import pytest

from workshop_render.geometry import urdf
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
