"""In-memory surface import. Material and image URIs never trigger file or network IO."""

import io

import numpy as np
import trimesh as tm
import vtk
from defusedxml.ElementTree import fromstring

from ..errors import InvalidInput
from .glb import require

FACE_LIMIT = 1_000_000


class ImportIssue(InvalidInput):
    """A diagnostic safe for the user who supplied this model."""


def triangulate(vertices, indices):
    if len(indices) > 3 and indices[0] == indices[-1]:
        indices = indices[:-1]
    require(3 <= len(indices) <= 4096 and min(indices) >= 0 and max(indices) < len(vertices))
    if len(indices) == 3:
        return [indices]
    polygon = vtk.vtkPolygon()
    polygon.GetPoints().SetDataTypeToDouble()
    for i, key in enumerate(indices):
        polygon.GetPoints().InsertNextPoint(vertices[key])
        polygon.GetPointIds().InsertNextId(i)
    ids = vtk.vtkIdList()
    if not polygon.TriangulateLocalIds(0, ids) or ids.GetNumberOfIds() != 3 * (
        len(indices) - 2
    ):
        raise ImportIssue(
            "Cannot triangulate this polygon. Check for intersections or duplicate vertices."
        )
    return [
        [indices[ids.GetId(i + j)] for j in range(3)] for i in range(0, ids.GetNumberOfIds(), 3)
    ]


def obj_surface(data):
    vertices, faces = [], []
    for line in io.BytesIO(data.removeprefix(b"\xef\xbb\xbf")):
        row = line.partition(b"#")[0].split()
        if not row:
            continue
        if row[0] == b"v":
            require(len(row) in (4, 5, 7, 8) and len(vertices) < 500_000)
            vertices.append([float(x) for x in row[1:4]])
        elif row[0] == b"f":
            keys = [int(field.partition(b"/")[0]) for field in row[1:]]
            require(0 not in keys)
            indices = [k - 1 if k > 0 else len(vertices) + k for k in keys]
            faces.extend(triangulate(vertices, indices))
            require(len(faces) <= FACE_LIMIT)
        elif row[0] not in {
            b"g",
            b"o",
            b"s",
            b"vn",
            b"vt",
            b"vp",
            b"l",
            b"p",
            b"mtllib",
            b"usemtl",
            b"mg",
        }:
            raise ImportIssue("Unsupported OBJ geometry. Export a polygon mesh.")
    if not faces:
        return None
    obj = tm.Trimesh(vertices, faces, process=False)
    obj.remove_unreferenced_vertices()
    return obj


def array(text, dtype=float):
    # Parse whitespace-separated arrays strictly; reject partial records.
    return np.fromstring(text or "", dtype=dtype, sep=" ")


def dae_geometry(mesh):
    sources = {x.attrib["id"]: x for x in mesh.findall("source")}
    positions = {}
    for item in mesh.findall("vertices"):
        source = item.find("input[@semantic='POSITION']").attrib["source"]
        require(source.startswith("#"))
        node = sources[source[1:]]
        accessor = node.find("technique_common/accessor")
        stride = int(accessor.get("stride", "1"))
        offset = int(accessor.get("offset", "0"))
        count = int(accessor.attrib["count"])
        # Exporters can leave empty mesh placeholders in an otherwise valid
        # Collada scene (e.g. the official UR16e upper-arm visual).
        # A zero-length source is safe; indexed geometry below must still
        # reference valid coordinates, and a wholly empty visual is rejected.
        require(3 <= stride <= 16 and 0 <= count <= 500_000 and offset >= 0,
                "Invalid DAE position accessor")
        values = array(node.findtext("float_array"))
        positions["#" + item.attrib["id"]] = values[offset : offset + count * stride].reshape(
            count, stride
        )[:, :3]
    parts = []
    total = 0
    for primitive in mesh:
        if primitive.tag in ("source", "vertices", "lines", "linestrips", "extra"):
            continue
        if (
            primitive.tag not in ("triangles", "polylist", "polygons", "tristrips", "trifans")
            or primitive.find("ph") is not None
        ):
            raise ImportIssue("DAE supports static triangles and polygons without holes.")
        inputs = primitive.findall("input")
        width = 1 + max(int(x.get("offset", "0")) for x in inputs)
        vertex = primitive.find("input[@semantic='VERTEX']")
        index = int(vertex.get("offset", "0"))
        require(0 <= index < width <= 32)
        coords = positions[vertex.attrib["source"]]
        groups = [
            array(p.text, np.int64).reshape(-1, width)[:, index] for p in primitive.findall("p")
        ]
        if not groups or not any(len(group) for group in groups):
            require(int(primitive.get("count", "0")) == 0,
                    "Invalid DAE empty primitive")
            continue
        require(all(len(group) and group.min() >= 0 and group.max() < len(coords)
                    for group in groups), "Invalid DAE vertex index")
        if primitive.tag == "triangles":
            faces = np.concatenate(groups).reshape(-1, 3)
        elif primitive.tag in ("tristrips", "trifans"):
            require(int(primitive.get("count", len(groups))) == len(groups))
            require(all(len(g) >= 3 for g in groups))
            require(total + sum(len(g) - 2 for g in groups) <= FACE_LIMIT)
            batches = []
            for g in groups:
                batch = np.column_stack((g[:-2], g[1:-1], g[2:]))
                if primitive.tag == "trifans":
                    batch[:, 0] = g[0]
                else:
                    # Alternating strip winding restarts at every p element.
                    batch[1::2, :2] = batch[1::2, 1::-1].copy()
                batches.append(batch)
            faces = np.concatenate(batches)
        else:
            if primitive.tag == "polylist":
                sizes = array(primitive.findtext("vcount"), np.int64)
                require(len(sizes) <= FACE_LIMIT and np.all((sizes >= 3) & (sizes <= 4096)))
                require(len(groups) == 1 and sizes.sum() == len(groups[0]))
                groups = np.split(groups[0], np.cumsum(sizes)[:-1])
            faces = np.asarray(
                [face for g in groups for face in triangulate(coords, g.tolist())]
            )
        total += len(faces)
        require(
            total <= FACE_LIMIT
            and faces.size
            and faces.min() >= 0
            and faces.max() < len(coords)
        )
        keys, remap = np.unique(faces.ravel(), return_inverse=True)
        parts.append((primitive.get("material"), tm.Trimesh(coords[keys], remap.reshape(-1, 3), process=False)))
    return parts



