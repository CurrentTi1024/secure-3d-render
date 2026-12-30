import io
from zipfile import ZipFile

import numpy as np
import pytest
import trimesh as tm
from defusedxml.common import DefusedXmlException

from workshop_render.geometry.glb import read
from workshop_render.geometry.urdf import convert


def package(xml, path, data):
    out = io.BytesIO()
    with ZipFile(out, "w") as z:
        z.writestr("kit/robot.urdf", xml)
        z.writestr(path, data)
    return out.getvalue()


def robot(shape):
    return f'<robot name="r"><link name="base"><visual><geometry>{shape}</geometry></visual></link></robot>'.encode()


@pytest.mark.parametrize("ext", ["stl", "obj", "ply"])
def test_mesh_dependency(ext):
    mesh = tm.creation.box(extents=[1, 2, 3])
    data = mesh.export(file_type=ext)
    xml = robot(f'<mesh filename="package://kit/meshes/base.{ext}" scale=".1 .1 .1"/>')
    scene = read(convert(package(xml, "kit/meshes/base." + ext, data)))
    assert scene.extents == pytest.approx([0.1, 0.3, 0.2])


def test_unsupported_joint_type_has_actionable_error():
    xml = robot('<box size="1 1 1"/>').replace(
        b"</robot>",
        b'<link name="tip"/><joint name="floating_base" type="floating">'
        b'<parent link="base"/><child link="tip"/></joint></robot>',
    )
    with pytest.raises(ValueError, match="Unsupported joint type for floating_base"):
        convert(xml)


@pytest.mark.parametrize("scale", [(-2, 1, 3), (2, -1, -3), (-2, -1, -3)])
def test_mirrored_visual_preserves_world_geometry_and_winding(scale):
    from workshop_render.geometry.urdf import articulate

    # Deliberately asymmetric fixture to distinguish true reflection from
    # abs(scale), not merely similar dimensions on a symmetric box.
    source = tm.creation.box(extents=[.1, .2, .3])
    source.apply_translation([.05, .2, .15])
    mesh = source.export(file_type="stl")
    xml = robot('<mesh filename="mesh.stl" scale="%s"/>' % " ".join(map(str, scale)))
    raw = package(xml, "kit/mesh.stl", mesh)
    scene, links, controls = articulate(raw)
    assert list(links) == ["base"] and not controls
    expected = source.copy()
    expected.apply_transform(links["base"] @ np.diag([*scale, 1]))
    actual = scene.to_geometry()
    assert actual.bounds == pytest.approx(expected.bounds)
    assert actual.volume == pytest.approx(expected.volume)
    assert actual.is_winding_consistent
    assert actual.volume > 0
    assert all(np.linalg.det(scene.graph[node][0][:3, :3]) > 0
               for node in scene.graph.nodes_geometry)
    # Exercise private URDF conversion and GLB ingestion, not only FK math.
    saved = read(convert(raw))
    assert saved.extents == pytest.approx(expected.extents)
    assert saved.to_geometry().volume == pytest.approx(expected.volume)
    # Cached source geometry is unchanged by applying reflection to a copy.
    original, _, _ = articulate(package(
        robot('<mesh filename="mesh.stl"/>'), "kit/mesh.stl", mesh
    ))
    assert original.to_geometry().volume == pytest.approx(source.volume)


def test_zero_visual_scale_is_not_supported():
    mesh = tm.creation.box().export(file_type="stl")
    xml = robot('<mesh filename="mesh.stl" scale="0 1 1"/>')
    with pytest.raises(ValueError, match="mesh scale must be nonzero"):
        convert(package(xml, "kit/mesh.stl", mesh))


