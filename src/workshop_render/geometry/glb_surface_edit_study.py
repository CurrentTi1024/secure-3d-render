"""Multi-primitive GLB surface-window clipping study (not routed in production).

Retains authored node transforms, primitive material bindings and image bytes.
Clipping interpolates original local vertex attributes through barycentric
coordinates. Exact geometry means piecewise-linear triangle clipping subject
to GLB float32 serialization; no Boolean solid or cap is implied.
"""
from __future__ import annotations

import copy
import hashlib
import io
import json
import re
import struct
from dataclasses import dataclass

import numpy as np
import trimesh as tm

from ..errors import decode_input
from .glb import inspect_glb, require
from .glb_edit_study import (
    EPS,
    MAX_ABS_METRES,
    MAX_RESULT_FACES,
    MAX_STUDY_FACES,
    MIN_DIM_METRES,
    _anchor,
    _bounded_vec,
    _clip_halfspace,
    _json,
    _triangle_areas,
)

_DTYPES = {5121: np.dtype("<u1"), 5123: np.dtype("<u2"), 5125: np.dtype("<u4"),
           5126: np.dtype("<f4")}
_WIDTHS = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4}
# Explicit experiment ceiling; default remains conservative (10k).
MAX_EXPERIMENT_FACES = 1_000_000
MAX_EXPERIMENT_RESULT_FACES = 1_500_000
MAX_BOUNDARY_FACES = 25_000


@dataclass(frozen=True)
class SurfaceEditResult:
    data: bytes
    original_sha256: str
    derived_sha256: str
    original_faces: int
    result_faces: int
    source_area_m2: float
    result_area_m2: float
    edited_primitives: int
    removed_primitives: int
    unchanged_primitives: int
    boundary_candidates: int
    image_sha256: tuple[str, ...]
    original_anchor_m: tuple[float, float, float]
    result_anchor_m: tuple[float, float, float]


def _number_array(value, size):
    require(isinstance(value, list) and len(value) == size
            and all(type(x) in (int, float) and np.isfinite(x) for x in value),
            "Invalid node transform")
    return np.asarray(value, dtype=float)


def _local_matrix(node):
    if "matrix" in node:
        require(not any(k in node for k in ("translation", "rotation", "scale")),
                "Node cannot define both matrix and TRS")
        mat = _number_array(node["matrix"], 16).reshape(4, 4).T
    else:
        t = _number_array(node.get("translation", [0, 0, 0]), 3)
        q = _number_array(node.get("rotation", [0, 0, 0, 1]), 4)
        s = _number_array(node.get("scale", [1, 1, 1]), 3)
        require(np.isclose(np.linalg.norm(q), 1, rtol=0, atol=1e-5),
                "Non-unit node rotation")
        mat = tm.transformations.quaternion_matrix([q[3], q[0], q[1], q[2]])
        mat[:3, :3] = mat[:3, :3] @ np.diag(s)
        mat[:3, 3] = t
    require(
        np.isfinite(mat).all() and np.allclose(mat[3], [0, 0, 0, 1], rtol=0, atol=EPS)
        and np.linalg.matrix_rank(mat[:3, :3]) == 3,
        "Singular or projective node transform unsupported",
    )
    return mat


def _world_matrices(doc):
    require(len(doc.get("scenes", [])) == 1 and doc.get("scene", 0) == 0,
            "Study supports one active GLB scene")
    result = {}

    def visit(index, parent):
        require(type(index) is int and index not in result and 0 <= index < len(doc["nodes"]),
                "Invalid scene graph")
        node = doc["nodes"][index]
        mat = parent @ _local_matrix(node)
        require(np.isfinite(mat).all(), "Invalid world transform")
        result[index] = mat
        for child in node.get("children", []):
            visit(child, mat)

    for root in doc["scenes"][0]["nodes"]:
        visit(root, np.eye(4))
    require(len(result) == len(doc["nodes"]), "Inactive/hidden node graph unsupported")
    return result


