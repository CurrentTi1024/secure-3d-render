import base64
import io
from zipfile import ZipFile

import numpy as np
import pytest
import trimesh as tm
from PIL import Image

from workshop_render.geometry.glb import binary, read
from workshop_render.geometry.proxy import build, count, optional_proxy
from workshop_render.geometry.urdf import convert
from workshop_render.samples import fixture


def test_lightweight_and_fallback(monkeypatch):
    data = fixture("block")
    assert not build(read(data), len(data))

    def fail(*args):
        raise ValueError("unsupported")

    monkeypatch.setattr("workshop_render.geometry.proxy.build", fail)
    assert not optional_proxy(read(data), len(data))


@pytest.mark.parametrize("ext", ["stl", "obj"])
def test_robot_mesh_proxy(ext):
    mesh = tm.creation.icosphere(5)
    buf = io.BytesIO()
    with ZipFile(buf, "w") as z:
        z.writestr("body." + ext, mesh.export(file_type=ext))
        z.writestr(
            "model.urdf",
            f'<robot name="arm"><link name="body"><visual><geometry>'
            f'<mesh filename="body.{ext}"/></geometry></visual></link></robot>',
        )
    data = convert(buf.getvalue())
    original = read(data)
    info = build(original, len(data))
    reduced = read(base64.b64decode(info["proxy"]))
    assert count(original) == 20480
    assert count(reduced) == info["proxyFaces"] <= 10240
    assert np.allclose(original.bounds, reduced.bounds, atol=0.01)


def test_texture_and_uv():
    mesh = tm.creation.icosphere(5)
    uv = (mesh.vertices[:, :2] + 1) / 2
    mesh.visual = tm.visual.TextureVisuals(uv=uv, image=Image.new("RGB", (2048, 1024), "red"))
    data = binary(mesh.scene())
    scene = read(data)
    result = build(scene, len(data))
    reduced = read(base64.b64decode(result["proxy"]))
    m = next(iter(reduced.geometry.values()))
    assert m.visual.material.baseColorTexture.size == (512, 256)
    assert next(iter(scene.geometry.values())).visual.material.baseColorTexture.size == (
        2048,
        1024,
    )
    assert np.allclose(m.visual.uv, (m.vertices[:, :2] + 1) / 2, atol=1e-6)
    assert count(reduced) < count(scene)
