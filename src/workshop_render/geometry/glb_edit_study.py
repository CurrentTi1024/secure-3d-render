"""Experimental GLB-only cutting, deliberately outside the production Render routes.

Exact triangle clipping for an open surface window, and analytic AABB-minus-AABB
solid subtraction. No general mesh Boolean is claimed. Coordinates are authored
GLB metres, Y up; the result is not recentered. Input bytes are never changed.
"""

from __future__ import annotations

import hashlib
import io
import json
import math
import struct
from collections import Counter
from dataclasses import dataclass

import numpy as np
import trimesh as tm

from ..errors import decode_input
from ..strict_json import strict_loads
from .glb import inspect_glb, require

# Intentionally conservative study limits, not the production upload budget.
MAX_STUDY_FACES = 10_000
MAX_RESULT_FACES = 100_000
EPS = 1e-9  # metres; reject sub-micrometre ambiguity
MAX_ABS_METRES = 20.0
MIN_DIM_METRES = 1e-4


@dataclass(frozen=True)
class EditResult:
    data: bytes
    original_sha256: str
    derived_sha256: str
    mode: str
    original_faces: int
    result_faces: int
    original_anchor_m: tuple[float, float, float]
    result_anchor_m: tuple[float, float, float]
    source_area_m2: float
    result_area_m2: float
    source_volume_m3: float | None
    result_volume_m3: float | None


def _json(data):
    size = struct.unpack_from("<I", data, 12)[0]
    return strict_loads(data[20 : 20 + size])


def _bounded_vec(values):
    require(
        isinstance(values, (list, tuple))
        and len(values) == 3
        and all(type(v) in (int, float) and math.isfinite(v) for v in values),
        "Cutter coordinates must be finite numeric triples in authored metres",
    )
    result = np.asarray(values, dtype=float)
    require(np.abs(result).max() <= MAX_ABS_METRES, "Cutter outside study coordinate range")
    return result


def _material(meta, primitive):
    """Allow only an opaque, uniform glTF PBR material. Copy it losslessly."""
    require(
        not meta.get("images") and not meta.get("textures"), "Textures unsupported in study"
    )
    materials = meta.get("materials", [])
    index = primitive.get("material")
    if index is None:
        require(not materials, "Unused or ambiguous materials unsupported")
        return None
    require(index == 0 and len(materials) == 1, "Only one opaque material supported")
    material = materials[0]
    require(
        isinstance(material, dict)
        and not set(material).difference(
            {"name", "pbrMetallicRoughness", "emissiveFactor", "doubleSided", "alphaMode"}
        )
        and material.get("alphaMode", "OPAQUE") == "OPAQUE",
        "Unsupported material; no texture/alpha/extension loss is allowed",
    )
    pbr = material.get("pbrMetallicRoughness", {})
    require(
        isinstance(pbr, dict)
        and not set(pbr).difference({"baseColorFactor", "metallicFactor", "roughnessFactor"}),
        "Only uniform PBR factors supported",
    )
    factors = [pbr.get("metallicFactor", 1), pbr.get("roughnessFactor", 1)]
    for key, owner, length in (("baseColorFactor", pbr, 4), ("emissiveFactor", material, 3)):
        if key in owner:
            require(
                isinstance(owner[key], list) and len(owner[key]) == length, "Invalid material"
            )
            factors.extend(owner[key])
    require(
        all(type(x) in (int, float) and math.isfinite(x) and 0 <= x <= 1 for x in factors),
        "Invalid material factor",
    )
    require(type(material.get("doubleSided", False)) is bool, "Invalid sidedness")
    return material


