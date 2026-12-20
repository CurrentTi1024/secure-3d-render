"""Offline static GLB display derivative. No runtime integration or source replacement."""

import argparse
import json
import struct
from pathlib import Path

import numpy as np
import vtk
from vtk.util.numpy_support import numpy_to_vtk, numpy_to_vtkIdTypeArray, vtk_to_numpy

from .geometry.glb import MAX_BYTES, inspect_glb


class Refused(ValueError):
    """The source or requested quality cannot safely be supported by this pass."""


def require(ok, detail):
    if not ok:
        raise Refused(detail)


def polydata(vertices, faces, ids=False):
    points = vtk.vtkPoints()
    points.SetData(numpy_to_vtk(np.ascontiguousarray(vertices), deep=True))
    cells = vtk.vtkCellArray()
    cells.SetData(
        3, numpy_to_vtkIdTypeArray(np.asarray(faces, dtype=np.int64).ravel(), deep=True)
    )
    poly = vtk.vtkPolyData()
    poly.SetPoints(points)
    poly.SetPolys(cells)
    if ids:
        poly.GetPointData().SetScalars(
            numpy_to_vtk(np.arange(len(vertices), dtype=np.int64), deep=True)
        )
    return poly


def view_array(meta, raw, index, dtype, width):
    a = meta["accessors"][index]
    v = meta["bufferViews"][a["bufferView"]]
    off = a.get("byteOffset", 0)
    stride = v.get("byteStride", dtype.itemsize * width)
    require(
        0 <= off
        and stride >= dtype.itemsize * width
        and off + (a["count"] - 1) * stride + dtype.itemsize * width <= v["byteLength"],
        "Accessor exceeds its buffer view.",
    )
    return np.ndarray(
        (a["count"], width),
        dtype=dtype,
        buffer=raw,
        offset=v.get("byteOffset", 0) + off,
        strides=(stride, dtype.itemsize),
    )


def sampled_distance(vertices, source, target, max_samples=512):
    locator = vtk.vtkImplicitPolyDataDistance()
    locator.SetInput(polydata(vertices, target))
    indices = np.linspace(0, len(source) - 1, min(len(source), max_samples), dtype=np.int64)
    triangles = vertices[source[indices]]
    points = np.concatenate((triangles.mean(axis=1), triangles.reshape(-1, 3)))
    return max(abs(locator.EvaluateFunction(point)) for point in points)


