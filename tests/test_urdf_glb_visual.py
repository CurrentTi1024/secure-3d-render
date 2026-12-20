import json
import struct

import numpy as np
import pytest
import trimesh as tm
from PIL import Image
from test_urdf import package

from workshop_render.geometry.glb import read
from workshop_render.geometry.urdf import articulate, convert

XML = b"""
<robot name="visual_fixture">
 <link name="base"><visual><geometry><box size=".12 .12 .12"/></geometry></visual></link>
 <link name="arm_link">
  <visual>
   <origin xyz=".5 0 .2"/>
   <geometry><mesh filename="package://kit/meshes/arm.glb" scale="2 3 4"/></geometry>
  </visual>
  <collision><geometry><mesh filename="unused-collision.stl"/></geometry></collision>
 </link>
 <joint name="hinge" type="revolute">
  <parent link="base"/><child link="arm_link"/>
  <origin xyz="1 0 0"/><axis xyz="0 0 1"/>
  <limit lower="-2" upper="2" effort="1" velocity="1"/>
 </joint>
</robot>
"""


def fixture():
    root = tm.Scene()
    root.graph.update(frame_to="parent", matrix=tm.transformations.translation_matrix([.25, .1, .2]))
    red = tm.creation.box(extents=(.02, .03, .04))
    red.visual.vertex_colors = [255, 10, 20, 255]
    root.add_geometry(red, node_name="bracket", parent_node_name="parent")
    textured = tm.creation.box(extents=(.03, .04, .05))
    image = Image.new("RGB", (4, 4), (13, 100, 240))
    image.putpixel((1, 2), (230, 170, 19))
    textured.visual = tm.visual.TextureVisuals(
        uv=np.tile([[0., 0.], [0., 1.], [1., 0.], [1., 1.]], (2, 1)),
        material=tm.visual.material.PBRMaterial(baseColorTexture=image),
    )
    root.add_geometry(
        textured, node_name="label", parent_node_name="parent",
        transform=tm.transformations.translation_matrix([.0, .0, .16]),
    )
    return root.export(file_type="glb")


def rig(data=None, xml=XML):
    return package(xml, "kit/meshes/arm.glb", fixture() if data is None else data)


def test_glb_visual_keeps_local_nodes_scale_joint_motion_and_materials():
    archived = rig()
    neutral, _, controls = articulate(archived)
    rotated, _, _ = articulate(archived, {"hinge": np.pi / 2})
    assert controls[0]["name"] == "hinge"
    neutral_children = [node for node in neutral.graph.nodes_geometry if node.startswith("arm_link_")]
    assert len(neutral_children) == 2
    by_kind = {neutral.geometry[neutral.graph[node][1]].visual.kind: node for node in neutral_children}
    assert set(by_kind) == {"vertex", "texture"}
    bracket = by_kind["vertex"]
    label = by_kind["texture"]
    # Scene coordinate contract converts ROS (x,y,z) to VTK/glTF (x,z,-y).
    assert neutral.graph[bracket][0][:3, 3] == pytest.approx([2, 1, -.3])
    assert rotated.graph[bracket][0][:3, 3] == pytest.approx([.7, 1, -1])
    assert neutral.graph[label][0][:3, 3] == pytest.approx([2, 1.64, -.3])
    assert rotated.graph["base_0"][0] == pytest.approx(neutral.graph["base_0"][0])
    image = neutral.geometry[neutral.graph[label][1]].visual.material.baseColorTexture
    assert image.getpixel((1, 2))[:3] == (230, 170, 19)
    assert neutral.metadata["urdf_glb_texture_pixels"] == 16
    exported = read(convert(archived))
    assert len(exported.graph.nodes_geometry) == 3


def test_glb_visual_does_not_use_collision_instead():
    with pytest.raises(ValueError, match="Missing or ambiguous archive mesh path"):
        package_without_visual = package(
            XML, "kit/unused-collision.stl", tm.creation.box().export(file_type="stl"),
        )
        articulate(package_without_visual)


def test_glb_visual_texture_budget_counts_repeated_meshes(monkeypatch):
    monkeypatch.setattr("workshop_render.geometry.urdf.MAX_URDF_GLB_PIXELS", 31)
    double = XML.replace(
        b"</visual>\n  <collision>",
        b'</visual><visual><geometry><mesh filename="meshes/arm.glb"/></geometry></visual><collision>',
    )
    with pytest.raises(ValueError, match="URDF GLB texture budget"):
        articulate(rig(xml=double))


def test_glb_visual_external_assets_are_rejected():
    data = fixture()
    _, _, _, size, _ = struct.unpack_from("<4sIII4s", data)
    meta = json.loads(data[20:20+size])
    meta["buffers"][0]["uri"] = "external.bin"
    header = json.dumps(meta).encode()
    header += b" " * (-len(header) % 4)
    body = data[20+size:]
    glb = struct.pack("<4sIII4s", b"glTF", 2, 20+len(header)+len(body), len(header), b"JSON") + header + body
    with pytest.raises(ValueError, match="static GLB visual mesh"):
        articulate(rig(data=glb))