def _decode(data):
    with decode_input():
        inspect_glb(data, max_faces=MAX_STUDY_FACES, max_texture_pixels=0)
        meta = _json(data)
        require(
            len(meta.get("meshes", [])) == 1
            and len(meta.get("scenes", [])) == 1
            and not meta.get("extensionsUsed")
            and len(meta["meshes"][0].get("primitives", [])) == 1,
            "Only a single mesh, primitive and scene are supported",
        )
        prim = meta["meshes"][0]["primitives"][0]
        require(
            set(prim["attributes"]) == {"POSITION"},
            "Authored UV, normal, tangent or vertex-color attributes unsupported; do not discard",
        )
        material = _material(meta, prim)
        scene = tm.load_scene(
            io.BytesIO(data), file_type="glb", process=False, allow_remote=False
        )
        require(len(scene.graph.nodes_geometry) == 1, "Only one geometry instance supported")
        transform, key = scene.graph[scene.graph.nodes_geometry[0]]
        require(
            np.isfinite(transform).all()
            and np.allclose(transform[3], [0, 0, 0, 1], rtol=0, atol=EPS)
            and np.linalg.det(transform[:3, :3]) > EPS,
            "Unsupported transform (projective, reflected or singular)",
        )
        mesh = scene.geometry[key]
        vertices = np.asarray(tm.transform_points(mesh.vertices, transform), dtype=float)
        faces = np.asarray(mesh.faces, dtype=np.int64)
        require(
            vertices.ndim == 2
            and vertices.shape[1] == 3
            and len(vertices) >= 3
            and faces.ndim == 2
            and faces.shape[1] == 3
            and 0 < len(faces) <= MAX_RESULT_FACES
            and np.isfinite(vertices).all()
            and np.abs(vertices).max() <= MAX_ABS_METRES
            and faces.min() >= 0
            and faces.max() < len(vertices),
            "Geometry outside study limits",
        )
        require((_triangle_areas(vertices, faces) > EPS**2).all(), "Degenerate source face")
        return vertices, faces, material


def _triangle_areas(vertices, faces):
    tri = vertices[faces]
    return np.linalg.norm(np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]), axis=1) / 2


def _volume(vertices, faces):
    # Shift the origin for numerical stability (closed surfaces only).
    tri = vertices[faces] - vertices.mean(axis=0)
    return float(np.einsum("ij,ij->i", tri[:, 0], np.cross(tri[:, 1], tri[:, 2])).sum() / 6)


def _anchor(vertices):
    lo, hi = vertices.min(axis=0), vertices.max(axis=0)
    pos = (lo + hi) / 2
    pos[1] = lo[1]
    return tuple(float(x) for x in pos)


class _Builder:
    def __init__(self):
        self.vertices = []
        self.faces = []
        self.ids = {}

    def vertex(self, point):
        # A 1 pm grid avoids double boundary vertices in independently clipped faces.
        # This is much finer than float32 GLB export precision within our study range.
        key = tuple(float(x) for x in np.round(point, 12))
        if key not in self.ids:
            self.ids[key] = len(self.vertices)
            self.vertices.append(key)
        return self.ids[key]

    def polygon(self, points):
        if len(points) < 3:
            return
        for j in range(1, len(points) - 1):
            a, b, c = points[0], points[j], points[j + 1]
            if np.linalg.norm(np.cross(b - a, c - a)) <= EPS**2:
                continue
            indices = self.vertex(a), self.vertex(b), self.vertex(c)
            if len(set(indices)) == 3:
                self.faces.append(indices)
                require(
                    len(self.faces) <= MAX_RESULT_FACES, "Study result face budget exceeded"
                )

    def result(self):
        require(bool(self.faces), "Cutter would remove the whole model")
        return np.asarray(self.vertices, dtype=float), np.asarray(self.faces, dtype=np.int64)


def _clip_halfspace(poly, axis, bound, sign):
    """Partition a polygon into cutter-inside and cutter-outside.

    An entire polygon lying on the cutter's plane stays outside: touching a
    boundary alone does not remove positive area. Crossing points are snapped
    to the exact plane after linear interpolation.
    """
    if len(poly) < 3:
        return [], []
    values = [float((p[axis] - bound) * sign) for p in poly]
    values = [0.0 if abs(v) <= EPS else v for v in values]
    if max(values) <= 0:
        return [], list(poly)
    if min(values) >= 0:
        return list(poly), []
    inner, outer = [], []
    for i, p in enumerate(poly):
        q = poly[(i + 1) % len(poly)]
        vp, vq = values[i], values[(i + 1) % len(poly)]
        if vp >= 0:
            inner.append(p)
        if vp <= 0:
            outer.append(p)
        if (vp < 0 < vq) or (vq < 0 < vp):
            t = vp / (vp - vq)
            crossing = p + t * (q - p)
            crossing[axis] = bound
            inner.append(crossing)
            outer.append(crossing)
    return inner, outer