def _index(items, index, description):
    # Negative Python indices, booleans and exported floats are not glTF references.
    require(type(index) is int and 0 <= index < len(items),
            f"Invalid {description} index")
    return items[index]


def _validate_surface_refs(doc, raw):
    """Surface editing cannot preserve ambiguous or invalid glTF references."""
    require(len(doc["buffers"]) == 1, "Surface edit requires one binary buffer")
    length = doc["buffers"][0]["byteLength"]
    require(type(length) is int and 0 < length <= len(raw) <= length + 3,
            "Invalid declared GLB buffer size")
    views, accessors = doc["bufferViews"], doc["accessors"]
    for view in views:
        require(type(view["buffer"]) is int and view["buffer"] == 0,
                "Invalid binary buffer reference")
        offset, size = view.get("byteOffset", 0), view["byteLength"]
        require(type(offset) is int and type(size) is int
                and 0 <= offset < length and 0 < size <= length - offset,
                "Invalid bufferView range")
    for accessor in accessors:
        require(type(accessor["count"]) is int and accessor["count"] > 0,
                "Invalid accessor count")
        _index(views, accessor["bufferView"], "accessor bufferView")
    for node in doc["nodes"]:
        if "mesh" in node:
            _index(doc["meshes"], node["mesh"], "node mesh")
    require(type(doc.get("scene", 0)) is int and doc.get("scene", 0) == 0,
            "Invalid active scene index")
    for mesh in doc["meshes"]:
        for primitive in mesh["primitives"]:
            require(type(primitive.get("mode", 4)) is int
                    and primitive.get("mode", 4) == 4, "Surface edit supports triangles only")
            for attribute in primitive["attributes"].values():
                _index(accessors, attribute, "primitive accessor")
            if "indices" in primitive:
                _index(accessors, primitive["indices"], "primitive indices")
            if "material" in primitive:
                _index(doc.get("materials", []), primitive["material"], "primitive material")
    for image in doc.get("images", []):
        _index(views, image["bufferView"], "image bufferView")
    for texture in doc.get("textures", []):
        _index(doc.get("images", []), texture["source"], "texture image")
        if "sampler" in texture:
            _index(doc.get("samplers", []), texture["sampler"], "texture sampler")


def _bin(data):
    n = struct.unpack_from("<I", data, 12)[0]
    return memoryview(data)[n + 28:]


def _accessor(doc, raw, index):
    a = _index(doc["accessors"], index, "accessor")
    view = _index(doc["bufferViews"], a["bufferView"], "accessor bufferView")
    dtype = _DTYPES.get(a["componentType"])
    width = _WIDTHS.get(a["type"])
    require(dtype is not None and width is not None, "Unsupported glTF accessor encoding")
    n = a["count"]
    offset = a.get("byteOffset", 0)
    start = view.get("byteOffset", 0)
    stride = view.get("byteStride", width * dtype.itemsize)
    require(
        type(n) is int and n > 0 and type(start) is int and start >= 0
        and type(offset) is int and type(stride) is int and offset >= 0
        and offset % dtype.itemsize == 0 and start % dtype.itemsize == 0
        and stride >= width * dtype.itemsize and stride % dtype.itemsize == 0
        and offset + (n - 1) * stride + width * dtype.itemsize <= view["byteLength"]
        and start + view["byteLength"] <= len(raw),
        "Out-of-range or misaligned glTF accessor",
    )
    array = np.ndarray((n, width), dtype=dtype, buffer=raw, offset=start + offset,
                       strides=(stride, dtype.itemsize)).copy()
    require(np.isfinite(array).all(), "Nonfinite glTF vertex attribute")
    return array, a