def test_zip_keeps_arbitrary_inert_attachments_without_opening_them():
    from workshop_render.geometry.urdf import bundle

    nested = io.BytesIO()
    with ZipFile(nested, "w") as z:
        # Inner path traversal cannot escape: the attachment is never parsed.
        z.writestr("../../not-expanded", b"unsafe if extracted")
    content = nested.getvalue()
    out = io.BytesIO()
    xml = robot('<box size="1 2 3"/>')
    attachments = {
        "firmware.py": b'raise RuntimeError("must not execute")',
        "metadata.json": b'{"arbitrary":"application metadata"}',
        "backup.zip": content,
        "manual.pdf": b"%PDF-inert",
        "payload.unknown": content,
        "empty.txt": b"",
    }
    with ZipFile(out, "w") as z:
        z.writestr("robot.urdf", xml)
        for name, data in attachments.items():
            z.writestr(name, data)
    _, _, files = bundle(out.getvalue())
    assert {name: files[name] for name in attachments} == attachments
    assert read(convert(out.getvalue())).extents == pytest.approx([1, 3, 2])
    with pytest.raises(ValueError, match="Use STL, OBJ"):
        convert(package(robot('<mesh filename="backup.zip"/>'), "kit/backup.zip", content))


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


def test_obj_concave_polygon_with_guides():
    # Concave face, relative indices, auxiliary lines/points and an unused distant vertex.
    data = b"""mtllib color.mtl
v 0 0 0
v 2 0 0
v 2 2 0
v 1 1 0
v 0 2 0
usemtl red
f -5 -4 -3 -2 -1
v 0 0 1
f 1 2 6
v 100 200 300
p 7
l 1 7
"""
    scene = read(convert(package(robot('<mesh filename="a.obj"/>'), "kit/a.obj", data)))
    assert scene.extents == pytest.approx([2, 1, 2])
    assert scene.area == pytest.approx(4)


def test_line_only_auxiliary_and_missing_material():
    xml = robot('<mesh filename="line.obj"/>').replace(
        b"</link>",
        b'<visual><geometry><box size="1 2 3"/></geometry><material name="missing"/></visual></link>',
    )
    line = b"v 0 0 0\nv 2 2 2\nl 1 2\n"
    assert read(convert(package(xml, "kit/line.obj", line))).extents == pytest.approx([1, 3, 2])
    with pytest.raises(ValueError, match="No renderable surface"):
        convert(package(robot('<mesh filename="line.obj"/>'), "kit/line.obj", line))


@pytest.mark.parametrize(
    ("kind", "indices"),
    [(b"polylist", b"0 1 2 3"), (b"tristrips", b"0 1 3 2"), (b"trifans", b"0 1 2 3")],
)
def test_collada_units_transform_and_mixed_primitives(kind, indices):
    from workshop_render.geometry.surfaces import dae_surface

    data = b"""<COLLADA xmlns="http://www.collada.org/2005/11/COLLADASchema">
    <asset><unit meter="0.001"/><up_axis>Z_UP</up_axis></asset>
    <library_geometries><geometry id="g"><mesh>
    <source id="p"><float_array>0 0 0 100 0 0 100 50 0 0 50 0</float_array>
    <technique_common><accessor count="4" stride="3"/></technique_common></source>
    <vertices id="v"><input semantic="POSITION" source="#p"/></vertices>
    <lines/><polylist><input semantic="VERTEX" source="#v" offset="0"/>
    <vcount>4</vcount><p>0 1 2 3</p></polylist></mesh></geometry></library_geometries>
    <library_visual_scenes><visual_scene id="s"><node><translate>0 0 45</translate>
    <instance_geometry url="#g"/></node></visual_scene></library_visual_scenes>
    <scene><instance_visual_scene url="#s"/></scene></COLLADA>"""
    data = data.replace(b"polylist", kind).replace(b"0 1 2 3", indices)
    if kind != b"polylist":
        data = data.replace(b"<vcount>4</vcount>", b"")
        repeated = data.replace(b"<p>" + indices + b"</p>", b"<p>0 1 2</p><p>0 2 3</p>")
        assert dae_surface(repeated).face_normals[:, 2] == pytest.approx([1, 1])
        for invalid in (b"0 1", b"0 1 6", b"-1 1 2"):
            with pytest.raises(ValueError):
                dae_surface(data.replace(indices, invalid))
    result = dae_surface(data)
    assert result.area == pytest.approx(0.005)
    assert result.face_normals[:, 2] == pytest.approx([1, 1])
    assert result.extents == pytest.approx([0.1, 0.05, 0])
    assert result.bounds[0, 2] == pytest.approx(0.045)
    with pytest.raises(ValueError):
        dae_surface(data.replace(b"#g", b"https://example.invalid/mesh"))