def _surface_window(vertices, faces, lo, hi):
    """Remove surface strictly inside the rectangular cutter, with no fake cap."""
    builder = _Builder()
    for face in faces:
        remainder = list(vertices[face])
        for axis in range(3):
            for bound, sign in ((lo[axis], 1), (hi[axis], -1)):
                remainder, outside = _clip_halfspace(remainder, axis, bound, sign)
                builder.polygon(outside)
                if len(remainder) < 3:
                    break
            if len(remainder) < 3:
                break
        # Whatever survives all six planes is strictly inside the cutter.
    return builder.result()


def _closed_oriented(faces):
    counts = Counter()
    directions = Counter()
    for a, b, c in faces:
        for u, v in ((a, b), (b, c), (c, a)):
            if u == v:
                return False
            edge = (min(u, v), max(u, v))
            counts[edge] += 1
            directions[edge] += 1 if u < v else -1
    return bool(counts) and all(n == 2 and directions[e] == 0 for e, n in counts.items())


def _weld(vertices, faces):
    builder = _Builder()
    welded = np.asarray([builder.vertex(v) for v in vertices], dtype=np.int64)[faces]
    return np.asarray(builder.vertices, dtype=float), welded


def _box_bounds(vertices, faces):
    """A conservative recognizer: every oriented triangle tiles an AABB side."""
    v, f = _weld(vertices, faces)
    lo, hi = v.min(axis=0), v.max(axis=0)
    dims = hi - lo
    require((dims >= MIN_DIM_METRES).all(), "Solid box must have nonzero extents")
    require(_closed_oriented(f), "Solid study requires a watertight, consistently wound box")
    side_areas = np.zeros((3, 2), dtype=float)
    for tri in v[f]:
        normal = np.cross(tri[1] - tri[0], tri[2] - tri[0])
        sides = [
            (axis, side)
            for axis in range(3)
            for side, plane in enumerate((lo[axis], hi[axis]))
            if np.max(np.abs(tri[:, axis] - plane)) <= EPS
        ]
        require(len(sides) == 1, "Analytic solid subtraction only supports axis-aligned boxes")
        axis, side = sides[0]
        require(
            (normal[axis] > 0 if side else normal[axis] < 0),
            "Box surface must face outward",
        )
        side_areas[axis, side] += abs(float(normal[axis])) / 2
    expected = np.asarray([dims[(i + 1) % 3] * dims[(i + 2) % 3] for i in range(3)])
    require(
        np.allclose(side_areas, expected[:, None], rtol=1e-7, atol=EPS**2)
        and np.isclose(_volume(v, f), np.prod(dims), rtol=1e-7, atol=EPS**3),
        "Model does not tile an exact solid box",
    )
    return lo, hi


def _axis_parts(lo, hi, cut_lo, cut_hi):
    vals = [lo, hi]
    for p in (cut_lo, cut_hi):
        if lo + EPS < p < hi - EPS:
            vals.append(p)
    result = sorted(set(vals))
    require(
        all(b - a >= MIN_DIM_METRES for a, b in zip(result, result[1:])),
        "Solid cut creates a feature below study minimum size",
    )
    return result


