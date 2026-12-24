"""Static glTF ingestion. World coordinates use metres, Y up, centred base anchor."""

import io
import struct
from dataclasses import dataclass

import numpy as np
import trimesh as tm
from PIL import Image

from ..errors import InvalidInput, decode_input
from ..strict_json import strict_loads

MAX_BYTES = 32 * 1024**2
EXACT_FACE_LIMIT = 1_000_000
DISPLAY_SOURCE_FACE_LIMIT = 1_500_000
MAX_DECODED_ACCESSORS = 7_000_000
MAX_DECODED_VERTICES = 4_500_000
MAX_DECODED_VISUALS = 1000
# Conservative float64/int64 expansion of the existing 7M accessor budget.
MAX_DECODED_ATTRIBUTE_BYTES = MAX_DECODED_ACCESSORS * 4 * 8


@dataclass(frozen=True)
class DecodeBudget:
    faces: int
    pixels: int
    vertices: int
    visuals: int
    decoded_vertices: int
    decoded_visuals: int
    attribute_bytes: int


def require(ok, msg="Invalid or unsupported GLB"):
    if not ok:
        raise InvalidInput(msg)


def require_triangle_mesh(mesh, *, vertex_limit=MAX_DECODED_VERTICES,
                          face_limit=DISPLAY_SOURCE_FACE_LIMIT):
    """Guard actual triangle connectivity before copying or native VTK dispatch."""
    require(isinstance(mesh, tm.Trimesh), "Unsupported triangle mesh")
    vertices, faces = np.asarray(mesh.vertices), np.asarray(mesh.faces)
    require(vertices.ndim == 2 and vertices.shape[1] == 3
            and 0 < len(vertices) <= vertex_limit and np.isfinite(vertices).all(),
            "Scene vertex or visual budget exceeded")
    require(faces.ndim == 2 and faces.shape[1] == 3
            and 0 < len(faces) <= face_limit and np.issubdtype(faces.dtype, np.integer)
            and 0 <= int(faces.min()) and int(faces.max()) < len(vertices),
            "Invalid triangle connectivity")
    return mesh


