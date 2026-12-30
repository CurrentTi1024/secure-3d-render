"""GLB visual convention inference at the URDF boundary, not glTF import."""

import hashlib
import io
from xml.etree.ElementTree import Element, SubElement, tostring
from zipfile import ZipFile

import numpy as np
import pytest
import trimesh as tm

from workshop_render.geometry import urdf, urdf_axis


def package(mode=("yup", "yup"), *, missing=False, malformed=False,
            compensate=False, mixed_scale=False):
    root = Element("robot", {"name": "axis_evidence"})
    out = io.BytesIO()
    with ZipFile(out, "w") as z:
        for i, source_mode in enumerate(mode):
            name = f"link{i}"
            link = SubElement(root, "link", {"name": name})
            # Asymmetric authored geometry and offset: rotating only a
            # symmetric centered cube would not establish a convention.
            mesh = tm.creation.box(extents=[.10, .08 + i*.01, .68 - i*.06])
            mesh.apply_translation([.025, .014, .28 + i*.02])
            scale = "-1 1.1 .8" if mixed_scale else "1 1 1"
            visual = SubElement(link, "visual")
            origin = "0.1 0.02 -0.03"
            rpy = "0 0 0"
            if compensate and source_mode == "yup":
                rpy = f"{np.pi/2} 0 0"
            SubElement(visual, "origin", {"xyz": origin, "rpy": rpy})
            geom = SubElement(visual, "geometry")
            ext = "stl" if source_mode == "stl" else "glb"
            path = f"meshes/{name}.{ext}"
            SubElement(geom, "mesh", {"filename": path, "scale": scale})
            if source_mode == "stl":
                z.writestr(path, mesh.export(file_type="stl"))
            else:
                authored = mesh.copy()
                if source_mode == "yup":
                    authored.apply_transform(urdf_axis.GLTF_TO_ROS.T)
                z.writestr(path, authored.export(file_type="glb"))
            collision = SubElement(link, "collision")
            SubElement(collision, "origin", {"xyz": origin, "rpy": "0 0 0"})
            geom = SubElement(collision, "geometry")
            collision_path = f"collision/{name}.stl"
            SubElement(geom, "mesh", {"filename": collision_path, "scale": scale})
            if not (missing and i == 1):
                z.writestr(collision_path, b"not a binary STL" if malformed and i == 1
                           else mesh.export(file_type="stl"))
        joint = SubElement(root, "joint", {"name": "hinge", "type": "revolute"})
        SubElement(joint, "parent", {"link": "link0"})
        SubElement(joint, "child", {"link": "link1"})
        SubElement(joint, "origin", {"xyz": "0 0 .62", "rpy": "0 0 0"})
        SubElement(joint, "axis", {"xyz": "0 1 0"})
        SubElement(joint, "limit", {"lower": "-2", "upper": "2"})
        z.writestr("robot.urdf", tostring(root, encoding="utf-8"))
    return out.getvalue()


def geometry(source, joint=.3, scale=None):
    scene, links, controls = urdf.articulate(source, {"hinge": joint}, scale)
    bounds = {}
    for key in scene.graph.nodes_geometry:
        matrix, geometry_name = scene.graph[key]
        mesh = scene.geometry[geometry_name]
        bounds[key] = tm.transform_points(mesh.vertices, matrix)
    return bounds, links, controls


def mode(source):
    return urdf_axis.cached_axis(hashlib.sha256(source).digest())


def assert_same(a, b):
    vertices, links, controls = a
    other_vertices, other_links, other_controls = b
    assert set(vertices) == set(other_vertices)
    for key in vertices:
        # STL loader may duplicate source vertices; compare geometry extrema,
        # not exporter's vertex indexing.
        np.testing.assert_allclose(vertices[key].min(axis=0),
                                   other_vertices[key].min(axis=0), atol=1e-7)
        np.testing.assert_allclose(vertices[key].max(axis=0),
                                   other_vertices[key].max(axis=0), atol=1e-7)
    assert controls == other_controls
    for key in links:
        np.testing.assert_allclose(links[key], other_links[key], atol=1e-10)


@pytest.mark.parametrize("mixed_scale", [False, True])
def test_source_geometry_matches_after_consistent_yup_inference_and_cache(mixed_scale):
    standard = package(mixed_scale=mixed_scale)
    legacy = package(("raw", "raw"), mixed_scale=mixed_scale)
    reference = package(("stl", "stl"), mixed_scale=mixed_scale)
    assert_same(geometry(standard), geometry(reference))
    assert mode(standard).corrected is True and mode(standard).inverse_votes == 2
    assert_same(geometry(legacy), geometry(reference))
    assert not mode(legacy).corrected
    # Repeat with a different joint angle and nonuniform editor dimension
    # scale: convention evidence is source-local, independent of pose.
    scale = np.array([1.1, .8, 1.3])
    assert_same(geometry(standard, -.7, scale), geometry(reference, -.7, scale))
    assert_same(geometry(legacy, -.7, scale), geometry(reference, -.7, scale))


def test_already_compensated_urdf_origin_is_not_rotated_twice():
    compensated = package(compensate=True)
    reference = package(("stl", "stl"))
    assert_same(geometry(compensated), geometry(reference))
    assert not mode(compensated).corrected


@pytest.mark.parametrize("source,reason", [
    (lambda: package(("raw", "yup")), "insufficient_inverse_evidence"),
    (lambda: package(missing=True), "incomplete_collision_evidence"),
    (lambda: package(malformed=True), "incomplete_collision_evidence"),
])
def test_ambiguous_or_incomplete_evidence_preserves_authored_behavior(source, reason):
    raw = source()
    geometry(raw)  # Still imports successfully, even with unused bad collision.
    assert not mode(raw).corrected
    assert mode(raw).reason == reason