def _box_difference(vertices, faces, lo, hi):
    """Exact rectilinear box-minus-box via occupied-cell boundary extraction.

    Unlike vtkBooleanOperationPolyDataFilter this also handles disjoint nested
    shells, without relying on fragile triangle intersection/coplanar behaviour.
    """
    lower, upper = _box_bounds(vertices, faces)
    a, b = np.maximum(lower, lo), np.minimum(upper, hi)
    require((b - a >= MIN_DIM_METRES).all(), "Cutter must remove positive solid volume")
    grid = [_axis_parts(lower[i], upper[i], a[i], b[i]) for i in range(3)]
    dims = tuple(len(x) - 1 for x in grid)
    occupied = set()
    for i, j, k in np.ndindex(dims):
        cell = (i, j, k)
        mid = np.array([(grid[d][c] + grid[d][c + 1]) / 2 for d, c in enumerate(cell)])
        if not np.all((mid > a) & (mid < b)):
            occupied.add(cell)
    builder = _Builder()
    # Cell face corner order, consistent outward normal in right-handed axes.
    quads = {
        (0, -1): [(0, 0, 0), (0, 0, 1), (0, 1, 1), (0, 1, 0)],
        (0, 1): [(1, 0, 0), (1, 1, 0), (1, 1, 1), (1, 0, 1)],
        (1, -1): [(0, 0, 0), (1, 0, 0), (1, 0, 1), (0, 0, 1)],
        (1, 1): [(0, 1, 0), (0, 1, 1), (1, 1, 1), (1, 1, 0)],
        (2, -1): [(0, 0, 0), (0, 1, 0), (1, 1, 0), (1, 0, 0)],
        (2, 1): [(0, 0, 1), (1, 0, 1), (1, 1, 1), (0, 1, 1)],
    }
    for cell in sorted(occupied):
        for (axis, direction), corners in quads.items():
            neighbor = list(cell)
            neighbor[axis] += direction
            if tuple(neighbor) in occupied:
                continue
            builder.polygon(
                [
                    np.array([grid[d][c + corner[d]] for d, c in enumerate(cell)])
                    for corner in corners
                ]
            )
    result_v, result_f = builder.result()
    expected_volume = float(np.prod(upper - lower) - np.prod(b - a))
    require(
        expected_volume > 0
        and _closed_oriented(result_f)
        and np.isclose(_volume(result_v, result_f), expected_volume, rtol=1e-7, atol=EPS**3),
        "Solid cut not a valid oriented boundary or unexpected volume",
    )
    return result_v, result_f, float(np.prod(upper - lower)), expected_volume


def _encode(vertices, faces, material):
    """Minimal GLB 2.0 writer preserving supported material factors exactly."""
    pos = vertices.astype("<f4")
    idx = faces.astype("<u4").ravel()
    b = pos.tobytes() + idx.tobytes()
    prim = {"attributes": {"POSITION": 0}, "indices": 1, "mode": 4}
    doc = {
        "asset": {"version": "2.0", "generator": "Workshop GLB edit study"},
        "scene": 0,
        "scenes": [{"nodes": [0]}],
        "nodes": [{"mesh": 0}],
        "meshes": [{"primitives": [prim]}],
        "buffers": [{"byteLength": len(b)}],
        "bufferViews": [
            {"buffer": 0, "byteOffset": 0, "byteLength": pos.nbytes, "target": 34962},
            {"buffer": 0, "byteOffset": pos.nbytes, "byteLength": idx.nbytes, "target": 34963},
        ],
        "accessors": [
            {
                "bufferView": 0,
                "componentType": 5126,
                "count": len(pos),
                "type": "VEC3",
                "min": pos.min(axis=0).tolist(),
                "max": pos.max(axis=0).tolist(),
            },
            {
                "bufferView": 1,
                "componentType": 5125,
                "count": len(idx),
                "type": "SCALAR",
                "min": [int(idx.min())],
                "max": [int(idx.max())],
            },
        ],
    }
    if material is not None:
        doc["materials"] = [material]
        prim["material"] = 0
    raw = json.dumps(doc, ensure_ascii=True, separators=(",", ":"), allow_nan=False).encode()
    raw += b" " * ((-len(raw)) % 4)
    return (
        struct.pack("<4sIII4s", b"glTF", 2, 28 + len(raw) + len(b), len(raw), b"JSON")
        + raw
        + struct.pack("<I4s", len(b), b"BIN\0")
        + b
    )