def dae_diffuse_colors(root):
    """Resolve optional local, opaque Collada diffuse colors only; never fetch images."""
    effects = {}
    for effect in root.findall("library_effects/effect"):
        identifier = effect.get("id")
        technique = effect.find("profile_COMMON/technique")
        if not identifier or technique is None:
            continue
        for shader in technique:
            if shader.tag not in ("constant", "lambert", "phong", "blinn"):
                continue
            color = shader.findtext("diffuse/color")
            if color and len(color) <= 256:
                try:
                    values = [float(value) for value in color.split()]
                except (ValueError, OverflowError):
                    continue
                if len(values) == 4 and all(0 <= value <= 1 for value in values):
                    effects["#" + identifier] = np.rint(np.array([*values[:3], 1]) * 255).astype(np.uint8)
            break
    colors = {}
    for material in root.findall("library_materials/material"):
        ref = material.find("instance_effect")
        if material.get("id") and ref is not None and ref.get("url") in effects:
            colors["#" + material.get("id")] = effects[ref.get("url")]
    return colors

def dae_surface(data):
    root = fromstring(data, forbid_dtd=True, forbid_entities=True, forbid_external=True)
    for element in root.iter():
        element.tag = element.tag.rsplit("}", 1)[-1]
    require(root.tag == "COLLADA")
    unit = root.find("asset/unit")
    metre = float(unit.get("meter", "1")) if unit is not None else 1
    require(np.isfinite(metre) and 0 < metre <= 1e6)
    axis = root.findtext("asset/up_axis", "Y_UP").strip()
    base = np.diag([metre, metre, metre, 1.0])
    if axis == "Y_UP":
        base = base @ tm.transformations.rotation_matrix(np.pi / 2, [1, 0, 0])
    elif axis == "X_UP":
        base = base @ tm.transformations.rotation_matrix(-np.pi / 2, [0, 1, 0])
    else:
        require(axis == "Z_UP")
    meshes = {
        "#" + g.attrib["id"]: g.find("mesh")
        for g in root.findall("library_geometries/geometry")
    }
    scenes = {
        "#" + s.attrib["id"]: s for s in root.findall("library_visual_scenes/visual_scene")
    }
    active = root.find("scene/instance_visual_scene")
    if active is None or active.get("url") not in scenes:
        raise ImportIssue("DAE requires a local static scene.")
    parts = []
    cache = {}
    total = vertices = 0
    materials = dae_diffuse_colors(root)
    stack = [(scenes[active.get("url")], base)]
    while stack:
        node, parent = stack.pop()
        mat = parent.copy()
        for x in node:
            if x.tag == "matrix":
                mat = mat @ array(x.text).reshape(4, 4)
            elif x.tag == "translate":
                mat = mat @ tm.transformations.translation_matrix(array(x.text).reshape(3))
            elif x.tag == "rotate":
                v = array(x.text).reshape(4)
                mat = mat @ tm.transformations.rotation_matrix(np.radians(v[3]), v[:3])
            elif x.tag == "scale":
                mat = mat @ np.diag([*array(x.text).reshape(3), 1])
            elif x.tag in ("instance_controller", "instance_node", "skew", "lookat"):
                raise ImportIssue(
                    "Export the DAE as a static mesh without skinning or unresolved transforms."
                )
        require(np.isfinite(mat).all() and np.allclose(mat[3], [0, 0, 0, 1]))
        stack.extend((child, mat) for child in node.findall("node"))
        for item in node.findall("instance_geometry"):
            key = item.attrib["url"]
            require(key in meshes and meshes[key] is not None)
            if key not in cache:
                cache[key] = dae_geometry(meshes[key])
            source_parts = cache[key]
            if source_parts:
                total += sum(len(mesh.faces) for _, mesh in source_parts)
                vertices += sum(len(mesh.vertices) for _, mesh in source_parts)
                require(total <= FACE_LIMIT and vertices <= 1_500_000 and len(parts) < 512)
                bindings = {
                    binding.get("symbol"): materials[binding.get("target")]
                    for binding in item.findall("bind_material/technique_common/instance_material")
                    if binding.get("symbol") and binding.get("target") in materials
                }
                colored = []
                for symbol, source in source_parts:
                    mesh = source.copy()
                    if symbol in bindings:
                        mesh.visual.vertex_colors = bindings[symbol]
                    colored.append(mesh)
                parts.append(tm.util.concatenate(colored).apply_transform(mat))
    return tm.util.concatenate(parts) if parts else None
