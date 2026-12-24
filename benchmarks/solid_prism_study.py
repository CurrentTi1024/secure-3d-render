"""Isolated controlled GLB solid-prism material/provenance study. Not a production route."""

import base64
import copy
import hashlib
import io
import json
import math
import os
import sys
import time
from pathlib import Path

import numpy as np
import trimesh as tm
from PIL import Image, ImageDraw

from workshop_render.errors import InvalidInput
from workshop_render.geometry.glb import inspect_glb, posed, read, require
from workshop_render.geometry.glb_edit_study import _anchor
from workshop_render.geometry.glb_manifold_study import _topology
from workshop_render.geometry.glb_surface_edit_study import (
    _bin,
    _image_bytes,
    _json,
    _primitive_arrays,
    _world_matrices,
    _Writer,
    inspect_surface_source,
)
from workshop_render.geometry.prism_cut import build_cutter, signed_area, validated
from workshop_render.surface_projection import canonical_frame

_dll_handle = (
    os.add_dll_directory(os.environ["MANIFOLD_DLL_DIR"])
    if os.name == "nt" and os.getenv("MANIFOLD_DLL_DIR")
    else None
)
import manifold3d as m  # noqa: E402

TOL = 3e-7
SWEEP_BUDGET = 1_000_000
PAIR_BUDGET = 100_000
MAX_FACES = 10000
MAX_OUTPUT = 100000
WALL = {
    "name": "Workshop cut cavity wall",
    "pbrMetallicRoughness": {
        "baseColorFactor": [0.24, 0.30, 0.36, 1],
        "metallicFactor": 0.0,
        "roughnessFactor": 0.85,
    },
}


def exact_contact(a, b, shared):
    """Exact rational predicate for ambiguous contacts of stored float inputs."""
    from fractions import Fraction as F

    def xyz(p):
        return tuple(F(float(x)) for x in p)

    def sub(x, y):
        return tuple(a - b for a, b in zip(x, y))

    def add(x, y):
        return tuple(a + b for a, b in zip(x, y))

    def mul(x, t):
        return tuple(a * t for a in x)

    def dot(x, y):
        return sum(a * b for a, b in zip(x, y))

    def cr(x, y):
        return (x[1] * y[2] - x[2] * y[1], x[2] * y[0] - x[0] * y[2], x[0] * y[1] - x[1] * y[0])

    def cr2(x, y):
        return x[0] * y[1] - x[1] * y[0]

    a, b, s = [xyz(x) for x in a], [xyz(x) for x in b], [xyz(x) for x in shared]
    normal = cr(sub(a[1], a[0]), sub(a[2], a[0]))
    other = cr(sub(b[1], b[0]), sub(b[2], b[0]))
    da = [dot(sub(v, b[0]), other) for v in a]
    db = [dot(sub(v, a[0]), normal) for v in b]
    if min(da) > 0 or max(da) < 0 or min(db) > 0 or max(db) < 0:
        return True
    direction = cr(normal, other)
    if any(direction):
        # Noncoplanar shared edge can only intersect along that shared edge.
        if len(s) == 2:
            return True
        axis = max(range(3), key=lambda i: abs(direction[i]))

        def section_values(poly, dist):
            pts = [p[axis] for p, d in zip(poly, dist) if d == 0]
            for i in range(3):
                j = (i + 1) % 3
                if dist[i] * dist[j] < 0:
                    pts.append(
                        poly[i][axis]
                        + dist[i] / (dist[i] - dist[j]) * (poly[j][axis] - poly[i][axis])
                    )
            return pts

        pa, pb = section_values(a, da), section_values(b, db)
        if not pa or not pb:
            return True
        lo = max(min(pa), min(pb))
        hi = min(max(pa), max(pb))
        return lo > hi or (len(s) == 1 and lo == hi == s[0][axis])
    # Distinct parallel planes were rejected above by signs.
    if any(da) or any(db):
        return True
    axis = max(range(3), key=lambda i: abs(normal[i]))

    def project(p):
        return tuple(v for i, v in enumerate(p) if i != axis)

    a, b, s = list(map(project, a)), list(map(project, b)), list(map(project, s))
    sign = 1 if cr2(sub(b[1], b[0]), sub(b[2], b[0])) > 0 else -1
    poly = a
    for i, p in enumerate(b):
        edge = sub(b[(i + 1) % 3], p)
        vals = [sign * cr2(edge, sub(x, p)) for x in poly]
        new = []
        for k, x in enumerate(poly):
            j = (k + 1) % len(poly)
            v, w = vals[k], vals[j]
            if v >= 0:
                new.append(x)
            if v * w < 0:
                new.append(add(x, mul(sub(poly[j], x), v / (v - w))))
        poly = list(dict.fromkeys(new))
        if not poly:
            return True
    if not s:
        return False
    if len(s) == 1:
        return all(x == s[0] for x in poly)
    d = sub(s[1], s[0])
    axis = max(range(2), key=lambda i: abs(d[i]))
    return all(
        cr2(d, sub(x, s[0])) == 0
        and min(s[0][axis], s[1][axis]) <= x[axis] <= max(s[0][axis], s[1][axis])
        for x in poly
    )