def _primitive_arrays(doc, raw, primitive):
    attrs = {}
    for name, index in primitive["attributes"].items():
        arr, a = _accessor(doc, raw, index)
        normalized = a.get("normalized", False)
        require(type(normalized) is bool, "Invalid normalized accessor")
        ct = a["componentType"]
        if name == "POSITION" or name == "NORMAL":
            require(ct == 5126 and a["type"] == "VEC3" and not normalized,
                    "POSITION/NORMAL must be float32 VEC3")
        elif re.fullmatch(r"TEXCOORD_[0-3]", name):
            require(a["type"] == "VEC2" and ((ct == 5126 and not normalized)
                                             or (ct in (5121, 5123) and normalized)),
                    "Unsupported UV accessor")
        elif name == "COLOR_0":
            require(a["type"] in ("VEC3", "VEC4")
                    and ((ct == 5126 and not normalized)
                         or (ct in (5121, 5123) and normalized)), "Unsupported color accessor")
        else:
            require(False, "Unsupported attribute (e.g. TANGENT); refusing silent loss: " + name)
        arr = arr.astype(float) / np.iinfo(arr.dtype).max if normalized else arr.astype(float)
        if name == "COLOR_0":
            require(np.all((arr >= 0) & (arr <= 1)), "Invalid vertex color")
        if name == "NORMAL":
            require(np.allclose(np.linalg.norm(arr, axis=1), 1, atol=2e-4, rtol=0),
                    "Authored normals must be unit vectors")
        attrs[name] = arr
    require("POSITION" in attrs, "Missing positions")
    require(all(len(a) == len(attrs["POSITION"]) for a in attrs.values()),
            "Mismatched attribute lengths")
    if "indices" in primitive:
        idx, a = _accessor(doc, raw, primitive["indices"])
        require(a["type"] == "SCALAR" and a["componentType"] in (5121, 5123, 5125)
                and not a.get("normalized"), "Unsupported triangle indices")
        idx = idx.astype(np.int64).ravel()
    else:
        idx = np.arange(len(attrs["POSITION"]), dtype=np.int64)
    require(len(idx) % 3 == 0 and len(idx) >= 3 and idx.min() >= 0
            and idx.max() < len(attrs["POSITION"]), "Invalid triangle index range")
    if "material" in primitive:
        m = primitive["material"]
        require(type(m) is int and 0 <= m < len(doc.get("materials", [])), "Invalid material index")
        material = doc["materials"][m]
        refs = []
        for owner, keys in [
            (material, ("normalTexture", "occlusionTexture", "emissiveTexture")),
            (material.get("pbrMetallicRoughness", {}),
             ("baseColorTexture", "metallicRoughnessTexture"))
        ]:
            for key in keys:
                if key in owner:
                    info = owner[key]
                    coord = info.get("texCoord", 0)
                    require(type(coord) is int and f"TEXCOORD_{coord}" in attrs,
                            "Material references missing UV coordinates")
                    ref = info["index"]
                    require(type(ref) is int and 0 <= ref < len(doc.get("textures", [])),
                            "Invalid material texture index")
                    refs.append(ref)
        for ref in refs:
            texture = doc["textures"][ref]
            require(type(texture.get("source")) is int
                    and 0 <= texture["source"] < len(doc.get("images", [])),
                    "Invalid material image reference")
    # Stable attribute order makes output independent of JSON member order.
    return {k: attrs[k] for k in sorted(attrs)}, idx.reshape(-1, 3)


def _polygon_area(poly):
    if len(poly) < 3:
        return 0.0
    return sum(float(np.linalg.norm(np.cross(
        poly[j][:3] - poly[0][:3], poly[j + 1][:3] - poly[0][:3]
    ))) / 2 for j in range(1, len(poly) - 1))


def _cut_triangle(world_tri, lo, hi):
    # Each polygon vertex contains world xyz and barycentric weights in the
    # original primitive triangle. Interpolate weights at plane intersections.
    remainder = list(np.column_stack([world_tri, np.eye(3)]))
    outside = []
    for axis in range(3):
        for bound, sign in ((lo[axis], 1), (hi[axis], -1)):
            remainder, piece = _clip_halfspace(remainder, axis, bound, sign)
            if len(piece) >= 3:
                outside.append(piece)
            if len(remainder) < 3:
                break
        if len(remainder) < 3:
            break
    return outside, _polygon_area(remainder)


