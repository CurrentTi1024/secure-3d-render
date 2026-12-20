import json
import struct
import sys

import numpy as np
import pytest
import trimesh

from workshop_render.geometry.glb import binary
from workshop_render.simplify_mesh import Refused, main, simplify


def chunks(data):
    size = struct.unpack_from("<I", data, 12)[0]
    return json.loads(data[20 : 20 + size]), data[28 + size :]


def fixture():
    mesh = trimesh.creation.icosphere(subdivisions=4)
    mesh.visual = trimesh.visual.texture.TextureVisuals(
        uv=np.tile([0.25, 0.75], (len(mesh.vertices), 1)),
        material=trimesh.visual.material.PBRMaterial(baseColorFactor=[22, 96, 190, 255]),
    )
    transform = trimesh.transformations.translation_matrix([10, 20, 30])
    return scene_data(mesh, transform)


def scene_data(mesh, transform):
    scene = trimesh.Scene()
    scene.add_geometry(mesh, transform=transform)
    return binary(scene)


def test_index_only_derivative_preserves_metadata_and_attribute_bytes():
    source = fixture()
    result, report = simplify(source, 2000, 0.025)
    assert simplify(source, 2000, 0.025) == (result, report)
    assert report["triangles_before"] == 5120
    assert 0 < report["triangles_after"] <= 2000
    assert report["max_sampled_bidirectional_drift_relative"] <= 0.025
    original, a = chunks(source)
    output, b = chunks(result)
    primitive = original["meshes"][0]["primitives"][0]
    assert set(primitive["attributes"]) >= {"POSITION", "TEXCOORD_0"}
    for key in ("nodes", "scenes", "materials", "meshes"):
        assert original[key] == output[key]
    idx = original["accessors"][primitive["indices"]]["bufferView"]
    for i, view in enumerate(original["bufferViews"]):
        if i == idx:
            continue
        assert view == output["bufferViews"][i]
        start = view.get("byteOffset", 0)
        stop = start + view["byteLength"]
        assert a[start:stop] == b[start:stop]


def test_refuses_unreachable_budget():
    with pytest.raises(Refused, match="only reached|exceeds"):
        simplify(fixture(), 1, 1e-8)


def test_urdf_and_existing_output_are_not_written(tmp_path, monkeypatch):
    urdf = tmp_path / "robot.urdf"
    urdf.write_text("<robot/>")
    out = tmp_path / "robot.glb"
    monkeypatch.setattr(
        sys, "argv", ["simplify_mesh", str(urdf), str(out), "--triangles", "10"]
    )
    with pytest.raises(SystemExit) as error:
        main()
    assert error.value.code == 2 and not out.exists()
    assert urdf.read_text() == "<robot/>"
    source = tmp_path / "source.glb"
    data = fixture()
    source.write_bytes(data)
    monkeypatch.setattr(
        sys, "argv", ["simplify_mesh", str(source), str(source), "--triangles", "10"]
    )
    with pytest.raises(SystemExit):
        main()
    assert source.read_bytes() == data