def simplify(data, target, max_relative_drift=0.005):
    require(
        isinstance(target, int) and target > 0 and 0 < max_relative_drift <= 0.05,
        "Use a positive triangle target and a drift threshold between 0% and 5%.",
    )
    inspect_glb(data)
    length = struct.unpack_from("<I", data, 12)[0]
    meta = json.loads(data[20 : 20 + length])
    raw = data[28 + length :]
    meshes = meta["meshes"]
    require(
        len(meshes) == 1
        and len(meshes[0]["primitives"]) == 1
        and sum("mesh" in node for node in meta["nodes"]) == 1,
        "V1 supports one static mesh instance and one primitive; source is unchanged.",
    )
    prim = meshes[0]["primitives"][0]
    require("indices" in prim, "V1 requires an indexed triangle primitive.")
    pos = prim["attributes"]["POSITION"]
    ind = prim["indices"]
    indices_meta = meta["accessors"][ind]
    index_view_id = indices_meta["bufferView"]
    idx_view = meta["bufferViews"][index_view_id]
    dtype = {5123: np.dtype("<u2"), 5125: np.dtype("<u4")}.get(indices_meta["componentType"])
    require(
        dtype is not None
        and indices_meta["type"] == "SCALAR"
        and indices_meta.get("byteOffset", 0) == 0
        and "byteStride" not in idx_view
        and idx_view["byteLength"] == indices_meta["count"] * dtype.itemsize
        and indices_meta["count"] % 3 == 0
        and not any(
            i != ind and a.get("bufferView") == index_view_id
            for i, a in enumerate(meta["accessors"])
        )
        and not any(a.get("bufferView") == index_view_id for a in meta.get("images", []))
        and ind not in prim["attributes"].values(),
        "V1 requires a dedicated tightly packed unsigned 16/32-bit index buffer.",
    )
    pos_meta = meta["accessors"][pos]
    require(
        pos_meta["componentType"] == 5126 and pos_meta["type"] == "VEC3",
        "V1 requires FLOAT VEC3 positions.",
    )
    vertices = view_array(meta, raw, pos, np.dtype("<f4"), 3)
    faces = view_array(meta, raw, ind, dtype, 1).astype(np.int64).reshape(-1, 3)
    before = len(faces)
    require(0 < target < before, "Target must be lower than the original triangle count.")
    require(
        np.isfinite(vertices).all()
        and faces.max() < len(vertices)
        and not (faces == np.roll(faces, 1, axis=1)).any(),
        "Coordinates or triangle indices are invalid.",
    )

    min0, max0 = vertices[faces].min(axis=(0, 1)), vertices[faces].max(axis=(0, 1))
    diag = float(np.linalg.norm(max0 - min0))
    require(diag > 0, "Degenerate mesh bounds.")
    dec = vtk.vtkDecimatePro()
    dec.SetInputData(polydata(vertices, faces, ids=True))
    dec.SetTargetReduction(1 - target / before)
    dec.PreserveTopologyOn()
    dec.BoundaryVertexDeletionOff()
    dec.SplittingOff()
    dec.SetFeatureAngle(45)
    dec.SetMaximumError(max_relative_drift)
    dec.Update()
    out = dec.GetOutput()
    after = out.GetNumberOfPolys()
    require(
        0 < after <= target,
        f"Topology and feature constraints only reached {after} triangles; target is {target}.",
    )
    scalars = out.GetPointData().GetScalars()
    require(scalars is not None, "Decimator did not preserve original vertex IDs.")
    keep = vtk_to_numpy(scalars)
    conn = vtk_to_numpy(out.GetPolys().GetConnectivityArray())
    require(
        keep.ndim == 1
        and keep.size == out.GetNumberOfPoints()
        and np.issubdtype(keep.dtype, np.integer)
        and 0 <= keep.min() <= keep.max() < len(vertices)
        and conn.size == 3 * after
        and 0 <= conn.min() <= conn.max() < keep.size,
        "Decimator returned invalid original vertex or connectivity IDs.",
    )
    reduced = keep[conn.reshape(-1, 3)]
    bounds = vertices[reduced]
    drift_bounds = float(
        max(
            np.max(np.abs(bounds.min(axis=(0, 1)) - min0)),
            np.max(np.abs(bounds.max(axis=(0, 1)) - max0)),
        )
    )
    sampled = max(
        sampled_distance(vertices, faces, reduced), sampled_distance(vertices, reduced, faces)
    )
    require(
        max(sampled, drift_bounds) <= diag * max_relative_drift,
        "Sampled visual drift or bounds shift exceeds the requested threshold.",
    )

    # Change only the dedicated index view. Keep every vertex attribute and transform intact.
    start = idx_view.get("byteOffset", 0)
    end = start + idx_view["byteLength"]
    for i, other in enumerate(meta["bufferViews"]):
        if i == index_view_id:
            continue
        off = other.get("byteOffset", 0)
        require(off >= end or off + other["byteLength"] <= start, "Overlapping buffer views.")
    new_index = reduced.astype(dtype).tobytes()
    idx_view["byteLength"] = len(new_index)
    indices_meta["count"] = after * 3
    for key, op in (("min", np.min), ("max", np.max)):
        if key in indices_meta:
            indices_meta[key] = [int(op(reduced))]
    if all(other.get("byteOffset", 0) < end for other in meta["bufferViews"]):
        new_raw = raw[:start] + new_index
        meta["buffers"][0]["byteLength"] = len(new_raw)
        new_raw += b"\0" * (-len(new_raw) % 4)
    else:
        new_raw = raw[:start] + new_index + b"\0" * (end - start - len(new_index)) + raw[end:]
    tree = json.dumps(meta, separators=(",", ":"), ensure_ascii=False).encode()
    tree += b" " * (-len(tree) % 4)
    result = struct.pack(
        "<4sIII4s", b"glTF", 2, 28 + len(tree) + len(new_raw), len(tree), b"JSON"
    )
    result += tree + struct.pack("<I4s", len(new_raw), b"BIN\0") + new_raw
    inspect_glb(result)
    return result, {
        "triangles_before": before,
        "triangles_after": after,
        "target_triangles": target,
        "bytes_before": len(data),
        "bytes_after": len(result),
        "bounds_shift_relative": drift_bounds / diag,
        "max_sampled_bidirectional_drift_relative": sampled / diag,
        "drift_limit_relative": max_relative_drift,
        "quality_scope": "Local-space AABB and sampled vertex/triangle-centroid deviation; not a certified maximum.",
    }


def main():
    parser = argparse.ArgumentParser(
        description=__doc__,
        epilog="Uses the existing 32 MiB static GLB ceiling. Triangle reduction is not a file-size guarantee.",
    )
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--triangles", required=True, type=int)
    parser.add_argument("--max-relative-drift", type=float, default=0.005)
    args = parser.parse_args()
    try:
        require(
            args.source.suffix.lower() == args.output.suffix.lower() == ".glb",
            "V1 is static GLB visual only. URDF/bundles are not rewritten.",
        )
        require(
            args.source.resolve() != args.output.resolve() and not args.output.exists(),
            "Choose a new output GLB; the source and any existing output are protected.",
        )
        with args.source.open("rb") as source:
            blob = source.read(MAX_BYTES + 1)
        result, report = simplify(blob, args.triangles, args.max_relative_drift)
        with args.output.open("xb") as output:
            output.write(result)
        print(json.dumps(report, indent=2))
    except (OSError, ValueError, KeyError, TypeError, struct.error) as exc:
        parser.exit(2, f"Refused: {exc}\n")


if __name__ == "__main__":
    main()