def edit_glb(data, *, mode, cutter_min_m, cutter_max_m):
    """Return a new validated GLB; caller owns source/derived asset persistence.

    surface_window: exact triangle clipping; deliberately NO solid cap.
    solid_box: analytic rectangular solid minus rectangular cutter; closed output.
    """
    require(type(data) is bytes, "Immutable GLB bytes are required")
    require(mode in {"surface_window", "solid_box"}, "Unsupported edit mode")
    source_hash = hashlib.sha256(data).hexdigest()
    lo, hi = _bounded_vec(cutter_min_m), _bounded_vec(cutter_max_m)
    require((hi - lo >= MIN_DIM_METRES).all(), "Invalid cutter extents")
    v, f, material = _decode(data)
    require(
        (np.ptp(v, axis=0) >= MIN_DIM_METRES).all(),
        "Study requires nonzero three-dimensional model bounds",
    )
    original_area = float(_triangle_areas(v, f).sum())
    source_volume = result_volume = None
    if mode == "surface_window":
        out_v, out_f = _surface_window(v, f, lo, hi)
        require(
            original_area - float(_triangle_areas(out_v, out_f).sum()) > EPS**2,
            "Cutter does not remove positive surface area",
        )
    else:
        out_v, out_f, source_volume, result_volume = _box_difference(v, f, lo, hi)
    require(
        (np.ptp(out_v, axis=0) >= MIN_DIM_METRES).all(),
        "Cut result has degenerate model bounds",
    )
    out = _encode(out_v, out_f, material)
    # Enforce the real production GLB static importer and a tighter actual
    # round-trip geometry check. No zero-area face, changed material or loss of
    # closed topology can be returned after float32 encoding.
    inspect_glb(out, max_faces=MAX_RESULT_FACES, max_texture_pixels=0)
    cooked = tm.load_scene(io.BytesIO(out), file_type="glb", process=False, allow_remote=False)
    require(len(cooked.graph.nodes_geometry) == 1, "Derived GLB round-trip failed")
    transform, key = cooked.graph[cooked.graph.nodes_geometry[0]]
    cv = tm.transform_points(cooked.geometry[key].vertices, transform)
    cf = np.asarray(cooked.geometry[key].faces, dtype=np.int64)
    require(
        len(cf) == len(out_f)
        and (_triangle_areas(cv, cf) > EPS**2).all()
        and np.allclose(cv.min(axis=0), out_v.min(axis=0), rtol=0, atol=3e-6)
        and np.allclose(cv.max(axis=0), out_v.max(axis=0), rtol=0, atol=3e-6),
        "Derived GLB does not preserve edited geometry at float32 precision",
    )
    result_area = float(_triangle_areas(cv, cf).sum())
    require(
        np.isclose(result_area, _triangle_areas(out_v, out_f).sum(), rtol=1e-4, atol=EPS**2),
        "Derived area changed after GLB round-trip",
    )
    require(
        _json(out).get("materials") == (None if material is None else [material]),
        "Derived material changed",
    )
    if mode == "solid_box":
        wv, wf = _weld(cv, cf)
        require(
            _closed_oriented(wf) and np.isclose(_volume(wv, wf), result_volume, rtol=1e-4),
            "Derived solid not closed or expected volume changed",
        )
    else:
        require(result_area < original_area, "Surface cut removed no area after serialization")
    require(hashlib.sha256(data).hexdigest() == source_hash, "Source bytes changed")
    return EditResult(
        data=out,
        original_sha256=source_hash,
        derived_sha256=hashlib.sha256(out).hexdigest(),
        mode=mode,
        original_faces=len(f),
        result_faces=len(cf),
        original_anchor_m=_anchor(v),
        result_anchor_m=_anchor(cv),
        source_area_m2=original_area,
        result_area_m2=result_area,
        source_volume_m3=source_volume,
        result_volume_m3=result_volume,
    )
