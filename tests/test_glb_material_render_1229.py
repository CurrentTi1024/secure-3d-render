"""Real native rendering regressions for embedded glTF material channels."""
import base64
import io

import numpy as np
import pytest
import trimesh as tm
import vtk
from PIL import Image

from workshop_render import renderer
from workshop_render.geometry.glb import binary, read


def _model(material, *, colors=None):
    mesh = tm.creation.box(extents=(1, 1, .02))
    mesh.visual = tm.visual.TextureVisuals(uv=mesh.vertices[:, :2] + .5, material=material)
    if colors is not None:
        mesh.visual.vertex_attributes["color"] = np.tile(np.asarray(colors, dtype=np.uint8), (len(mesh.vertices), 1))
    return read(binary(tm.Scene(mesh)))


def _material(**kwargs):
    return tm.visual.material.PBRMaterial(**kwargs)


def _image(scene, view="front"):
    result = renderer.render(scene, {"view": view, "viewport": [240, 200]})
    return np.array(Image.open(io.BytesIO(base64.b64decode(result["image"]))))


def test_srgb_base_factor_and_texture_vertex_colors():
    texture = Image.new("RGB", (4, 4), (255, 255, 255))
    colored = _image(_model(_material(baseColorTexture=texture, baseColorFactor=[1., .06, .06, 1.])))
    center = colored[100, 120]
    assert center[0] > center[1] + 70 and center[3] == 255
    source = _model(_material(baseColorTexture=texture), colors=[10, 255, 10, 255])
    result = _image(source)[100, 120]
    assert result[1] > result[0] + 70 and result[3] == 255
    assert len(source.geometry) == 1


@pytest.mark.parametrize("mode,transparent", [("OPAQUE", False), ("MASK", True)])
def test_alpha_cutout_and_opaque_ignore_source_alpha(mode, transparent):
    texture = Image.new("RGBA", (8, 8), (255, 80, 20, 255))
    texture.paste((255, 80, 20, 40), (0, 0, 4, 8))
    scene = _model(_material(baseColorTexture=texture, alphaMode=mode, alphaCutoff=.5))
    result = _image(scene)
    left, right = result[100, 100], result[100, 140]
    assert right[3] == 255
    assert left[3] == (0 if transparent else 255)


def test_blend_factor_and_double_sided_preview():
    texture = Image.new("RGBA", (4, 4), (255, 50, 50, 140))
    scene = _model(_material(baseColorTexture=texture, baseColorFactor=[1., 1., 1., .4], alphaMode="BLEND", doubleSided=True))
    result = _image(scene)
    alpha = result[100, 120, 3]
    assert 0 < alpha < 255
    assert 0 < _image(scene, "back")[100, 120, 3] < 255


def test_pbr_maps_reach_native_actor_and_saved_glb():
    base = Image.new("RGB", (4, 4), (150, 20, 20))
    mr = Image.new("RGB", (4, 4), (255, 90, 60))
    ao = Image.new("RGB", (2, 2), (90, 0, 0))
    normal = Image.new("RGB", (4, 4), (128, 128, 255))
    emission = Image.new("RGB", (4, 4), (0, 50, 240))
    source = _model(_material(baseColorTexture=base, normalTexture=normal,
                              metallicRoughnessTexture=mr, occlusionTexture=ao,
                              emissiveTexture=emission, emissiveFactor=[0., .5, 1.],
                              metallicFactor=.35, roughnessFactor=.7, doubleSided=True))
    mesh = next(iter(source.geometry.values()))
    actor = renderer.actor(mesh, np.eye(4))
    prop = actor.GetProperty()
    assert prop.GetInterpolation() == vtk.VTK_PBR
    assert prop.GetMetallic() == pytest.approx(.35)
    assert prop.GetRoughness() == pytest.approx(.7)
    for name in ("albedoTex", "materialTex", "normalTex", "emissiveTex"):
        assert prop.GetTexture(name) is not None
    actor.GetMapper().Update()
    assert actor.GetMapper().GetInput().GetPointData().GetTangents() is not None
    rendered = _image(source)
    assert rendered[100, 120, 3] == 255
    reference = _image(_model(_material(baseColorTexture=base, metallicFactor=.35, roughnessFactor=.7)))
    assert rendered[100, 120, 2] > reference[100, 120, 2] + 20
    saved = next(iter(read(binary(source)).geometry.values())).visual.material
    assert saved.metallicFactor == pytest.approx(.35)
    assert saved.roughnessFactor == pytest.approx(.7)
    assert saved.emissiveFactor == pytest.approx([0, .5, 1])
    assert saved.doubleSided
    for name in ("baseColorTexture", "normalTexture", "metallicRoughnessTexture", "occlusionTexture", "emissiveTexture"):
        assert getattr(saved, name) is not None


def test_normal_map_changes_actual_pixels():
    base = Image.new("RGB", (4, 4), (180, 120, 50))
    flat = _image(_model(_material(baseColorTexture=base, normalTexture=Image.new("RGB", (4, 4), (128, 128, 255)))))
    tilted = _image(_model(_material(baseColorTexture=base, normalTexture=Image.new("RGB", (4, 4), (255, 128, 128)))))
    assert flat[100, 120, 0] > tilted[100, 120, 0] + 30
    assert tilted[100, 120, 3] == 255


def test_pbr_cutout_combines_texture_and_vertex_alpha():
    texture = Image.new("RGBA", (8, 8), (255, 80, 20, 255))
    texture.paste((255, 80, 20, 120), (0, 0, 4, 8))
    material = _material(baseColorTexture=texture, metallicFactor=.2, roughnessFactor=.9,
                         alphaMode="MASK", alphaCutoff=.4)
    scene = _model(material, colors=[255, 255, 255, 160])
    # .47 * .63 < threshold on left; 1 * .63 > threshold on right.
    out = _image(scene)
    assert out[100, 100, 3] == 0 and out[100, 140, 3] == 255


def test_constant_emission_without_texcoords():
    mesh = tm.creation.box(extents=(1, 1, .02))
    material = _material(baseColorFactor=[.1, .1, .1, 1.],
                         metallicFactor=1., roughnessFactor=.8,
                         emissiveFactor=[0., 0., .9])
    mesh.visual = tm.visual.TextureVisuals(material=material)
    scene = read(binary(tm.Scene(mesh)))
    result = _image(scene)
    assert result[100, 120, 2] > result[100, 120, 0] + 60
    assert result[100, 120, 3] == 255
