import io
from zipfile import ZipFile

import pytest
import trimesh as tm
from defusedxml.common import DefusedXmlException

from workshop_render.glb import read
from workshop_render.urdf import convert


def package(xml, path, data):
    out = io.BytesIO()
    with ZipFile(out, "w") as z:
        z.writestr("kit/robot.urdf", xml)
        z.writestr(path, data)
    return out.getvalue()


def robot(shape):
    return f'<robot name="r"><link name="base"><visual><geometry>{shape}</geometry></visual></link></robot>'.encode()


@pytest.mark.parametrize("ext", ["stl", "obj"])
def test_mesh_dependency(ext):
    mesh = tm.creation.box(extents=[1, 2, 3])
    data = mesh.export(file_type=ext)
    xml = robot(f'<mesh filename="package://kit/meshes/base.{ext}" scale=".1 .1 .1"/>')
    scene = read(convert(package(xml, "kit/meshes/base." + ext, data)))
    assert scene.extents == pytest.approx([0.1, 0.3, 0.2])


def test_joint_origin():
    xml = robot('<box size="1 1 1"/>').replace(
        b"</robot>",
        b"""
    <link name="tip"><visual><geometry><sphere radius=".5"/></geometry></visual></link>
    <joint name="j" type="fixed"><parent link="base"/><child link="tip"/>
    <origin xyz="0 0 2"/></joint></robot>""",
    )
    assert read(convert(xml)).extents == pytest.approx([1, 3, 1])


@pytest.mark.parametrize(
    "data",
    [
        b"<!DOCTYPE robot><robot/>",
        robot('<mesh filename="https://example.invalid/m.stl"/>'),
        package(robot('<box size="1 1 1"/>'), "../other", b""),
        robot('<box size="1 nan 1"/>'),
        b'<robot><link name="a"/><link name="b"/></robot>',
    ],
)
def test_rejected_inputs(data):
    with pytest.raises((ValueError, DefusedXmlException)):
        convert(data)