def inspect_glb(data, *, max_texture_pixels=32_000_000, max_faces=EXACT_FACE_LIMIT,
                max_vertices=None, max_expanded_texture_pixels=None,
                return_stats=False, return_budget=False):
    max_vertices = MAX_DECODED_VERTICES if max_vertices is None else max_vertices
    # An operation may separately restrict unique embedded image pixels and
    # expanded per-primitive texture allocations. Generic Render retains the
    # same strict budget for both; isolated surface edit has a measured envelope.
    expanded_texture_limit = (max_texture_pixels if max_expanded_texture_pixels is None
                              else max_expanded_texture_pixels)
    require(28 <= len(data) <= MAX_BYTES)
    magic, version, total, size, kind = struct.unpack_from("<4sIII4s", data)
    require((magic, version, total, kind) == (b"glTF", 2, len(data), b"JSON"))
    require(0 < size <= 4 * 1024**2 and size % 4 == 0 and size + 28 <= total)
    meta = strict_loads(data[20 : 20 + size])
    require(isinstance(meta, dict))
    for key in ("buffers", "nodes", "meshes", "accessors", "bufferViews"):
        require(isinstance(meta.get(key), list) and all(isinstance(item, dict) for item in meta[key]))
    require(isinstance(meta.get("asset"), dict))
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
    require(sum(a["count"] for a in meta["accessors"]) <= MAX_DECODED_ACCESSORS,
            "Scene vertex or visual budget exceeded")
    widths = {5120: 1, 5121: 1, 5122: 2, 5123: 2, 5125: 4, 5126: 4}
    components = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4}
    views = meta["bufferViews"]
    for view in views:
        require(view["buffer"] == 0 and type(view.get("byteOffset", 0)) is int
                and 0 <= view.get("byteOffset", 0) < length)
        require(type(view["byteLength"]) is int and
                0 < view["byteLength"] <= length - view.get("byteOffset", 0))
        if "byteStride" in view:
            require(type(view["byteStride"]) is int and 4 <= view["byteStride"] <= 252
                    and view["byteStride"] % 4 == 0)
    accessor_bytes = 0
    for a in meta["accessors"]:
        require(type(a["count"]) is int and 0 < a["count"] <= max_faces * 3,
                "Triangle budget exceeded")
        require(type(a["bufferView"]) is int and 0 <= a["bufferView"] < len(views))
        require(a["componentType"] in widths and a["type"] in components)
        width = widths[a["componentType"]]
        element = width * components[a["type"]]
        accessor_bytes += a["count"] * components[a["type"]] * max(width, 8)
        require(accessor_bytes <= MAX_DECODED_ATTRIBUTE_BYTES, "Scene vertex or visual budget exceeded")
        view = views[a["bufferView"]]
        offset = a.get("byteOffset", 0)
        stride = view.get("byteStride", element)
        require(type(offset) is int and offset >= 0 and offset % width == 0
                and (offset + view.get("byteOffset", 0)) % width == 0
                and stride >= element and stride % width == 0
                and offset + (a["count"] - 1) * stride + element <= view["byteLength"])
    pixels = 0
    image_pixels = []
    images = meta.get("images", [])
    require(isinstance(images, list) and all(isinstance(image, dict) for image in images))
    for texture in images:
        image_view = texture["bufferView"]
        require(type(image_view) is int and 0 <= image_view < len(views))
        view = views[image_view]
        off = size + 28 + view.get("byteOffset", 0)
        with Image.open(
            io.BytesIO(data[off : off + view["byteLength"]]), formats=["JPEG", "PNG"]
        ) as im:
            image_pixels.append(im.width * im.height)
            pixels += image_pixels[-1]
            require(max(im.size) <= 4096 and pixels <= max_texture_pixels,
                    "GLB texture budget exceeded")
            im.verify()
    textures = meta.get("textures", [])
    materials = meta.get("materials", [])
    require(isinstance(textures, list) and all(isinstance(item, dict) for item in textures))
    require(isinstance(materials, list) and all(isinstance(item, dict) for item in materials))
    texture_pixels = []
    for texture in textures:
        source = texture.get("source")
        require(type(source) is int and 0 <= source < len(image_pixels))
        texture_pixels.append(image_pixels[source])
    material_pixels = []
    for material in materials:
        pbr = material.get("pbrMetallicRoughness", {})
        require(isinstance(pbr, dict))
        base = pbr.get("baseColorTexture")
        if base is None:
            material_pixels.append(0)
        else:
            require(isinstance(base, dict))
            tex = base.get("index")
            require(type(tex) is int and 0 <= tex < len(texture_pixels))
            material_pixels.append(texture_pixels[tex])
    parents = set()
    for node in meta["nodes"]:
        for c in node.get("children", []):
            require(type(c) is int and c not in parents and 0 <= c < len(meta["nodes"]))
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
    # The native loader constructs *all* meshes, including unused meshes, and
    # duplicates shared accessor arrays separately for each decoded primitive.
    # Count every decoded primitive before loading; then independently count
    # every visible node occurrence. Unique raw accessor counts alone do not
    # represent either allocation.
    accessors = meta["accessors"]
    mesh_budgets = []
    decoded_faces = decoded_vertices = decoded_visuals = decoded_elements = decoded_bytes = 0
    decoded_pixels = 0
    for mesh in meta["meshes"]:
        mesh_faces = mesh_vertices = mesh_visuals = mesh_bytes = mesh_pixels = 0
        require(isinstance(mesh["primitives"], list) and mesh["primitives"]
                and all(isinstance(prim, dict) for prim in mesh["primitives"]))
        for prim in mesh["primitives"]:
            require(prim.get("mode", 4) == 4)
            attrs = prim["attributes"]
            require(isinstance(attrs, dict))
            position_id = attrs["POSITION"]
            require(type(position_id) is int and 0 <= position_id < len(accessors))
            position = accessors[position_id]
            require(position["type"] == "VEC3" and position["componentType"] == 5126)
            primitive_elements = primitive_bytes = 0
            for aid in attrs.values():
                require(type(aid) is int and 0 <= aid < len(accessors)
                        and accessors[aid]["count"] == position["count"])
                a = accessors[aid]
                primitive_elements += a["count"]
                primitive_bytes += a["count"] * components[a["type"]] * max(widths[a["componentType"]], 8)
            if "indices" in prim:
                aid = prim["indices"]
                require(type(aid) is int and 0 <= aid < len(accessors))
                indices = accessors[aid]
                require(indices["type"] == "SCALAR" and
                        indices["componentType"] in (5121, 5123, 5125))
                count = indices["count"]
                primitive_elements += count
                primitive_bytes += count * 8
            else:
                count = position["count"]
                # Trimesh builds an implicit int64 triangle index array.
                primitive_bytes += count * 8
            require(count % 3 == 0)
            decoded_faces += count // 3
            decoded_vertices += position["count"]
            decoded_visuals += 1
            # VTK creates a base-color texture for every mesh template, even
            # when the same embedded image is shared by many materials.
            if "material" in prim:
                mat = prim["material"]
                require(type(mat) is int and 0 <= mat < len(material_pixels))
                mesh_pixels += material_pixels[mat]
                decoded_pixels += material_pixels[mat]
            require(decoded_pixels <= expanded_texture_limit, "GLB texture budget exceeded")
            decoded_elements += primitive_elements
            decoded_bytes += primitive_bytes
            require(decoded_faces <= max_faces, "Triangle budget exceeded")
            require(decoded_vertices <= max_vertices
                    and decoded_visuals <= MAX_DECODED_VISUALS
                    and decoded_elements <= MAX_DECODED_ACCESSORS
                    and decoded_bytes <= MAX_DECODED_ATTRIBUTE_BYTES,
                    "Scene vertex or visual budget exceeded")
            # Validate connectivity after cheap expanded-count admission.
            if "indices" in prim:
                view = views[indices["bufferView"]]
                width = widths[indices["componentType"]]
                base = size + 28 + view.get("byteOffset", 0) + indices.get("byteOffset", 0)
                raw = np.ndarray((indices["count"],), dtype=f"<u{width}", buffer=data,
                                 offset=base, strides=(view.get("byteStride", width),))
                require(int(raw.max()) < position["count"], "Invalid triangle connectivity")
            mesh_faces += count // 3
            mesh_vertices += position["count"]
            mesh_visuals += 1
            mesh_bytes += primitive_bytes
        mesh_budgets.append((mesh_faces, mesh_vertices, mesh_visuals, mesh_bytes, mesh_pixels))

    faces = vertices = visuals = visible_bytes = visible_pixels = 0
    for node in meta["nodes"]:
        if "mesh" in node:
            mesh_id = node["mesh"]
            require(type(mesh_id) is int and 0 <= mesh_id < len(mesh_budgets))
            nfaces, nvertices, nvisuals, nbytes, npixels = mesh_budgets[mesh_id]
            faces += nfaces
            vertices += nvertices
            visuals += nvisuals
            visible_bytes += nbytes
            visible_pixels += npixels
            require(visible_pixels <= expanded_texture_limit, "GLB texture budget exceeded")
            require(faces <= max_faces, "Triangle budget exceeded")
            require(vertices <= max_vertices and visuals <= MAX_DECODED_VISUALS
                    and visible_bytes <= MAX_DECODED_ATTRIBUTE_BYTES,
                    "Scene vertex or visual budget exceeded")
    require(faces > 0, "Triangle budget exceeded")
    pixels = max(pixels, decoded_pixels, visible_pixels)
    if return_budget:
        return DecodeBudget(faces, pixels, vertices, visuals, decoded_vertices,
                            decoded_visuals, max(accessor_bytes, decoded_bytes, visible_bytes))
    return (faces, pixels) if return_stats else pixels


def read_visual_mesh(data, *, max_texture_pixels, max_vertices=None):
    """Decode a URDF submesh without changing the authored local origin."""
    max_vertices = MAX_DECODED_VERTICES if max_vertices is None else max_vertices
    pixels = inspect_glb(data, max_texture_pixels=max_texture_pixels, max_vertices=max_vertices)
    src = tm.load_scene(io.BytesIO(data), file_type="glb", process=False, allow_remote=False)
    require(0 < len(src.graph.nodes_geometry) <= 512)
    for mesh in src.geometry.values():
        require_triangle_mesh(mesh, vertex_limit=max_vertices, face_limit=EXACT_FACE_LIMIT)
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
    require(0 < len(src.graph.nodes_geometry) <= MAX_DECODED_VISUALS)
    for mesh in src.geometry.values():
        require_triangle_mesh(mesh, face_limit=max_faces)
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
