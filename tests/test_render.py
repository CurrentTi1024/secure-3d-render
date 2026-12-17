import base64
import io

import numpy as np
import pytest
from PIL import Image

from workshop_render.geometry.glb import binary, inspect_glb, posed, read, resized
from workshop_render.renderer import render
from workshop_render.samples import fixture


def test_resize_under_rotation():
    m = read(fixture("arm"))
    t = read(resized(m, [700, 800, 900]))
    assert np.allclose(t.extents, [0.7, 0.8, 0.9])
    assert np.allclose(read(resized(t, [700, 800, 900])).extents, t.extents)
    assert abs(t.bounds[0, 1]) < 1e-6


def test_roundtrip():
    m = read(fixture("block"))

    def part(id, x):
        return ({"id": id, "position": [x, 0, 0], "rotation": [0, 90, 0]}, m)

    s = posed([part("aaa", 0), part("bbb", 2000)])
    out = read(binary(s))
    assert np.allclose(out.extents, [2.25, 0.5, 1])
    assert len(out.graph.nodes_geometry) == 2
    assert any(x.startswith("aaa") for x in out.graph.nodes_geometry)


def test_static_validation():
    b = fixture("arm")
    for bad in (
        b[:-1],
        b"oops" + b[4:],
        b.replace(b'"name"', b'"uri "').replace(b'"uri "', b'"uri" '),
    ):
        assert bad != b
        with pytest.raises(ValueError):
            inspect_glb(bad)


def test_occlusion():
    m = read(fixture("block"))
    s = posed(
        [({"id": str(z), "position": [0, 0, z], "rotation": [0, 0, 0]}, m) for z in (0, 500)]
    )
    f = render(s, {"view": "front", "points": [[0.5, 0.5]]})
    assert f["selected"] == "500"
    im = np.asarray(Image.open(io.BytesIO(base64.b64decode(f["layer"]))))
    assert im[0, 0, 3] == 0 and im[350, 500, 3] == 255


def test_camera_is_reproducible():
    m = read(fixture("block"))
    s = posed([({"id": "box", "position": [0, 0, 0], "rotation": [0, 0, 0]}, m)])
    for view in ("top", "front", "right", "orbit"):
        f = render(s, {"view": view, "azimuth": 44, "elevation": 36})
        cam = {k: f[k] for k in ("view", "azimuth", "elevation", "span", "center")}
        again = render(s, {**cam, "points": [[0.5, 0.5]]})
        assert f["image"] == again["image"] and again["selected"] == "box"


def test_glb_texture_orientation_and_selection():
    import trimesh as tm

    mesh = tm.creation.box(extents=(1, 1, 0.1))
    texture = Image.new("RGB", (32, 32))
    texture.paste("#ef2020", (0, 0, 16, 16))
    texture.paste("#20ef20", (16, 0, 32, 16))
    texture.paste("#2020ef", (0, 16, 16, 32))
    texture.paste("#eeee20", (16, 16, 32, 32))
    mesh.visual = tm.visual.TextureVisuals(
        uv=mesh.vertices[:, :2] + 0.5,
        material=tm.visual.material.PBRMaterial(baseColorTexture=texture),
    )
    model = read(binary(tm.Scene(mesh)))
    scene = posed([({"id": "fixture", "position": [0, 0, 0], "rotation": [0, 0, 0]}, model)])
    result = render(
        scene, {"view": "front", "center": [0, 500, 0], "span": 1400, "selected": "fixture"}
    )
    for key in ("image", "layer"):
        pixels = np.asarray(Image.open(io.BytesIO(base64.b64decode(result[key]))))
        for x, y, rgb in [
            (375, 225, [1, 0, 0]),
            (625, 225, [0, 1, 0]),
            (375, 475, [0, 0, 1]),
            (625, 475, [1, 1, 0]),
        ]:
            assert pixels[y, x, 3] == 255
            assert (pixels[y, x, :3] > 128).tolist() == rgb
