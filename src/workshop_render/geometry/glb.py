"""Static glTF ingestion. World coordinates use metres, Y up, centred base anchor."""

import io
import struct

import numpy as np
import trimesh as tm
from PIL import Image

from ..errors import InvalidInput, decode_input
from ..strict_json import strict_loads

MAX_BYTES = 32 * 1024**2
EXACT_FACE_LIMIT = 1_000_000
DISPLAY_SOURCE_FACE_LIMIT = 1_500_000


def require(ok, msg="Invalid or unsupported GLB"):
    if not ok:
        raise InvalidInput(msg)


def inspect_glb(data, *, max_texture_pixels=32_000_000, max_faces=EXACT_FACE_LIMIT,
                return_stats=False):
    require(28 <= len(data) <= MAX_BYTES)
    magic, version, total, size, kind = struct.unpack_from("<4sIII4s", data)
    require((magic, version, total, kind) == (b"glTF", 2, len(data), b"JSON"))
    require(0 < size <= 4 * 1024**2 and size % 4 == 0 and size + 28 <= total)
    meta = strict_loads(data[20 : 20 + size])
    length, kind = struct.unpack_from("<I4s", data, size + 20)
    require(kind == b"BIN\0" and length + size + 28 == total)
    require(meta["asset"]["version"] == "2.0" and len(meta["buffers"]) == 1)
    require(
        not any(meta.get(k) for k in ("skins", "animations", "extensionsRequired")),
        "Static, uncompressed meshes only",
    )
    require(len(meta["nodes"]) <= 1000 and len(meta["meshes"]) <= 512)

    def check(obj):
        if isinstance(obj, dict):
            require(
                not set(obj).intersection({"uri", "sparse", "targets", "extensions"}),
                "External or extended resources forbidden",
            )
            for v in obj.values():
                check(v)
        elif isinstance(obj, list):
            for v in obj:
                check(v)

    check(meta)
    require(sum(a["count"] for a in meta["accessors"]) <= 7_000_000)
    for a in meta["accessors"]:
        require(0 < a["count"] and "bufferView" in a)
        require(a["count"] <= max_faces * 3, "Triangle budget exceeded")
    for view in meta["bufferViews"]:
        require(view["buffer"] == 0 and 0 <= view.get("byteOffset", 0) < length)
        require(0 < view["byteLength"] <= length - view.get("byteOffset", 0))
    pixels = 0
    for texture in meta.get("images", []):
        view = meta["bufferViews"][texture["bufferView"]]
        off = size + 28 + view.get("byteOffset", 0)
        with Image.open(
            io.BytesIO(data[off : off + view["byteLength"]]), formats=["JPEG", "PNG"]
        ) as im:
            pixels += im.width * im.height
            require(max(im.size) <= 4096 and pixels <= max_texture_pixels,
                    "GLB texture budget exceeded")
            im.verify()
    parents = set()
    for node in meta["nodes"]:
        for c in node.get("children", []):
            require(c not in parents and 0 <= c < len(meta["nodes"]))
            parents.add(c)
    visited = set()

    def visit(i, depth):
        require(depth <= 64 and i not in visited and 0 <= i < len(meta["nodes"]))
        visited.add(i)
        for c in meta["nodes"][i].get("children", []):
            visit(c, depth + 1)

    for i in set(range(len(meta["nodes"]))) - parents:
        visit(i, 0)
    require(len(visited) == len(meta["nodes"]))
    faces = 0
    for node in meta["nodes"]:
        if "mesh" in node:
            for prim in meta["meshes"][node["mesh"]]["primitives"]:
                require(prim.get("mode", 4) == 4)
                faces += (
                    meta["accessors"][prim.get("indices", prim["attributes"]["POSITION"])][
                        "count"
                    ]
                    // 3
                )
    require(0 < faces <= max_faces, "Triangle budget exceeded")
    return (faces, pixels) if return_stats else pixels


def read_visual_mesh(data, *, max_texture_pixels):
    """Decode a URDF submesh without changing the authored local origin."""
    pixels = inspect_glb(data, max_texture_pixels=max_texture_pixels)
    src = tm.load_scene(io.BytesIO(data), file_type="glb", process=False, allow_remote=False)
    require(0 < len(src.graph.nodes_geometry) <= 512)
    require(np.isfinite(src.bounds).all() and np.abs(src.bounds).max() <= 1000)
    return src, pixels


def read(data, *, max_faces=EXACT_FACE_LIMIT, _validated_pixels=None):
    with decode_input():
        return _read(data, max_faces, _validated_pixels)


def _read(data, max_faces, _validated_pixels):
    pixels = (
        inspect_glb(data, max_faces=max_faces)
        if _validated_pixels is None else _validated_pixels
    )
    src = tm.load_scene(io.BytesIO(data), file_type="glb", process=False, allow_remote=False)
    require(0 < len(src.graph.nodes_geometry) <= 1000)
    require(
        np.isfinite(src.bounds).all() and (src.extents > 1e-7).all() and max(src.extents) < 1000
    )
    base = src.bounds.mean(axis=0)
    base[1] = src.bounds[0, 1]
    src.apply_translation(-base)
    src.metadata["glb_texture_pixels"] = pixels
    return src


def posed(parts, *, share_geometry=False):
    result = tm.Scene()
    shared_meshes = {}
    parts = list(parts)
    ids = {node["id"] for node, _ in parts}
    require(len(ids) == len(parts), "Duplicate scene instance")
    reserved = ids | {result.graph.base_frame}
    root_keys = {}
    for key in ids:
        graph_key = key
        if graph_key == result.graph.base_frame:
            graph_key = "workshop_root"
            while graph_key in reserved:
                graph_key += "_"
            reserved.add(graph_key)
        root_keys[key] = graph_key
    owners = result.metadata.setdefault("owners", {})
    for node, scene in parts:
        rot = tm.transformations.euler_matrix(*np.radians(node["rotation"]))
        rot[:3, 3] = np.array(node["position"]) / 1000
        rot = node.get("world", rot)
        root = node["id"]
        root_key = root_keys[root]
        result.graph.update(frame_to=root_key, frame_from=result.graph.base_frame, matrix=rot)
        for i, g in enumerate(scene.graph.nodes_geometry):
            mat, key = scene.graph[g]
            name = f"{root}_{i}"
            while name in reserved:
                name += "_"
            reserved.add(name)
            owners[name] = root
            if node.get("rig"):
                result.metadata.setdefault("links", {})[name] = g.rsplit("_", 1)[0]
            mesh = scene.geometry[key]
            if id(mesh) not in shared_meshes:
                geom_name = f"mesh_{len(shared_meshes)}"
                shared_meshes[id(mesh)] = geom_name
                result.geometry[geom_name] = mesh if share_geometry else mesh.copy()
            result.graph.update(
                frame_to=name, frame_from=root_key, matrix=mat,
                geometry=shared_meshes[id(mesh)],
            )
    return result


def binary(scene):
    data = scene.export(file_type="glb")
    require(len(data) <= MAX_BYTES, "Derived GLB exceeds 32 MiB limit")
    inspect_glb(data)
    return data


def resized(scene, mm):
    scale = np.asarray(mm) / 1000 / scene.extents
    require(np.isfinite(scale).all() and (scale > 0).all())
    # Apply scale in asset axes even if child meshes have rotated local axes.
    out = tm.Scene()
    for key in scene.graph.nodes_geometry:
        mat, geom = scene.graph[key]
        mesh = scene.geometry[geom].copy()
        mesh.apply_transform(np.diag([*scale, 1]) @ mat)
        out.add_geometry(mesh, node_name=key)
    return binary(out)
