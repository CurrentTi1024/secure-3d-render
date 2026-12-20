"""Keep the published URDF walkthrough runnable against the real renderer."""

import io
import re
import zipfile
from pathlib import Path

import numpy as np
import pytest
import trimesh

from workshop_render.geometry.surfaces import ImportIssue
from workshop_render.geometry.urdf import articulate
from workshop_render.samples import fixture
from workshop_render.scene import compute


def example():
    path = Path(__file__).resolve().parents[1] / "docs" / "urdf-worked-example.md"
    match = re.search(r"```xml\s*(.*?)\s*```", path.read_text(encoding="utf-8"), re.S)
    assert match is not None
    return match[1].encode()


def bundle(xml, collision_extent, *, include_visual=True):
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("robot.urdf", xml)
        if include_visual:
            archive.writestr("meshes/visual/forearm.glb", fixture("block"))
        collision = trimesh.creation.box(extents=[collision_extent] * 3)
        archive.writestr("meshes/collision/forearm.stl", collision.export(file_type="stl"))
    return data.getvalue()


def frame(payload, radians):
    options = {
        "nodes": [{
            "id": "demo", "asset": "sample", "position": [0, 0, 0],
            "rotation": [0, 0, 0], "joints": {"elbow": radians},
        }],
        "rigs": ["sample"],
        "view": "iso",
    }
    return compute("frame", options, {"sample": payload})["image"]


def test_documented_urdf_loads_and_animates_the_visual_not_collision():
    xml = example()
    original = bundle(xml, 0.15)
    theta = np.pi / 6
    _, poses, controls = articulate(original, {"elbow": theta})
    assert [row["name"] for row in controls] == ["elbow"]
    # URDF +Z becomes renderer +Y, not part motion at the base.
    np.testing.assert_allclose(poses["forearm"][:3, 3], [0, 0.08, 0], atol=1e-10)
    new_pose = frame(original, theta)
    assert new_pose != frame(original, 0)
    assert new_pose == frame(bundle(xml, 2.0), theta)
    with pytest.raises(ImportIssue, match="Missing mesh"):
        articulate(bundle(xml, 0.15, include_visual=False))
    with pytest.raises(ImportIssue, match="allowed range"):
        articulate(original, {"elbow": 2.0})


def test_documented_primitive_substitution_works_as_one_file():
    xml = example().replace(
        b'<mesh filename="meshes/visual/forearm.glb" scale="1 1 1"/>',
        b'<box size="0.28 0.055 0.055"/>',
    )
    xml = re.sub(rb"<collision>.*?</collision>", b"", xml, flags=re.S)
    assert frame(xml, 0) != frame(xml, np.pi / 6)
