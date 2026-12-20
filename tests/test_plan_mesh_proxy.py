import io
import zipfile

import pytest
import trimesh

from workshop_render.geometry.glb import binary
from workshop_render.plan_mesh_proxy import allocate, plan


def test_floor_caps_and_ties():
    rows = [{"triangles": 12, "external": False}] + [{"triangles": 120, "external": True}] * 2
    assert allocate(rows, 113, 16) == ([12, 51, 50], 72)
    assert allocate(rows, 1000, 16) == ([12, 120, 120], 72)
    with pytest.raises(ValueError, match="protected minimum"):
        allocate(rows, 71, 16)


def test_zip_visual_placement_preserves_link_counts_and_excludes_collision():
    mesh = trimesh.creation.icosphere(subdivisions=1)
    data = trimesh.exchange.stl.export_stl(mesh)
    xml = b"""<robot name="fixture">
      <link name="base_link"><visual><geometry><mesh filename="visual.stl"/></geometry></visual>
        <collision><geometry><mesh filename="visual.stl"/></geometry></collision></link>
      <link name="tool_link"><visual><geometry><mesh filename="visual.stl"/></geometry></visual></link>
      <joint name="fixed" type="fixed"><parent link="base_link"/><child link="tool_link"/>
        <origin xyz="1 0 0"/></joint></robot>"""
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w") as z:
        z.writestr("fixture.urdf", xml)
        z.writestr("visual.stl", data)
    report = plan(archive.getvalue(), ".zip", 95, 16)
    assert report["source_triangles"] == 160
    assert report["proposed_cap_sum"] == 95
    assert report["links"] == {
        "base_link": {"triangles": 80, "proposed_cap": 48},
        "tool_link": {"triangles": 80, "proposed_cap": 47},
    }
    assert len(report["visual_instances"]) == 2
    assert {row["format"] for row in report["visual_instances"]} == {"stl"}


def test_glb_counts_instances_and_rejects_unsupported_types():
    mesh = trimesh.creation.icosphere(subdivisions=1)
    scenario = trimesh.Scene()
    scenario.add_geometry(mesh, geom_name="shared", node_name="first")
    scenario.graph.update(frame_to="second", geometry="shared")
    result = plan(binary(scenario), ".glb", 100, 16)
    assert result["source_triangles"] == 160
    assert result["proposed_cap_sum"] == 100
    with pytest.raises(ValueError, match="extension"):
        plan(b"not a bundle", ".7z", 95)
    with pytest.raises(ValueError, match="Use GLB"):
        plan(b"unsupported", ".blend", 95)
