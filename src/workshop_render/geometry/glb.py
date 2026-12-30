"""Static glTF ingestion. World coordinates use metres, Y up, centred base anchor."""

import io
import json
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

# Stable, source-independent business diagnostics; no loader text or paths.
GLB_FRAMING = "GLB is not a complete binary glTF 2.0 model."
GLB_EXTENSION = (
    "GLB uses unsupported extensions; export an uncompressed static GLB with standard materials."
)
GLB_EXTERNAL = "GLB has external resources; embed buffers and PNG/JPEG textures."
GLB_STATIC = (
    "GLB uses animation, skinning, morph targets or sparse accessors; export a static mesh."
)
GLB_GEOMETRY = "GLB contains unsupported geometry; export triangulated surface meshes."
GLB_SAFE_DIAGNOSTICS = frozenset({
    GLB_FRAMING, GLB_EXTENSION, GLB_EXTERNAL, GLB_STATIC, GLB_GEOMETRY,
    "GLB texture budget exceeded", "Triangle budget exceeded",
    "GLB decoder did not preserve all active-scene surfaces.",
    "Scene vertex or visual budget exceeded", "Invalid triangle connectivity",
})
# These OPTIONAL material-only extensions may use glTF's standard core PBR
# fallback. They are not implemented as full PBR shading by VTK. Never accept
# a required extension, geometry compression, texture/UV transformation or an
# unknown extension. Rendering uses a transient core-only GLB decode copy.
OPTIONAL_MATERIAL_EXTENSIONS = frozenset({
    "KHR_materials_unlit", "KHR_materials_specular", "KHR_materials_ior",
    "KHR_materials_clearcoat", "KHR_materials_sheen", "KHR_materials_transmission",
    "KHR_materials_volume", "KHR_materials_emissive_strength",
    "KHR_materials_iridescence", "KHR_materials_anisotropy", "KHR_materials_dispersion",
    "KHR_materials_pbrSpecularGlossiness",
})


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
                max_vertices=None, max_expanded_texture_pixels=None, max_texture_edge=4096,
                return_stats=False, return_budget=False):
    max_vertices = MAX_DECODED_VERTICES if max_vertices is None else max_vertices
    # An operation may separately restrict unique embedded image pixels and
    # expanded per-primitive texture allocations. Generic Render retains the
    # same strict budget for both; isolated surface edit has a measured envelope.
    expanded_texture_limit = (max_texture_pixels if max_expanded_texture_pixels is None
                              else max_expanded_texture_pixels)
    require(28 <= len(data) <= MAX_BYTES, GLB_FRAMING)
    magic, version, total, size, kind = struct.unpack_from("<4sIII4s", data)
    require((magic, version, total, kind) == (b"glTF", 2, len(data), b"JSON"), GLB_FRAMING)
    require(0 < size <= 4 * 1024**2 and size % 4 == 0 and size + 28 <= total, GLB_FRAMING)
    meta = strict_loads(data[20 : 20 + size])
    require(isinstance(meta, dict))
    for key in ("buffers", "nodes", "meshes", "accessors", "bufferViews"):
        require(isinstance(meta.get(key), list) and all(isinstance(item, dict) for item in meta[key]))
    require(isinstance(meta.get("asset"), dict))
    length, kind = struct.unpack_from("<I4s", data, size + 20)
    require(kind == b"BIN\0" and length + size + 28 == total, GLB_FRAMING)
    require(meta["asset"]["version"] == "2.0" and len(meta["buffers"]) == 1, GLB_FRAMING)
    require(not any(meta.get(k) for k in ("skins", "animations")), GLB_STATIC)
    used, required = meta.get("extensionsUsed", []), meta.get("extensionsRequired", [])
    require(isinstance(used, list) and all(isinstance(v, str) for v in used)
            and len(set(used)) == len(used) and set(used) <= OPTIONAL_MATERIAL_EXTENSIONS
            and isinstance(required, list) and not required, GLB_EXTENSION)
    require(len(meta["nodes"]) <= 1000 and len(meta["meshes"]) <= 512)
    material_defs = meta.get("materials", [])
    require(isinstance(material_defs, list) and all(isinstance(v, dict) for v in material_defs))
    material_ids = {id(material) for material in material_defs}

    def check(obj):
        if isinstance(obj, dict):
            require("uri" not in obj, GLB_EXTERNAL)
            require(not set(obj).intersection({"sparse", "targets"}), GLB_STATIC)
            if "extensions" in obj:
                ext = obj["extensions"]
                require(isinstance(ext, dict) and all(isinstance(v, dict) for v in ext.values())
                        and (not ext or (id(obj) in material_ids
                                         and set(ext) <= set(used))), GLB_EXTENSION)
            for key, v in obj.items():
                if key != "extras":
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
            require(max(im.size) <= max_texture_edge and pixels <= max_texture_pixels,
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
        # Native material rendering may allocate every core material map,
        # not just baseColor. Count references conservatively per primitive
        # (even when multiple map slots happen to share the same image).
        allocated = 0
        for map_info in (pbr.get("baseColorTexture"), pbr.get("metallicRoughnessTexture"),
                         material.get("normalTexture"), material.get("occlusionTexture"),
                         material.get("emissiveTexture")):
            if map_info is None:
                continue
            require(isinstance(map_info, dict))
            tex = map_info.get("index")
            require(type(tex) is int and 0 <= tex < len(texture_pixels))
            allocated += texture_pixels[tex]
        material_pixels.append(allocated)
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
            require(prim.get("mode", 4) == 4, GLB_GEOMETRY)
            attrs = prim["attributes"]
            require(isinstance(attrs, dict))
            position_id = attrs["POSITION"]
            require(type(position_id) is int and 0 <= position_id < len(accessors))
            position = accessors[position_id]
            require(position["type"] == "VEC3" and position["componentType"] == 5126, GLB_GEOMETRY)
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
            # VTK creates material textures for every mesh template, even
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


def _core_material_fallback(data):
    """Decode only the already-validated core fallback, never invoke extension handlers.

    The original GLB remains unchanged in object storage. Only the transient
    decoder input drops optional material extension metadata. In particular,
    a specular/glossiness handler cannot allocate extra extension textures
    outside the core byte/pixel budget.
    """
    size = struct.unpack_from("<I", data, 12)[0]
    meta = strict_loads(data[20:20 + size])
    # Arbitrary application extras are not real glTF URI/codec declarations.
    # Keep them in the source and exact compatible representation. Strip
    # them only from the native decode copy so native loader metadata hooks
    # (e.g. extra extension metadata) cannot reinterpret their keys.
    pending = [meta]
    has_extras = False
    while pending:
        obj = pending.pop()
        if isinstance(obj, dict):
            if "extras" in obj:
                obj.pop("extras")
                has_extras = True
            pending.extend(obj.values())
        elif isinstance(obj, list):
            pending.extend(obj)
    if not meta.get("extensionsUsed") and not has_extras:
        return data
    for material in meta.get("materials", []):
        material.pop("extensions", None)
    meta.pop("extensionsUsed", None)
    meta.pop("extensionsRequired", None)
    header = json.dumps(meta, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")
    header += b" " * (-len(header) % 4)
    tail = data[20 + size:]
    require(0 < len(header) <= 4 * 1024**2 and 20 + len(header) + len(tail) <= MAX_BYTES, GLB_FRAMING)
    return (struct.pack("<4sIII4s", b"glTF", 2, 20 + len(header) + len(tail),
                        len(header), b"JSON") + header + tail)


def require_active_geometry(data, src):
    """A successful native decode must retain every authored active triangle.

    Inactive scenes are intentionally not rendered. The strict reader already
    bounds all node/mesh/accessor declarations, including inactive allocations.
    """
    size = struct.unpack_from("<I", data, 12)[0]
    doc = strict_loads(data[20:20+size])
    scenes, nodes = doc.get("scenes", []), doc["nodes"]
    index = doc.get("scene", 0)
    require(type(index) is int and 0 <= index < len(scenes), GLB_GEOMETRY)
    stack = list(scenes[index].get("nodes", []))
    visited = set()
    parts = faces = 0
    while stack:
        node_id = stack.pop()
        require(type(node_id) is int and 0 <= node_id < len(nodes) and node_id not in visited,
                GLB_GEOMETRY)
        visited.add(node_id)
        node = nodes[node_id]
        stack.extend(node.get("children", []))
        if "mesh" in node:
            for primitive in doc["meshes"][node["mesh"]]["primitives"]:
                parts += 1
                accessor = primitive.get("indices", primitive["attributes"]["POSITION"])
                faces += doc["accessors"][accessor]["count"] // 3
    actual = [src.geometry[src.graph[name][1]] for name in src.graph.nodes_geometry]
    require(parts == len(actual) and faces == sum(len(mesh.faces) for mesh in actual),
            "GLB decoder did not preserve all active-scene surfaces.")


def read_visual_mesh(data, *, max_texture_pixels, max_vertices=None):
    """Decode a URDF submesh without changing the authored local origin."""
    max_vertices = MAX_DECODED_VERTICES if max_vertices is None else max_vertices
    pixels = inspect_glb(data, max_texture_pixels=max_texture_pixels, max_vertices=max_vertices)
    src = tm.load_scene(io.BytesIO(_core_material_fallback(data)), file_type="glb",
                        process=False, allow_remote=False)
    require(0 < len(src.graph.nodes_geometry) <= 512)
    require_active_geometry(data, src)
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
    src = tm.load_scene(io.BytesIO(_core_material_fallback(data)), file_type="glb",
                        process=False, allow_remote=False)
    require(0 < len(src.graph.nodes_geometry) <= MAX_DECODED_VISUALS)
    require_active_geometry(data, src)
    for mesh in src.geometry.values():
        require_triangle_mesh(mesh, face_limit=max_faces)
    require(
        np.isfinite(src.bounds).all() and (src.extents > 1e-7).all() and max(src.extents) < 1000
    )
    base = src.bounds.mean(axis=0)
    base[1] = src.bounds[0, 1]
    src.apply_translation(-base)
    src.metadata["glb_base_origin"] = base.tolist()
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