def test_negative_mimic_intersection():
    from workshop_render.geometry.urdf import articulate

    xml = robot('<box size="1 1 1"/>').replace(
        b"</robot>",
        b"""
    <link name="left"/><link name="right"/>
    <joint name="drive" type="prismatic"><parent link="base"/><child link="left"/>
    <limit lower="0" upper=".06"/></joint>
    <joint name="follow" type="prismatic"><parent link="base"/><child link="right"/>
    <limit lower="-.03" upper=".01"/><mimic joint="drive" multiplier="-2" offset=".01"/></joint>
    </robot>""",
    )
    _, frames, controls = articulate(xml, {"drive": 0.02})
    assert controls[0]["upper"] == pytest.approx(0.02)
    assert frames["right"][0, 3] == pytest.approx(-0.03)
    with pytest.raises(ValueError):
        articulate(xml, {"drive": 0.03})



def test_collada_local_primitive_diffuse_colors_and_urdf_override():
    from workshop_render.geometry.surfaces import dae_surface
    from workshop_render.geometry.urdf import articulate

    data = b"""<COLLADA><asset><up_axis>Z_UP</up_axis></asset>
    <library_effects>
      <effect id="red"><profile_COMMON><technique><lambert>
      <diffuse><color>1 0 0 1</color></diffuse>
      </lambert></technique></profile_COMMON></effect>
      <effect id="blue"><profile_COMMON><technique><phong>
      <diffuse><color>0 0 1 1</color></diffuse>
      </phong></technique></profile_COMMON></effect>
    </library_effects>
    <library_materials><material id="red-mat"><instance_effect url="#red"/></material>
        <material id="blue-mat"><instance_effect url="#blue"/></material></library_materials>
    <library_geometries><geometry id="g"><mesh>
      <source id="p"><float_array>0 0 0 1 0 0 1 1 1 0 1 0</float_array>
      <technique_common><accessor count="4" stride="3"/></technique_common></source>
      <vertices id="v"><input semantic="POSITION" source="#p"/></vertices>
      <triangles material="r"><input semantic="VERTEX" source="#v"/><p>0 1 2</p></triangles>
      <triangles material="b"><input semantic="VERTEX" source="#v"/><p>0 2 3</p></triangles>
    </mesh></geometry></library_geometries>
    <library_visual_scenes><visual_scene id="s"><node>
      <instance_geometry url="#g"><bind_material><technique_common>
        <instance_material symbol="r" target="#red-mat"/>
        <instance_material symbol="b" target="#blue-mat"/>
      </technique_common></bind_material></instance_geometry>
    </node></visual_scene></library_visual_scenes>
    <scene><instance_visual_scene url="#s"/></scene></COLLADA>"""
    mesh = dae_surface(data)
    assert len(mesh.faces) == 2
    expected = {(255, 0, 0, 255), (0, 0, 255, 255)}
    assert {tuple(color) for color in mesh.visual.vertex_colors} == expected
    # An unsupported external material reference never gets resolved or fetched.
    external = dae_surface(data.replace(b'url="#blue"', b'url="https://example.invalid/blue"'))
    assert len(external.faces) == 2
    assert (0, 0, 255, 255) not in {tuple(color) for color in external.visual.vertex_colors}

    xml = robot('<mesh filename="local.dae"/>')
    xml = xml.replace(
        b"</visual>", b'<material name="override"><color rgba="0 1 0 1"/></material></visual>'
    )
    scene, _, _ = articulate(package(xml, "kit/local.dae", data))
    model = next(iter(scene.geometry.values()))
    assert {tuple(color) for color in model.visual.vertex_colors} == {(0, 255, 0, 255)}


