"""Optional isolated Manifold3D regressions; skip when dependency absent."""

import hashlib
import unittest

import numpy as np
import trimesh as tm

from workshop_render.errors import InvalidInput
from workshop_render.geometry.glb_edit_study import _encode, _json
from workshop_render.geometry.glb_manifold_study import subtract_solid_glb

try:
    import manifold3d as m
except ImportError:
    m = None


MAT = {"name": "blue", "pbrMetallicRoughness": {"baseColorFactor": [0.2, 0.4, 0.8, 1]}}


def cut(data, lo, hi):
    return subtract_solid_glb(data, cutter_min_m=lo, cutter_max_m=hi)


def encode(mesh):
    return _encode(mesh.vertices, mesh.faces, MAT)


@unittest.skipIf(m is None, "Optional isolated Manifold3D dependency unavailable")
class SolidStudy(unittest.TestCase):
    def test_inside_cavity_and_repeat_recess_on_sphere(self):
        data = encode(tm.creation.icosphere(subdivisions=3, radius=1))
        out = cut(data, [-0.2, -0.2, -0.2], [0.2, 0.2, 0.2])
        self.assertAlmostEqual(out.source_volume_m3 - out.result_volume_m3, 0.064, places=6)
        self.assertEqual(out.original_sha256, hashlib.sha256(data).hexdigest())
        self.assertEqual(_json(out.data)["materials"], [MAT])
        self.assertEqual(out.data, cut(data, [-0.2, -0.2, -0.2], [0.2, 0.2, 0.2]).data)
        second = cut(out.data, [-0.1, -0.1, 0.4], [0.1, 0.1, 1.2])
        self.assertLess(second.result_volume_m3, out.result_volume_m3)
        self.assertAlmostEqual(second.source_volume_m3, out.result_volume_m3, places=6)

    def test_through_hole_closed_cylinder(self):
        data = encode(tm.creation.cylinder(radius=1, height=2, sections=128))
        out = cut(data, [-0.2, -0.2, -1.1], [0.2, 0.2, 1.1])
        self.assertAlmostEqual(out.source_volume_m3 - out.result_volume_m3, 0.32, places=6)
        self.assertEqual(out.original_anchor_m, out.result_anchor_m)

    def test_blind_recess_closed_cylinder(self):
        data = encode(tm.creation.cylinder(radius=1, height=2, sections=64))
        out = cut(data, [-0.2, -0.2, 0.5], [0.2, 0.2, 1.1])
        self.assertAlmostEqual(out.source_volume_m3 - out.result_volume_m3, 0.08, places=6)

    def test_concave_closed_L_shape(self):
        a = m.Manifold.cube((2.0, 1.0, 1.0))
        b = m.Manifold.cube((1.0, 2.0, 1.0))
        shape = a + b
        mesh = shape.to_mesh64()
        data = _encode(np.asarray(mesh.vert_properties)[:, :3], np.asarray(mesh.tri_verts), MAT)
        out = cut(data, [0.25, 0.25, -0.1], [0.75, 0.75, 1.1])
        self.assertAlmostEqual(out.source_volume_m3, 3.0, places=6)
        self.assertAlmostEqual(out.result_volume_m3, 2.75, places=6)

    def test_open_mesh_rejected(self):
        mesh = tm.creation.box()
        data = _encode(mesh.vertices, mesh.faces[:-1], MAT)
        with self.assertRaisesRegex(InvalidInput, "watertight"):
            cut(data, [-0.2, -0.2, -0.2], [0.2, 0.2, 0.2])

    def test_duplicate_face_rejected(self):
        mesh = tm.creation.box()
        data = _encode(mesh.vertices, np.vstack((mesh.faces, mesh.faces[0])), MAT)
        with self.assertRaises(InvalidInput):
            cut(data, [-0.2, -0.2, -0.2], [0.2, 0.2, 0.2])

    def test_pinched_two_solids_rejected(self):
        mesh = tm.creation.box(extents=[1, 1, 1])
        v = np.concatenate([mesh.vertices, mesh.vertices + [1, 1, 1]])
        f = np.concatenate([mesh.faces, mesh.faces + len(mesh.vertices)])
        data = _encode(v, f, MAT)
        with self.assertRaisesRegex(InvalidInput, "vertex link"):
            cut(data, [-0.2, -0.2, -0.2], [0.2, 0.2, 0.2])

    def test_reverse_winding_rejected(self):
        mesh = tm.creation.icosphere(subdivisions=2)
        data = _encode(mesh.vertices, mesh.faces[:, ::-1], MAT)
        with self.assertRaisesRegex(InvalidInput, "positive signed volume"):
            cut(data, [-0.2, -0.2, -0.2], [0.2, 0.2, 0.2])

    def test_noop_touch_full_removal_rejected(self):
        data = encode(tm.creation.box())
        for lo, hi in [
            ([2, 2, 2], [3, 3, 3]),
            ([0.5, -0.2, -0.2], [0.7, 0.2, 0.2]),
            ([-2, -2, -2], [2, 2, 2]),
        ]:
            with self.assertRaises(InvalidInput):
                cut(data, lo, hi)

    def test_authored_normals_rejected(self):
        from workshop_render.geometry.glb_surface_edit_study import _Writer

        mesh = tm.creation.icosphere(subdivisions=1)
        doc = {
            "asset": {"version": "2.0"},
            "scene": 0,
            "scenes": [{"nodes": [0]}],
            "nodes": [{"mesh": 0}],
            "meshes": [{"primitives": []}],
        }
        w = _Writer(doc)
        attrs = {
            "POSITION": w.accessor(mesh.vertices, position=True),
            "NORMAL": w.accessor(mesh.vertex_normals),
        }
        doc["meshes"][0]["primitives"].append(
            {"attributes": attrs, "indices": w.accessor(mesh.faces, index=True)}
        )
        with self.assertRaisesRegex(InvalidInput, "Authored UV"):
            cut(w.finish(), [-0.2, -0.2, -0.2], [0.2, 0.2, 0.2])

    def test_constant_vertex_color_exact_encoding_and_cap_color(self):
        from workshop_render.geometry.glb_manifold_study import _decode_solid, _encode_solid

        mesh = tm.creation.cylinder(radius=1, height=2, sections=64)
        color = (np.array([17, 99, 231, 255], dtype=np.uint8), 5121, "VEC4", True)
        data = _encode_solid(mesh.vertices, mesh.faces, MAT, color)
        out = cut(data, [-0.2, -0.2, -1.1], [0.2, 0.2, 1.1])
        _, _, _, actual = _decode_solid(out.data)
        np.testing.assert_array_equal(actual[0], color[0])
        self.assertEqual(actual[1:], color[1:])

    def test_varying_color_rejected(self):
        from workshop_render.geometry.glb_surface_edit_study import _Writer

        mesh = tm.creation.box()
        doc = {
            "asset": {"version": "2.0"},
            "scene": 0,
            "scenes": [{"nodes": [0]}],
            "nodes": [{"mesh": 0}],
            "meshes": [{"primitives": []}],
        }
        w = _Writer(doc)
        attrs = {
            "POSITION": w.accessor(mesh.vertices, position=True),
            "COLOR_0": w.accessor(np.linspace(0, 1, len(mesh.vertices) * 3).reshape(-1, 3)),
        }
        doc["meshes"][0]["primitives"].append(
            {"attributes": attrs, "indices": w.accessor(mesh.faces, index=True)}
        )
        with self.assertRaisesRegex(InvalidInput, "Varying authored vertex color"):
            cut(w.finish(), [-0.2, -0.2, -0.2], [0.2, 0.2, 0.2])

    def test_overlapping_disconnected_positive_shells_rejected(self):
        mesh = tm.creation.box()
        vertices = np.concatenate([mesh.vertices, mesh.vertices + [0.3, 0, 0]])
        faces = np.concatenate([mesh.faces, mesh.faces + len(mesh.vertices)])
        with self.assertRaisesRegex(InvalidInput, "Overlapping or ambiguous"):
            cut(_encode(vertices, faces, MAT), [-0.1, -0.1, -0.1], [0.1, 0.1, 0.1])


if __name__ == "__main__":
    unittest.main()
