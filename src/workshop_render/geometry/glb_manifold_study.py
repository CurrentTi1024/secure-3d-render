"""Optional Manifold3D solid-box subtraction experiment, no production imports.

Only single-primitive static GLBs with uniform opaque material / constant color.
Output is a closed triangle boundary; no polygon smoothing or arbitrary CAD
solid claim. Mesh coordinates are baked in authored metres as in the narrow study.
"""

from __future__ import annotations

import hashlib
import io
from collections import defaultdict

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
    EditResult,
    _anchor,
    _bounded_vec,
    _closed_oriented,
    _decode,
    _encode,
    _json,
    _material,
    _triangle_areas,
    _volume,
)
from .glb_surface_edit_study import _accessor, _bin, _primitive_arrays, _world_matrices, _Writer


def _topology(v, f):
    """Exact-position index weld; reject pinched vertices and non-oriented edges."""
    vertices, inverse = np.unique(v, axis=0, return_inverse=True)
    f = inverse[f]
    require(_closed_oriented(f), "Solid requires watertight consistently oriented edges")
    require(len(np.unique(np.sort(f, axis=1), axis=0)) == len(f), "Duplicate faces unsupported")
    # Each vertex link must be one cycle, not two shells touching at a vertex.
    links = defaultdict(list)
    for a, b, c in f:
        links[int(a)].append((int(b), int(c)))
        links[int(b)].append((int(c), int(a)))
        links[int(c)].append((int(a), int(b)))
    for edges in links.values():
        graph = defaultdict(list)
        for x, y in edges:
            graph[x].append(y)
            graph[y].append(x)
        require(all(len(n) == 2 for n in graph.values()), "Nonmanifold vertex link")
        seen, stack = set(), [next(iter(graph))]
        while stack:
            x = stack.pop()
            if x not in seen:
                seen.add(x)
                stack.extend(graph[x])
        require(len(seen) == len(graph), "Disconnected vertex link (pinched solid)")

    source_volume = _volume(vertices, f)
    require(
        np.isfinite(source_volume) and source_volume > MIN_DIM_METRES**3,
        "Solid must have positive signed volume",
    )
    # Conservative disconnected-shell policy: allow disjoint positives and
    # strictly contained negative cavities; reject overlapping positive shells.
    # This is an AABB preflight, NOT geometric self-intersection certification.
    adjacency = defaultdict(set)
    for a, b, c in f:
        adjacency[int(a)].update((int(b), int(c)))
        adjacency[int(b)].update((int(a), int(c)))
        adjacency[int(c)].update((int(a), int(b)))
    component = np.full(len(vertices), -1, dtype=np.int64)
    groups = []
    for root in adjacency:
        if component[root] >= 0:
            continue
        idx = len(groups)
        members = []
        stack = [root]
        while stack:
            x = stack.pop()
            if component[x] < 0:
                component[x] = idx
                members.append(x)
                stack.extend(adjacency[x])
        groups.append(members)
    require(len(groups) <= 64, "Solid study shell budget exceeded")
    shells = []
    for idx, members in enumerate(groups):
        pts = vertices[members]
        sf = f[component[f[:, 0]] == idx]
        signed = _volume(vertices, sf)
        require(abs(signed) > MIN_DIM_METRES**3, "Degenerate shell volume")
        shells.append((pts.min(axis=0), pts.max(axis=0), signed))
    for i, (lo, hi, signed) in enumerate(shells):
        parents = 0
        for j, (other_lo, other_hi, other_signed) in enumerate(shells):
            if i == j:
                continue
            disjoint = np.any((hi < other_lo - EPS) | (lo > other_hi + EPS))
            contains = np.all(lo < other_lo - EPS) and np.all(hi > other_hi + EPS)
            contained = np.all(other_lo < lo - EPS) and np.all(other_hi > hi + EPS)
            if signed < 0 and other_signed > 0 and contained:
                parents += 1
            require(
                disjoint
                or (signed > 0 and other_signed < 0 and contains)
                or (signed < 0 and other_signed > 0 and contained),
                "Overlapping or ambiguous disconnected solid shells",
            )
        require(signed > 0 or parents == 1, "Cavity shell outside or ambiguous parent")

    # Exact duplicate coordinates were welded; drop unused vertices.
    used, remap = np.unique(f, return_inverse=True)
    vertices, f = vertices[used], remap.reshape(-1, 3)
    require((_triangle_areas(vertices, f) > EPS**2).all(), "Degenerate solid face")
    volume = _volume(vertices, f)
    require(
        np.isfinite(volume) and volume > MIN_DIM_METRES**3,
        "Solid must have positive signed volume",
    )
    return vertices, f, volume