def test_collision_mesh_only_physical_link_is_not_silently_lost():
    from workshop_render.geometry.urdf import articulate

    xml = b'''<robot name="r">
      <link name="base"><visual><geometry><box size="1 1 1"/></geometry></visual>
        <collision><geometry><mesh filename="ignored.stl"/></geometry></collision></link>
      <link name="arm"><collision><origin xyz="0 0 .2"/><geometry>
        <mesh filename="physical.stl" scale="2 2 2"/></geometry></collision></link>
      <link name="tool"><collision><geometry><box size=".1 .1 .1"/></geometry></collision></link>
      <joint name="hinge" type="revolute"><parent link="base"/><child link="arm"/>
        <origin xyz="0 0 1"/><axis xyz="0 1 0"/><limit lower="-2" upper="2"/></joint>
      <joint name="mount" type="fixed"><parent link="arm"/><child link="tool"/></joint>
    </robot>'''
    payload = package(xml, "kit/physical.stl", tm.creation.box(extents=[.3,.3,.5]).export(file_type="stl"))
    model, _, _ = articulate(payload)
    assert set(model.graph.nodes_geometry) == {"base_0", "arm_0"}
    assert model.metadata["urdf_collision_mesh_fallback_links"] == 1
    assert model.graph["arm_0"][0][:3,3] == pytest.approx([0,1.2,0])
    moved, _, _ = articulate(payload, {"hinge": 1.0})
    assert moved.graph["arm_0"][0][:3,3] != pytest.approx([0,1.2,0])
    # A valid authored visual never gets replaced by approximate collision geometry.
    broken = xml.replace(b'<link name="arm"><collision>', b'<link name="arm"><visual><geometry><mesh filename="missing.glb"/></geometry></visual><collision>')
    with pytest.raises(ValueError, match="Missing mesh"):
        articulate(package(broken, "kit/physical.stl", tm.creation.box().export(file_type="stl")))


def test_collada_empty_exporter_mesh_does_not_hide_valid_arm():
    from workshop_render.geometry.surfaces import dae_surface

    # Vendor CAD exporters can leave an explicitly empty geometry instance
    # alongside the real surfaces. Only that instance should be ignored.
    empty = b"""<geometry id="empty"><mesh>
      <source id="p0"><float_array count="0"/>
      <technique_common><accessor count="0" stride="3"/></technique_common></source>
      <vertices id="v0"><input semantic="POSITION" source="#p0"/></vertices>
    </mesh></geometry>"""
    full = b"""<geometry id="arm"><mesh>
      <source id="p"><float_array>0 0 0 1 0 0 0 1 0</float_array>
      <technique_common><accessor count="3" stride="3"/></technique_common></source>
      <vertices id="v"><input semantic="POSITION" source="#p"/></vertices>
      <triangles count="1"><input semantic="VERTEX" source="#v"/><p>0 1 2</p></triangles>
    </mesh></geometry>"""
    data = (b'<COLLADA><library_geometries>' + empty + full
            + b'</library_geometries><library_visual_scenes><visual_scene id="s"><node>'
            + b'<instance_geometry url="#empty"/><instance_geometry url="#arm"/>'
            + b'</node></visual_scene></library_visual_scenes><scene>'
            + b'<instance_visual_scene url="#s"/></scene></COLLADA>')
    result = dae_surface(data)
    assert len(result.faces) == 1
    assert result.area == pytest.approx(0.5)
    assert dae_surface(data.replace(b'<instance_geometry url="#arm"/>', b'')) is None
    corrupt = empty.replace(b'</mesh>', b'<triangles count="1"><input semantic="VERTEX" '
                            b'source="#v0"/><p>0 1 2</p></triangles></mesh>')
    with pytest.raises(ValueError, match="Invalid DAE vertex index"):
        dae_surface(data.replace(empty, corrupt))