def permitted_contact(a, b, shared):
    n = np.cross(a[1] - a[0], a[2] - a[0])
    n /= np.linalg.norm(n)
    k = np.cross(b[1] - b[0], b[2] - b[0])
    k /= np.linalg.norm(k)
    da = (a - b[0]) @ k
    db = (b - a[0]) @ n
    if np.all(da > TOL) or np.all(da < -TOL) or np.all(db > TOL) or np.all(db < -TOL):
        return True
    if len(shared) == 2 and np.linalg.norm(np.cross(n, k)) > 1e-5:
        return True
    if len(shared) == 1:
        # Strictly separated nonshared vertices on one side of the other's
        # plane imply the sole intersection is the common topological vertex.
        for tri, dist in ((a, da), (b, db)):
            vals = dist[np.any(tri != shared[0], axis=1)]
            if len(vals) == 2 and (np.all(vals > TOL) or np.all(vals < -TOL)):
                return True
    # No tolerance-based acceptance for ambiguous or nearly coplanar contacts.
    return exact_contact(a, b, shared)


def require_no_self_intersection(v, f):
    """Bounded conservative pair test after exact topology weld.
    Reject any non-topological contact, coplanar overlap or ambiguous near-parallel case.
    Not a formal exact-arithmetic CAD predicate; default conservative rejection.
    """
    tri = v[f]
    lo = tri.min(axis=1)
    hi = tri.max(axis=1)
    order = np.argsort(lo[:, 0], kind="stable")
    starts = lo[order, 0]
    sweep_work = pairs = 0
    for ix, i in enumerate(order):
        end = np.searchsorted(starts, hi[i, 0] + TOL, side="right")
        cand = order[ix + 1 : end]
        sweep_work += len(cand)
        require(sweep_work <= SWEEP_BUDGET, "Solid broad-phase work limit")
        cand = cand[
            np.all(
                (hi[cand, 1:] >= lo[i, 1:] - TOL) & (lo[cand, 1:] <= hi[i, 1:] + TOL), axis=1
            )
        ]
        pairs += len(cand)
        require(pairs <= PAIR_BUDGET, "Solid triangle-pair work limit")
        for j in cand:
            shared = v[np.intersect1d(f[i], f[j])]
            if not permitted_contact(tri[i], tri[j], shared):
                raise InvalidInput("Solid self-intersection or ambiguous triangle contact")
    return sweep_work, pairs


def single_component(v, f):
    graph = [set() for _ in v]
    for a, b, c in f:
        graph[a].update([b, c])
        graph[b].update([a, c])
        graph[c].update([a, b])
    seen = set()
    stack = [int(f[0, 0])]
    while stack:
        i = stack.pop()
        if i not in seen:
            seen.add(i)
            stack.extend(graph[i] - seen)
    require(len(seen) == len(v), "Only one connected shell; nested/disjoint ambiguous")