def _clip_primitive(attrs, faces, world_positions, lo, hi, budget, max_result_faces,
                    boundary_face_limit=None):
    """Classify triangles in bounded NumPy chunks; clip only boundary candidates."""
    if boundary_face_limit is None:
        boundary_face_limit = MAX_BOUNDARY_FACES
    retained, crossing = [], []
    source_area = removed = 0.0
    for start in range(0, len(faces), 65_536):
        block = faces[start:start + 65_536]
        tri = world_positions[block]
        areas = np.linalg.norm(np.cross(tri[:, 1] - tri[:, 0],
                                       tri[:, 2] - tri[:, 0]), axis=1) / 2
        require((areas > EPS ** 2).all(), "Degenerate authored face unsupported")
        source_area += float(areas.sum())
        lower, upper = tri.min(axis=1), tri.max(axis=1)
        possible = np.all((upper > lo + EPS) & (lower < hi - EPS), axis=1)
        # A triangle lying completely on a box plane is outside (touching).
        inside = possible & np.all((lower >= lo - EPS) & (upper <= hi + EPS), axis=1)
        boundary = possible & ~inside
        count = int(boundary.sum())
        budget[0] += count
        require(budget[0] <= boundary_face_limit, "Study boundary clipping budget exceeded")
        retained.append(block[~possible])
        crossing.append(block[boundary])
        removed += float(areas[inside].sum())
    values = {k: [] for k in attrs}
    output_faces = []
    original_vertices = len(world_positions)

    def append_triangle(original_face, weights, ids):
        points = weights @ world_positions[original_face]
        if float(np.linalg.norm(np.cross(points[1] - points[0], points[2] - points[0]))) <= EPS ** 2:
            return
        local_rows = {k: weights @ arr[original_face] for k, arr in attrs.items()}
        original_vertex = np.max(weights, axis=1) >= 1 - EPS
        if "NORMAL" in local_rows:
            rows = local_rows["NORMAL"]
            norms = np.linalg.norm(rows, axis=1)
            require((norms > EPS).all(), "Interpolated opposing normals are ambiguous")
            rows[~original_vertex] /= norms[~original_vertex, None]
        indices = []
        for i in range(3):
            if original_vertex[i]:
                indices.append(int(original_face[np.argmax(weights[i])]))
                continue
            # Share intersections within a source triangle, but do not weld
            # unrelated authored vertices or destroy UV/material seams.
            key = tuple(np.round(weights[i], 12))
            if key not in ids:
                ids[key] = original_vertices + len(values["POSITION"])
                for k in attrs:
                    values[k].append(local_rows[k][i])
            indices.append(ids[key])
        if len(set(indices)) == 3:
            output_faces.append(indices)
            require(len(output_faces) <= max_result_faces,
                    "Surface edit face budget exceeded")

    for group in crossing:
        for face in group:
            pieces, inside_area = _cut_triangle(world_positions[face], lo, hi)
            if inside_area <= EPS ** 2:
                output_faces.append(face.tolist())
                continue
            removed += inside_area
            ids = {}
            for poly in pieces:
                for j in range(1, len(poly) - 1):
                    append_triangle(face, np.array([poly[0][3:], poly[j][3:], poly[j + 1][3:]]), ids)
    if removed <= EPS ** 2:
        return attrs, faces, source_area, source_area, False
    if output_faces:
        retained.append(np.asarray(output_faces, dtype=np.int64))
    out_f = np.concatenate(retained, axis=0)
    if not len(out_f):
        require(np.isclose(removed, source_area, rtol=1e-6, atol=EPS ** 2),
                "Unexpected complete primitive loss")
        return None, None, source_area, 0.0, True
    require(len(out_f) <= max_result_faces, "Surface edit face budget exceeded")
    # Compact original indexed vertices without converting each triangle to
    # Python objects. Generated vertices append after the original index range.
    used, remapped = np.unique(out_f, return_inverse=True)
    out = {}
    for k, arr in attrs.items():
        if values[k]:
            arr = np.concatenate((arr, np.asarray(values[k], dtype=float)))
        out[k] = arr[used]
    return out, remapped.reshape(-1, 3), source_area, source_area - removed, True