def _manifold(m, vertices, faces, volume):
    native = m.Manifold(
        m.Mesh64(
            np.ascontiguousarray(vertices, dtype=np.float64),
            np.ascontiguousarray(faces, dtype=np.uint64),
        )
    )
    require(
        native.status() == m.Error.NoError and not native.is_empty(),
        "Manifold3D rejects source/result topology",
    )
    require(
        native.num_tri() == len(faces)
        and np.isclose(native.volume(), volume, rtol=1e-7, atol=1e-12),
        "Native conversion changed source/result geometry",
    )
    return native


def _decode_solid(data):
    """Retain an optional single constant COLOR_0, including encoding."""
    with decode_input():
        inspect_glb(data, max_faces=MAX_STUDY_FACES, max_texture_pixels=0)
        doc = _json(data)
        require(
            len(doc.get("meshes", [])) == 1
            and len(doc["meshes"][0].get("primitives", [])) == 1
            and not doc.get("extensionsUsed"),
            "Only one mesh and primitive supported",
        )
        prim = doc["meshes"][0]["primitives"][0]
        require(
            set(prim["attributes"]) in ({"POSITION"}, {"POSITION", "COLOR_0"}),
            "Authored UV, normal, tangent or other attributes unsupported; do not discard",
        )
        if "COLOR_0" not in prim["attributes"]:
            v, f, mat = _decode(data)
            return v, f, mat, None
        mat = _material(doc, prim)
        raw = _bin(data)
        attrs, f = _primitive_arrays(doc, raw, prim)
        color, a = _accessor(doc, raw, prim["attributes"]["COLOR_0"])
        require(np.all(color == color[0]), "Varying authored vertex color unsupported")
        world = _world_matrices(doc)
        mesh_nodes = [i for i in world if "mesh" in doc["nodes"][i]]
        require(len(mesh_nodes) == 1, "Only one geometry instance supported")
        transform = world[mesh_nodes[0]]
        require(
            np.linalg.det(transform[:3, :3]) > EPS,
            "Reflected or singular solid transform unsupported",
        )
        v = tm.transform_points(attrs["POSITION"], transform)
        require(
            np.isfinite(v).all() and np.abs(v).max() <= MAX_ABS_METRES,
            "Geometry outside study limits",
        )
        return (
            v,
            f,
            mat,
            (color[0].copy(), a["componentType"], a["type"], a.get("normalized", False)),
        )


def _encode_solid(v, f, material, color):
    if color is None:
        return _encode(v, f, material)
    raw, ct, typ, normalized = color
    prim = {}
    doc = {
        "asset": {"version": "2.0", "generator": "Workshop solid study"},
        "scene": 0,
        "scenes": [{"nodes": [0]}],
        "nodes": [{"mesh": 0}],
        "meshes": [{"primitives": [prim]}],
    }
    writer = _Writer(doc)
    encoded = np.tile(raw, (len(v), 1))
    attrs = {"POSITION": writer.accessor(v, position=True)}
    attrs["COLOR_0"] = len(doc["accessors"])
    accessor = {
        "bufferView": writer.view(encoded.tobytes(), 34962),
        "componentType": ct,
        "count": len(v),
        "type": typ,
    }
    if normalized:
        accessor["normalized"] = True
    doc["accessors"].append(accessor)
    prim.update(attributes=attrs, indices=writer.accessor(f, index=True), mode=4)
    if material is not None:
        doc["materials"] = [material]
        prim["material"] = 0
    return writer.finish()