def polygon_from_wire(frame, selection):
    r = np.asarray(frame["right"])
    u = np.asarray(frame["up"])
    z = np.cross(r, u)
    basis = np.column_stack([r, u, z])
    center = np.asarray(frame["centerM"]) @ basis
    span = frame["spanM"]
    scale = np.array([span * frame["width"] / frame["height"], -span])
    shape = selection["shape"]
    if shape == "polygon":
        p = np.asarray(selection["points"])
    else:
        left, top, right, bottom = selection["bbox"]
        if shape == "rectangle":
            p = np.array([[left, top], [right, top], [right, bottom], [left, bottom]], float)
        else:
            cx, cy = (left + right) / 2, (top + bottom) / 2
            rx, ry = (right - left) / 2, (bottom - top) / 2
            rmax = max(abs(rx * scale[0]), abs(ry * scale[1]))
            tol = max(0.0001, span / frame["height"] / 2)
            n = max(16, math.ceil(math.pi / math.acos(max(-1.0, 1 - tol / rmax))))
            n = ((n + 3) // 4) * 4
            require(n <= 64, "Ellipse cap")
            a = np.arange(n) * 2 * np.pi / n
            p = np.column_stack([cx + rx * np.cos(a), cy + ry * np.sin(a)])
    return validated(center[:2] + (p - 0.5) * scale)


def source_manifold(data):
    inspect_glb(data, max_faces=MAX_FACES)
    doc = _json(data)
    raw = _bin(data)
    require(
        not doc.get("extensionsUsed") and len(doc.get("meshes", [])) == 1,
        "Only one active static mesh",
    )
    world = _world_matrices(doc)
    nodes = [i for i in world if "mesh" in doc["nodes"][i]]
    require(len(nodes) == 1, "Only one active geometry instance")
    ni = nodes[0]
    mat = world[ni]
    require(np.linalg.det(mat[:3, :3]) > 1e-9, "Positive affine transform required")
    props = []
    faces = []
    offset = 0
    counts = []
    primitive_by_id = {}
    face_attrs = []
    face_xyz = []
    prims = doc["meshes"][0]["primitives"]
    require(1 <= len(prims) <= 8, "Primitive limit")
    # Reserve deterministic run order, IDs not serialized into GLB.
    first = m.Manifold.reserve_ids(len(prims))
    run_idx = [0]
    for i, prim in enumerate(prims):
        attrs, f = _primitive_arrays(doc, raw, prim)
        require(
            set(attrs) in ({"POSITION", "NORMAL", "TEXCOORD_0"}, {"POSITION", "NORMAL"}),
            "Study requires POSITION,NORMAL, optional TEXCOORD_0; never discard attrs",
        )
        require("material" in prim, "Authored material required")
        material = doc["materials"][prim["material"]]
        require(
            not material.get("normalTexture")
            and not material.get("extensions")
            and material.get("alphaMode", "OPAQUE") == "OPAQUE",
            "Only opaque source w/o normal maps",
        )
        used, remap = np.unique(f, return_inverse=True)
        f = remap.reshape(-1, 3)
        wp = tm.transform_points(attrs["POSITION"][used], mat)
        if "TEXCOORD_0" in attrs:
            uv = attrs["TEXCOORD_0"][used]
        else:
            require(
                not any("Texture" in key for key in material)
                and not any(
                    "Texture" in key for key in material.get("pbrMetallicRoughness", {})
                ),
                "Textured material without UV",
            )
            uv = np.zeros((len(used), 2))  # internal only; no fake exported UV
        row = np.column_stack([wp, attrs["NORMAL"][used], uv])
        props.append(row)
        faces.append(f + offset)
        offset += len(row)
        counts.append(len(f))
        run_idx.append(run_idx[-1] + 3 * len(f))
        primitive_by_id[first + i] = i
        face_attrs.extend(row[f][:, :, 3:])
        face_xyz.extend(row[f][:, :, :3])
    prop = np.concatenate(props)
    f = np.concatenate(faces)
    require(len(f) <= MAX_FACES, "Source face limit")
    v, wf, vol = _topology(prop[:, :3], f)
    single_component(v, wf)
    sweep, pairs = require_no_self_intersection(v, wf)
    # Exact merge vectors keep per-property vertices for UV/normal seams.
    _, first_indices, inverse = np.unique(
        prop[:, :3], axis=0, return_inverse=True, return_index=True
    )
    roots = first_indices[inverse]
    merge_from = np.flatnonzero(roots != np.arange(len(prop)))
    mesh = m.Mesh64(
        np.ascontiguousarray(prop, np.float64),
        np.ascontiguousarray(f, np.uint64),
        merge_from_vert=np.ascontiguousarray(merge_from, np.uint64),
        merge_to_vert=np.ascontiguousarray(roots[merge_from], np.uint64),
        run_index=np.array(run_idx, np.uint64),
        run_original_id=np.arange(first, first + len(prims), dtype=np.uint32),
        face_id=np.arange(len(f), dtype=np.uint64),
    )
    solid = m.Manifold(mesh)
    require(
        solid.status() == m.Error.NoError and not solid.is_empty(), "Native source topology"
    )
    require(
        solid.num_tri() == len(f)
        and math.isclose(solid.volume(), vol, rel_tol=1e-7, abs_tol=1e-10),
        "Native source geometry changed",
    )
    return (
        doc,
        raw,
        ni,
        mat,
        solid,
        vol,
        primitive_by_id,
        np.asarray(face_xyz),
        np.asarray(face_attrs),
        len(f),
        sweep,
        pairs,
    )


def verified_source_attrs(points, attrs, source_f, face_props):
    # Provenance face_id must support every surviving corner; native merging
    # across unrelated source triangles is conservatively rejected here.
    ab = source_f[1] - source_f[0]
    ac = source_f[2] - source_f[0]
    basis = np.column_stack([ab, ac])
    coeff = np.linalg.lstsq(basis, (points - source_f[0]).T, rcond=None)[0].T
    weights = np.column_stack([1 - coeff.sum(axis=1), coeff])
    require(
        np.allclose(weights @ source_f, points, rtol=0, atol=1e-7)
        and weights.min() >= -1e-6
        and weights.max() <= 1 + 1e-6,
        "Native face provenance spans unsupported triangle",
    )
    expected = weights @ face_props
    require(
        np.allclose(attrs, expected, rtol=1e-6, atol=1e-6),
        "Source UV/normal values not preserved",
    )


def subtract(data, selection, depth, through, view="front"):
    t = time.perf_counter()
    source_sha = hashlib.sha256(data).hexdigest()
    cap = inspect_surface_source(data, max_faces=MAX_FACES)
    frame, _ = canonical_frame(cap, source_sha, view)
    cutter_info = build_cutter(frame, selection, depth, through)
    profile = polygon_from_wire(frame, selection)
    (
        info,
        raw,
        ni,
        mat,
        solid,
        vol,
        source_ids,
        face_xyz,
        face_attrs,
        source_faces,
        sweep,
        pairs,
    ) = source_manifold(data)
    section2 = m.CrossSection([profile])
    area = abs(signed_area(profile))
    require(
        math.isclose(section2.area(), area, rel_tol=1e-6, abs_tol=1e-12),
        "Native cross-section differs from validated profile",
    )
    lo, hi = cutter_info.lo[2], cutter_info.hi[2]
    basis = cutter_info.basis
    cutter = (
        section2.extrude(float(hi - lo))
        .translate((0, 0, float(lo)))
        .transform(np.column_stack([basis, np.zeros(3)]).tolist())
        .as_original()
    )
    cutter_id = cutter.original_id()
    require(
        cutter_id >= 0
        and cutter.status() == m.Error.NoError
        and math.isclose(cutter.volume(), area * (hi - lo), rel_tol=1e-6, abs_tol=1e-12),
        "Invalid cutter solid",
    )
    intersection = solid ^ cutter
    removed = intersection.volume()
    require(
        intersection.status() == m.Error.NoError and removed > max(vol * 1e-9, 1e-12),
        "Cutter removes no solid volume",
    )
    derived = solid - cutter
    require(
        derived.status() == m.Error.NoError
        and not derived.is_empty()
        and 0 < derived.num_tri() <= MAX_OUTPUT,
        "Boolean rejected or whole-solid removal",
    )
    require(
        math.isclose(derived.volume(), vol - removed, rel_tol=1e-6, abs_tol=1e-10),
        "Volume conservation",
    )
    mesh = derived.to_mesh64()
    outv = np.asarray(mesh.vert_properties)
    outf = np.asarray(mesh.tri_verts, dtype=np.int64)
    require(outv.shape[1] == 8, "Expected source property channels")
    ids = list(mesh.run_original_id)
    idx = list(mesh.run_index)
    face_ids = list(mesh.face_id)
    require(
        idx[0] == 0
        and idx[-1] == outf.size
        and len(idx) == len(ids) + 1
        and len(face_ids) == len(outf),
        "Native provenance missing",
    )
    require(
        set(ids) <= set(source_ids) | {cutter_id} and cutter_id in ids,
        "Cutter material provenance missing",
    )
    doc = copy.deepcopy(info)
    doc["meshes"][0]["primitives"] = []
    if WALL in doc["materials"]:
        wall_index = doc["materials"].index(WALL)
    else:
        doc["materials"].append(copy.deepcopy(WALL))
        wall_index = len(doc["materials"]) - 1
    writer = _Writer(doc)
    img_hash = []
    for orig, new in zip(info.get("images", []), doc.get("images", [])):
        blob = _image_bytes(info, raw, orig)
        new["bufferView"] = writer.view(blob)
        img_hash.append(hashlib.sha256(blob).hexdigest())
    inverse = np.linalg.inv(mat)
    wall_faces = 0
    source_out = 0
    provenance_checked = 0
    for ri, idv in enumerate(ids):
        start, end = idx[ri] // 3, idx[ri + 1] // 3
        faces = outf[start:end]
        if not len(faces):
            continue
        if idv == cutter_id:
            require(mesh.backside(ri), "Wall orientation missing")
            # Neutral opaque wall; do not invent UVs or reuse source texture.
            xyz = tm.transform_points(outv[faces.ravel(), :3], inverse)
            tri = xyz.reshape(-1, 3, 3)
            normal = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
            normal /= np.linalg.norm(normal, axis=1)[:, None]
            attrs = {
                "POSITION": writer.accessor(xyz, position=True),
                "NORMAL": writer.accessor(np.repeat(normal, 3, axis=0)),
            }
            newface = np.arange(len(xyz), dtype=np.uint32).reshape(-1, 3)
            doc["meshes"][0]["primitives"].append(
                {
                    "attributes": attrs,
                    "indices": writer.accessor(newface, index=True),
                    "material": wall_index,
                }
            )
            wall_faces += len(faces)
        else:
            # Validate per-corner property weights against original provenance.
            for j, f in enumerate(faces):
                old = face_ids[start + j]
                require(0 <= old < len(face_xyz), "Unknown source face provenance")
                verified_source_attrs(outv[f, :3], outv[f, 3:], face_xyz[old], face_attrs[old])
                provenance_checked += 1
            used, remap = np.unique(faces, return_inverse=True)
            vals = outv[used]
            normal = vals[:, 3:6].copy()
            require((np.linalg.norm(normal, axis=1) > 1e-9).all(), "Ambiguous source normal")
            normal /= np.linalg.norm(normal, axis=1)[:, None]
            oldprim = info["meshes"][0]["primitives"][source_ids[idv]]
            attrs = {
                "POSITION": writer.accessor(
                    tm.transform_points(vals[:, :3], inverse), position=True
                ),
                "NORMAL": writer.accessor(normal),
            }
            if "TEXCOORD_0" in oldprim["attributes"]:
                attrs["TEXCOORD_0"] = writer.accessor(vals[:, 6:8])
            doc["meshes"][0]["primitives"].append(
                {
                    "attributes": attrs,
                    "indices": writer.accessor(remap.reshape(-1, 3), index=True),
                    "material": oldprim["material"],
                }
            )
            source_out += len(faces)
    require(wall_faces > 0 and provenance_checked == source_out, "No wall provenance")
    output = writer.finish()
    inspect_glb(output, max_faces=MAX_OUTPUT)
    read(output)
    outdoc = _json(output)
    outraw = _bin(output)
    rv = []
    rf = []
    off = 0
    for prim in outdoc["meshes"][0]["primitives"]:
        a, f = _primitive_arrays(outdoc, outraw, prim)
        wp = tm.transform_points(a["POSITION"], mat)
        rv.append(wp)
        rf.append(f + off)
        off += len(wp)
    rv, rf, out_volume = _topology(np.concatenate(rv), np.concatenate(rf))
    single_component(rv, rf)
    sw2, p2 = require_no_self_intersection(rv, rf)
    require(
        math.isclose(out_volume, derived.volume(), rel_tol=1e-6, abs_tol=1e-10),
        "Float32 output volume changed",
    )
    require(
        outdoc["materials"][: len(info["materials"])] == info["materials"]
        and outdoc["materials"][wall_index] == WALL,
        "Material mutation",
    )
    require(
        img_hash
        == [
            hashlib.sha256(_image_bytes(outdoc, outraw, x)).hexdigest()
            for x in outdoc.get("images", [])
        ],
        "Texture mutation",
    )
    require(hashlib.sha256(data).hexdigest() == source_sha, "Source changed")
    lo0 = np.array(cap["boundsMinM"])
    hi0 = np.array(cap["boundsMaxM"])
    delta = np.asarray(_anchor(rv)) - _anchor(np.vstack([lo0, hi0]))
    require((np.abs(delta) <= 1e-8).all(), "Origin would change")
    return output, {
        "sourceFaces": source_faces,
        "resultFaces": len(rf),
        "wallFaces": wall_faces,
        "sourceFaceProvenanceChecked": source_out,
        "sourceVolumeM3": vol,
        "removedM3": removed,
        "resultVolumeM3": out_volume,
        "profileAreaM2": area,
        "deterministicSha": hashlib.sha256(output).hexdigest(),
        "anchorDeltaM": delta.tolist(),
        "sourcePairs": pairs,
        "resultPairs": p2,
        "sourceSweep": sweep,
        "resultSweep": sw2,
        "elapsedSeconds": time.perf_counter() - t,
        "imageShaPreserved": bool(img_hash),
        "materialPreserved": True,
    }


def textured_cabinet(two_materials=False):
    # Synthetic closed cuboid 1.6m x 2m x .7m, 24 seam vertices, 12 triangles.
    doc = {
        "asset": {"version": "2.0"},
        "scene": 0,
        "scenes": [{"nodes": [0]}],
        "nodes": [{"mesh": 0}],
        "meshes": [{"primitives": []}],
        "materials": [
            {
                "name": "Cabinet exterior",
                "pbrMetallicRoughness": {
                    "baseColorTexture": {"index": 0},
                    "metallicFactor": 0.1,
                    "roughnessFactor": 0.75,
                },
            }
        ],
        "images": [{"mimeType": "image/png"}],
        "textures": [{"source": 0}],
    }
    if two_materials:
        doc["materials"].append(
            {
                "name": "Gray side panels",
                "pbrMetallicRoughness": {"baseColorFactor": [0.72, 0.75, 0.78, 1]},
            }
        )
    w = _Writer(doc)
    im = Image.new("RGB", (512, 512), (215, 224, 231))
    d = ImageDraw.Draw(im)
    d.rectangle((16, 18, 496, 65), fill=(185, 201, 214), outline=(125, 145, 159), width=3)
    d.rectangle((29, 86, 360, 434), fill=(118, 158, 178), outline=(85, 115, 133), width=5)
    d.rectangle((380, 86, 494, 435), fill=(201, 214, 223), outline=(147, 170, 184), width=3)
    d.rectangle((395, 114, 480, 192), fill=(58, 84, 99))
    d.ellipse((410, 225, 427, 242), fill=(53, 157, 106))
    d.ellipse((442, 225, 459, 242), fill=(223, 159, 48))
    for y in range(285, 360, 12):
        d.line((401, y, 474, y), fill=(124, 150, 166), width=4)
    d.rectangle((20, 451, 492, 492), fill=(182, 196, 207))
    fp = io.BytesIO()
    im.save(fp, format="PNG")
    doc["images"][0]["bufferView"] = w.view(fp.getvalue())
    x0, x1, y0, y1, z0, z1 = -0.8, 0.8, 0.0, 2.0, -0.35, 0.35
    quad = [
        [(x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1)],
        [(x1, y0, z0), (x0, y0, z0), (x0, y1, z0), (x1, y1, z0)],
        [(x0, y0, z0), (x0, y0, z1), (x0, y1, z1), (x0, y1, z0)],
        [(x1, y0, z1), (x1, y0, z0), (x1, y1, z0), (x1, y1, z1)],
        [(x0, y1, z1), (x1, y1, z1), (x1, y1, z0), (x0, y1, z0)],
        [(x0, y0, z0), (x1, y0, z0), (x1, y0, z1), (x0, y0, z1)],
    ]
    group_sets = [[0], [1, 2, 3, 4, 5]] if two_materials else [list(range(6))]
    for mid, group in enumerate(group_sets):
        p = []
        n = []
        uv = []
        f = []
        for i in group:
            pos = np.asarray(quad[i], float)
            norm = np.cross(pos[1] - pos[0], pos[2] - pos[0])
            norm /= np.linalg.norm(norm)
            j = len(p)
            p.extend(pos)
            n.extend([norm] * 4)
            uv.extend([[0, 0], [1, 0], [1, 1], [0, 1]])
            f.extend([[j, j + 1, j + 2], [j, j + 2, j + 3]])
        attrs = {
            "POSITION": w.accessor(np.asarray(p), position=True),
            "NORMAL": w.accessor(np.asarray(n)),
            "TEXCOORD_0": w.accessor(np.asarray(uv, float)),
        }
        doc["meshes"][0]["primitives"].append(
            {
                "attributes": attrs,
                "indices": w.accessor(np.asarray(f), index=True),
                "material": mid,
            }
        )
    return w.finish()


SELECTS = {
    "rectangle": {"shape": "rectangle", "bbox": [0.36, 0.35, 0.55, 0.55]},
    "circle": {
        "shape": "ellipse",
        "bbox": [0.38, 0.37, 0.52, 0.57],
    },  # width .14*1000 equals .20*700
    "ellipse": {"shape": "ellipse", "bbox": [0.35, 0.39, 0.56, 0.55]},
    "convex": {
        "shape": "polygon",
        "points": [[0.35, 0.43], [0.44, 0.34], [0.56, 0.42], [0.53, 0.58], [0.39, 0.58]],
    },
    "concave": {
        "shape": "polygon",
        "points": [
            [0.35, 0.35],
            [0.56, 0.35],
            [0.56, 0.44],
            [0.44, 0.44],
            [0.44, 0.57],
            [0.35, 0.57],
        ],
    },
}


def main(out):
    out = Path(out)
    out.mkdir(exist_ok=True, parents=True)
    data = textured_cabinet(two_materials=True)
    (out / "source.glb").write_bytes(data)
    cap = inspect_surface_source(data, max_faces=MAX_FACES)
    frame, _ = canonical_frame(cap, hashlib.sha256(data).hexdigest(), "front")
    cases = []
    for name, selection in SELECTS.items():
        for label, depth in [("shallow", 200.0), ("through", frame["depthMaxMm"])]:
            output, r = subtract(data, selection, depth, label == "through")
            second, _ = subtract(data, selection, depth, label == "through")
            require(second == output, "Result not byte deterministic")
            expected = r["profileAreaM2"] * depth / 1000
            assert math.isclose(r["removedM3"], expected, abs_tol=2e-7, rel_tol=1e-6), (
                name,
                label,
                r,
            )
            r.update(
                shape=name, depth=label, byteDeterministic=True, expectedRemovedM3=expected
            )
            cases.append(r)
            (out / f"{name}-{label}.glb").write_bytes(output)
            print(json.dumps(r), flush=True)
    (out / "report.json").write_text(json.dumps(cases, indent=2), encoding="utf-8")
    # Native VTK source and results, same exact camera.
    from workshop_render import renderer
    from workshop_render.runtime import configure_device

    os.environ.setdefault("RENDER_DEVICE", "auto")
    configure_device()

    def pose(b):
        return posed([({"id": "solid", "position": [0, 0, 0], "rotation": [0, 0, 0]}, read(b))])

    try:
        for view in ["front", "iso"]:
            before = renderer.render(pose(data), {"view": view})
            cam = {k: before[k] for k in ("view", "azimuth", "elevation", "span", "center")}
            b = base64.b64decode(before["image"])
            (out / f"{view}-source.png").write_bytes(b)
            tiles = [("SOURCE", Image.open(io.BytesIO(b)).convert("RGB"))]
            for row in cases:
                name, dep = row["shape"], row["depth"]
                b = base64.b64decode(
                    renderer.render(pose((out / f"{name}-{dep}.glb").read_bytes()), cam)[
                        "image"
                    ]
                )
                (out / f"{view}-{name}-{dep}.png").write_bytes(b)
                tiles.append((f"{name} {dep}", Image.open(io.BytesIO(b)).convert("RGB")))
            sheet = Image.new("RGB", (4 * 360, 3 * 275), "#f4f6fa")
            draw = ImageDraw.Draw(sheet)
            for i, (label, img) in enumerate(tiles):
                x = (i % 4) * 360
                y = (i // 4) * 275
                img.thumbnail((352, 248))
                sheet.paste(img, (x + (360 - img.width) // 2, y + 22))
                draw.text((x + 10, y + 4), label, fill="black")
            sheet.save(out / f"{view}-contact.png")
    finally:
        renderer.close_window()


if __name__ == "__main__":
    main(sys.argv[1])