class _Writer:
    def __init__(self, doc):
        self.doc = doc
        self.raw = bytearray()
        self.doc["bufferViews"] = []
        self.doc["accessors"] = []

    def view(self, data, target=None):
        self.raw.extend(b"\0" * ((-len(self.raw)) % 4))
        i = len(self.doc["bufferViews"])
        view = {"buffer": 0, "byteOffset": len(self.raw), "byteLength": len(data)}
        if target is not None:
            view["target"] = target
        self.doc["bufferViews"].append(view)
        self.raw.extend(data)
        return i

    def accessor(self, arr, index=False, position=False):
        arr = np.ascontiguousarray(arr, dtype="<u4" if index else "<f4")
        width = 1 if index else arr.shape[1]
        i = len(self.doc["accessors"])
        a = {
            "bufferView": self.view(arr.tobytes(), 34963 if index else 34962),
            "componentType": 5125 if index else 5126,
            "count": arr.size if index else len(arr),
            "type": "SCALAR" if index else f"VEC{width}",
        }
        if index:
            a.update(min=[int(arr.min())], max=[int(arr.max())])
        elif position:
            a.update(min=arr.min(axis=0).tolist(), max=arr.max(axis=0).tolist())
        self.doc["accessors"].append(a)
        return i

    def finish(self):
        self.raw.extend(b"\0" * ((-len(self.raw)) % 4))
        self.doc["buffers"] = [{"byteLength": len(self.raw)}]
        meta = json.dumps(self.doc, ensure_ascii=True, separators=(",", ":"),
                          allow_nan=False).encode()
        meta += b" " * ((-len(meta)) % 4)
        return (struct.pack("<4sIII4s", b"glTF", 2, 28 + len(meta) + len(self.raw),
                            len(meta), b"JSON") + meta
                + struct.pack("<I4s", len(self.raw), b"BIN\0") + self.raw)


def _image_bytes(doc, raw, image):
    view = doc["bufferViews"][image["bufferView"]]
    return bytes(raw[view.get("byteOffset", 0):
                     view.get("byteOffset", 0) + view["byteLength"]])


def _mark_edited(extras):
    # Geometry-derived source metadata no longer describes the output mesh.
    return {"workshopSurfaceEdited": True, "sourceExtras": extras}


def _mesh_stats(doc, raw):
    world = _world_matrices(doc)
    counts, areas, vertices = 0, 0.0, []
    for i, mat in world.items():
        node = doc["nodes"][i]
        if "mesh" not in node:
            continue
        for prim in doc["meshes"][node["mesh"]]["primitives"]:
            attrs, faces = _primitive_arrays(doc, raw, prim)
            v = tm.transform_points(attrs["POSITION"], mat)
            areas += float(_triangle_areas(v, faces).sum())
            counts += len(faces)
            vertices.append(v[np.unique(faces)])
    require(bool(vertices), "Cutter would remove the whole model")
    return counts, areas, np.vstack(vertices)