def subtract_solid_glb(data, *, cutter_min_m, cutter_max_m):
    """Subtract bounded AABB from a closed source, preserve uniform material.

    Dependency must be supplied explicitly by the isolated study execution;
    no implicit fallback to open clipping. A valid input must be a genuinely
    embedded non-self-intersecting orientable boundary; the topology/volume
    checks here do not constitute an exhaustive self-intersection detector.
    """
    require(type(data) is bytes, "Immutable GLB bytes are required")
    try:
        import manifold3d as m
    except ImportError as exc:
        raise RuntimeError("Optional study dependency manifold3d unavailable") from exc
    lo, hi = _bounded_vec(cutter_min_m), _bounded_vec(cutter_max_m)
    require((hi - lo >= MIN_DIM_METRES).all(), "Invalid cutter extents")
    source_hash = hashlib.sha256(data).hexdigest()
    v, f, material, color = _decode_solid(data)
    v, f, source_volume = _topology(v, f)
    require((np.ptp(v, axis=0) >= MIN_DIM_METRES).all(), "Degenerate source solid bounds")
    with decode_input():
        solid = _manifold(m, v, f, source_volume)
        cutter = m.Manifold.cube(tuple(hi - lo)).translate(tuple(lo))
        intersection = solid ^ cutter
        require(intersection.status() == m.Error.NoError, "Solid intersection failed")
        removed_volume = intersection.volume()
        require(
            removed_volume > max(source_volume * 1e-9, MIN_DIM_METRES**3),
            "Cutter removes no positive solid volume",
        )
        result = solid - cutter
        require(
            result.status() == m.Error.NoError and not result.is_empty(),
            "Cutter removes whole solid or subtraction invalid",
        )
        require(0 < result.num_tri() <= MAX_RESULT_FACES, "Solid result face budget exceeded")
        remaining_volume = result.volume()
        require(
            remaining_volume > MIN_DIM_METRES**3
            and np.isclose(
                source_volume - removed_volume, remaining_volume, rtol=1e-6, atol=1e-12
            ),
            "Solid volume conservation failed",
        )
        mesh = result.to_mesh64()
        rv, rf, rv_volume = _topology(
            np.asarray(mesh.vert_properties)[:, :3], np.asarray(mesh.tri_verts, dtype=np.int64)
        )
        require(
            np.isclose(rv_volume, remaining_volume, rtol=1e-6, atol=1e-12)
            and (np.ptp(rv, axis=0) >= MIN_DIM_METRES).all(),
            "Invalid Boolean output bounds/volume",
        )
        # A single uniform opaque source material applies to all original and
        # newly created cutter faces, so no UV/color/normal is silently lost.
        output = _encode_solid(rv, rf, material, color)
        inspect_glb(output, max_faces=MAX_RESULT_FACES, max_texture_pixels=0)
        scene = tm.load_scene(
            io.BytesIO(output), file_type="glb", process=False, allow_remote=False
        )
        require(len(scene.graph.nodes_geometry) == 1, "Derived GLB roundtrip failed")
        transform, key = scene.graph[scene.graph.nodes_geometry[0]]
        cv, cf, cvol = _topology(
            tm.transform_points(scene.geometry[key].vertices, transform),
            np.asarray(scene.geometry[key].faces, dtype=np.int64),
        )
        _manifold(m, cv, cf, cvol)
        require(
            len(cf) == len(rf)
            and np.isclose(cvol, remaining_volume, rtol=1e-5, atol=1e-12)
            and np.allclose(cv.min(axis=0), rv.min(axis=0), rtol=0, atol=3e-6)
            and np.allclose(cv.max(axis=0), rv.max(axis=0), rtol=0, atol=3e-6),
            "Float32 export changed solid bounds/topology/volume",
        )
        out_doc = _json(output)
        out_prim = out_doc["meshes"][0]["primitives"][0]
        out_color = None
        if "COLOR_0" in out_prim["attributes"]:
            rows, a = _accessor(out_doc, _bin(output), out_prim["attributes"]["COLOR_0"])
            require(np.all(rows == rows[0]), "Derived color varies")
            out_color = (rows[0], a["componentType"], a["type"], a.get("normalized", False))
        require(
            (color is None and out_color is None)
            or (
                color is not None
                and out_color is not None
                and color[1:] == out_color[1:]
                and np.array_equal(color[0], out_color[0])
            ),
            "Derived color changed",
        )
        require(
            _json(output).get("materials") == (None if material is None else [material]),
            "Derived material changed",
        )
    require(hashlib.sha256(data).hexdigest() == source_hash, "Source bytes changed")
    return EditResult(
        data=output,
        original_sha256=source_hash,
        derived_sha256=hashlib.sha256(output).hexdigest(),
        mode="manifold_box",
        original_faces=len(f),
        result_faces=len(cf),
        original_anchor_m=_anchor(v),
        result_anchor_m=_anchor(cv),
        source_area_m2=float(_triangle_areas(v, f).sum()),
        result_area_m2=float(_triangle_areas(cv, cf).sum()),
        source_volume_m3=source_volume,
        result_volume_m3=cvol,
    )