def inspect_surface_source(data, *, max_faces=MAX_STUDY_FACES, max_texture_pixels=4_000_000):
    """Static eligibility and tight authored bounds, independent of a chosen cut.

    Compute bounds from referenced vertices after each authored node transform,
    before the Render reanchor. Repeat the same primitive validation used by
    clipping, and reject mismatches with the renderer's source interpretation.
    A valid source is not a guarantee that every cutter can be applied.
    """
    require(type(data) is bytes, "Immutable GLB bytes are required")
    with decode_input():
        inspect_glb(data, max_faces=max_faces, max_texture_pixels=max_texture_pixels)
        doc, raw = _json(data), _bin(data)
        _validate_surface_refs(doc, raw)
        require(not doc.get("extensionsUsed"), "Unsupported GLB extensions")
        world = _world_matrices(doc)
        counts = 0
        points = []
        for i, mat in world.items():
            node = doc["nodes"][i]
            if "mesh" not in node:
                continue
            for prim in doc["meshes"][node["mesh"]]["primitives"]:
                attrs, faces = _primitive_arrays(doc, raw, prim)
                wp = tm.transform_points(attrs["POSITION"], mat)
                require(np.isfinite(wp).all() and np.abs(wp).max() <= MAX_ABS_METRES,
                        "Geometry outside bounded study world range")
                require((_triangle_areas(wp, faces) > EPS ** 2).all(),
                        "Degenerate authored face unsupported")
                counts += len(faces)
                require(counts <= max_faces, "Triangle budget exceeded")
                points.append(wp[np.unique(faces)])
        require(points and counts > 0, "Missing editable geometry")
        vertices = np.vstack(points)
        lower, upper = vertices.min(axis=0), vertices.max(axis=0)
        require((upper-lower >= MIN_DIM_METRES).all(), "Degenerate editable bounds")
        decoded = tm.load_scene(io.BytesIO(data), file_type="glb", process=False, allow_remote=False)
        require(
            sum(len(decoded.geometry[decoded.graph[n][1]].faces)
                for n in decoded.graph.nodes_geometry) == counts
            and np.isfinite(decoded.bounds).all()
            and np.allclose(decoded.bounds, np.vstack([lower,upper]), rtol=0, atol=1e-7),
            "Authored editable bounds disagree with Render loader",
        )
        return {"sourceFaces":counts,"boundsMinM":lower.tolist(),"boundsMaxM":upper.tolist()}


def _edit(data, lo, hi, max_result_faces, boundary_face_limit):
    original = _json(data)
    world = _world_matrices(original)
    raw = _bin(data)
    _validate_surface_refs(original, raw)
    require(not original.get("extensionsUsed"), "Unsupported GLB extensions")
    doc = copy.deepcopy(original)
    doc["meshes"] = []
    doc["nodes"] = copy.deepcopy(original["nodes"])
    writer = _Writer(doc)
    image_sha = []
    for orig, new in zip(original.get("images", []), doc.get("images", [])):
        pixels = _image_bytes(original, raw, orig)
        new["bufferView"] = writer.view(pixels)
        image_sha.append(hashlib.sha256(pixels).hexdigest())
    counts_before = counts_after = edited = removed = unchanged = 0
    area_before = expected_area = 0.0
    original_points = []
    boundary_budget = [0]
    for i, mat in world.items():
        node = original["nodes"][i]
        if "mesh" not in node:
            continue
        source_mesh = original["meshes"][node["mesh"]]
        out_mesh = copy.deepcopy(source_mesh)
        out_mesh["primitives"] = []
        any_changed = False
        for prim in source_mesh["primitives"]:
            attrs, faces = _primitive_arrays(original, raw, prim)
            wp = tm.transform_points(attrs["POSITION"], mat)
            require(np.isfinite(wp).all() and np.abs(wp).max() <= MAX_ABS_METRES,
                    "Geometry outside bounded study world range")
            original_points.append(wp[np.unique(faces)])
            av, af, a0, a1, changed = _clip_primitive(attrs, faces, wp, lo, hi, boundary_budget,
                                                        max_result_faces, boundary_face_limit)
            counts_before += len(faces)
            area_before += a0
            expected_area += a1
            any_changed |= changed
            if av is None:
                removed += 1
                continue
            edited += int(changed)
            unchanged += int(not changed)
            counts_after += len(af)
            require(counts_after <= max_result_faces, "Edited scene face budget exceeded")
            new_prim = copy.deepcopy(prim)
            new_prim["attributes"] = {k: writer.accessor(v, position=(k == "POSITION"))
                                      for k, v in av.items()}
            new_prim["indices"] = writer.accessor(af, index=True)
            if changed and "extras" in new_prim:
                new_prim["extras"] = _mark_edited(new_prim["extras"])
            out_mesh["primitives"].append(new_prim)
        if not out_mesh["primitives"]:
            del doc["nodes"][i]["mesh"]
            continue
        if any_changed and "extras" in out_mesh:
            out_mesh["extras"] = _mark_edited(out_mesh["extras"])
        # Instantiate a separate mesh per authored node, because differently
        # transformed occurrences of a shared mesh may intersect the cutter
        # differently. Keep node transforms and material refs unchanged.
        doc["nodes"][i]["mesh"] = len(doc["meshes"])
        doc["meshes"].append(out_mesh)
    require(counts_after > 0, "Cutter would remove the whole model")
    require(edited + removed > 0 and area_before > expected_area,
            "Cutter does not remove positive surface area")
    output = writer.finish()
    inspect_glb(output, max_faces=max_result_faces)
    check = _json(output)
    out_raw = _bin(output)
    count, area, result_points = _mesh_stats(check, out_raw)
    require(count == counts_after and np.isclose(area, expected_area, rtol=1e-5, atol=EPS ** 2)
            and area < area_before and (np.ptp(result_points, axis=0) >= MIN_DIM_METRES).all(),
            "Derived scene changed area/faces or has degenerate bounds")
    require(
        check.get("materials") == original.get("materials")
        and check.get("textures") == original.get("textures")
        and check.get("samplers") == original.get("samplers")
        and image_sha == [
            hashlib.sha256(_image_bytes(check, out_raw, image)).hexdigest()
            for image in check.get("images", [])
        ], "Derived scene material or image content changed",
    )
    # Validate through the same Trimesh loader as the actual Render GLB reader.
    decoded = tm.load_scene(io.BytesIO(output), file_type="glb", process=False, allow_remote=False)
    require(
        sum(len(decoded.geometry[decoded.graph[n][1]].faces)
            for n in decoded.graph.nodes_geometry) == counts_after
        and np.isfinite(decoded.bounds).all() and (decoded.extents > 1e-7).all(),
        "Derived scene incompatible with Render GLB loader",
    )
    return SurfaceEditResult(
        data=output, original_sha256=hashlib.sha256(data).hexdigest(),
        derived_sha256=hashlib.sha256(output).hexdigest(),
        original_faces=counts_before, result_faces=counts_after, source_area_m2=area_before,
        result_area_m2=area, edited_primitives=edited, removed_primitives=removed,
        unchanged_primitives=unchanged, boundary_candidates=boundary_budget[0],
        image_sha256=tuple(image_sha),
        original_anchor_m=_anchor(np.vstack(original_points)),
        result_anchor_m=_anchor(result_points),
    )


def edit_surface_glb(data, *, cutter_min_m, cutter_max_m, experimental_face_limit=MAX_STUDY_FACES,
                     result_face_limit=None, boundary_face_limit=None):
    """Clip all active static primitives in authored model metres; never cap."""
    require(type(data) is bytes, "Immutable GLB bytes are required")
    lo, hi = _bounded_vec(cutter_min_m), _bounded_vec(cutter_max_m)
    require((hi - lo >= MIN_DIM_METRES).all(), "Invalid cutter extents")
    require(type(experimental_face_limit) is int and 0 < experimental_face_limit <= MAX_EXPERIMENT_FACES,
            "Invalid experimental source face limit")
    max_result_faces = MAX_RESULT_FACES if experimental_face_limit <= MAX_STUDY_FACES else min(
        experimental_face_limit + MAX_BOUNDARY_FACES * 12, MAX_EXPERIMENT_RESULT_FACES)
    if result_face_limit is not None:
        require(type(result_face_limit) is int and 0 < result_face_limit <= max_result_faces,
                "Invalid result face limit")
        max_result_faces = result_face_limit
    if boundary_face_limit is not None:
        require(type(boundary_face_limit) is int and 0 < boundary_face_limit <= MAX_BOUNDARY_FACES,
                "Invalid boundary face limit")
    source_sha = hashlib.sha256(data).hexdigest()
    with decode_input():
        inspect_glb(data, max_faces=experimental_face_limit)
        result = _edit(data, lo, hi, max_result_faces, boundary_face_limit)
    require(hashlib.sha256(data).hexdigest() == source_sha, "Source bytes changed")
    return result
