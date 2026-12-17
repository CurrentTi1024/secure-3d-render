"""URDF visual geometry and manual joint transforms, entirely in memory."""

import hashlib
import io
import posixpath
import stat
from collections import OrderedDict
from pathlib import PurePosixPath
from threading import Lock
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

import numpy as np
import trimesh as tm
from defusedxml.ElementTree import fromstring

from ..errors import decode_input
from .glb import MAX_BYTES, binary, require
from .surfaces import FACE_LIMIT, ImportIssue, dae_surface, obj_surface

XML_LIMIT = 2 * 1024**2


def bundle(data):
    require(0 < len(data) <= MAX_BYTES)
    if not data.startswith(b"PK"):
        require(len(data) <= XML_LIMIT)
        return data, "", {}
    files = {}
    total = 0
    with ZipFile(io.BytesIO(data)) as archive:
        require(len(archive.infolist()) <= 256)
        for info in archive.infolist():
            name = info.filename
            require(info.orig_filename == name and len(name) <= 255)
            require(not any(c in name for c in ("\\", ":", "%", "?", "#")))
            require(not name.startswith("/") and ".." not in name.split("/"))
            require(not stat.S_ISLNK(info.external_attr >> 16))
            require(info.compress_type in (ZIP_STORED, ZIP_DEFLATED) and not info.flag_bits & 1)
            if info.is_dir():
                continue
            require(name == posixpath.normpath(name) and name not in files)
            total += info.file_size
            require(total <= 64 * 1024**2 and info.file_size <= MAX_BYTES)
            if name.lower().endswith(".urdf"):
                require(info.file_size <= XML_LIMIT)
            files[name] = archive.read(info)
    urdfs = [name for name in files if name.lower().endswith(".urdf")]
    if len(urdfs) != 1:
        raise ImportIssue("Include exactly one expanded .urdf in the ZIP. Expand Xacro first.")
    return files[urdfs[0]], urdfs[0], files


def resolve(uri, origin, files):
    if uri.startswith("package://"):
        rel = uri[len("package://") :]
        require("/" in rel and ".." not in rel.split("/") and not rel.startswith("/"))
        names = [k for k in files if k == rel or k.endswith("/" + rel)]
        # A zip of just the package contents may omit the package folder.
        if not names:
            tail = rel.split("/", 1)[1]
            names = [k for k in files if k == tail or k.endswith("/" + tail)]
        if len(names) != 1:
            raise ImportIssue("Missing or ambiguous ZIP mesh path: " + rel[:160])
        return names[0]
    require(uri and not uri.startswith("/") and ":" not in uri and "\\" not in uri)
    name = posixpath.normpath(posixpath.join(posixpath.dirname(origin), uri))
    if name.startswith("../") or name not in files:
        raise ImportIssue(
            "Package the URDF and its dependencies in a ZIP preserving relative paths. Missing mesh: "
            + uri[:160]
        )
    return name


def numbers(value, n=3):
    v = value.split()
    require(len(v) == n and all(len(i) <= 48 for i in v))
    arr = np.array(v, dtype=float)
    require(np.isfinite(arr).all() and np.abs(arr).max() <= 1e6)
    return arr


def transform(node):
    origin = node.find("origin")
    if origin is None:
        return np.eye(4)
    m = tm.transformations.euler_matrix(*numbers(origin.get("rpy", "0 0 0")), axes="sxyz")
    m[:3, 3] = numbers(origin.get("xyz", "0 0 0"))
    return m


def controls(root, values):
    definitions = {}
    for joint in root.findall("joint"):
        kind = joint.get("type")
        if kind == "fixed":
            require(joint.find("mimic") is None)
            continue
        name = joint.attrib["name"]
        limit = joint.find("limit")
        lo, hi = -np.pi, np.pi
        if kind != "continuous":
            if limit is None or not {"lower", "upper"} <= limit.attrib.keys():
                raise ImportIssue("Missing joint limits: " + name[:100])
            lo, hi = numbers(limit.attrib["lower"] + " " + limit.attrib["upper"], 2)
            if lo > hi:
                raise ImportIssue("Lower limit exceeds upper limit: " + name[:100])
        axis = numbers(
            joint.find("axis").get("xyz") if joint.find("axis") is not None else "1 0 0"
        )
        require(np.linalg.norm(axis) > 1e-10)
        definitions[name] = (kind, lo, hi, axis / np.linalg.norm(axis), joint.find("mimic"))
    require(set(values) <= definitions.keys())
    # For every follower q = a * driver + b, intersect its limits with the driver range.
    relations = {}
    bounds = {
        name: [lo, hi] for name, (_, lo, hi, _, mimic) in definitions.items() if mimic is None
    }

    def relation(name, seen):
        require(name in definitions and name not in seen)
        if name in relations:
            return relations[name]
        kind, lo, hi, _, mimic = definitions[name]
        if mimic is None:
            result = (name, 1.0, 0.0)
        else:
            require(name not in values)
            parent = mimic.attrib["joint"]
            driver, m, b = relation(parent, seen | {name})
            require((kind == "prismatic") == (definitions[parent][0] == "prismatic"))
            factor = float(mimic.get("multiplier", "1"))
            m, b = factor * m, factor * b + float(mimic.get("offset", "0"))
            require(np.isfinite([m, b]).all())
            if kind != "continuous":
                if m:
                    left, right = sorted(((lo - b) / m, (hi - b) / m))
                    interval = bounds[driver]
                    interval[0] = max(interval[0], left)
                    interval[1] = min(interval[1], right)
                else:
                    require(lo <= b <= hi)
            result = (driver, m, b)
        relations[name] = result
        return result

    for name in definitions:
        relation(name, set())
    sliders = []
    resolved = {}
    for name, (lo, hi) in bounds.items():
        if lo > hi:
            raise ImportIssue("Incompatible mimic limits: " + name[:100])
        default = float(np.clip(0, lo, hi))
        value = values.get(name, default)
        kind = definitions[name][0]
        if not np.isfinite(value) or not lo <= value <= hi:
            raise ImportIssue("Joint outside its allowed range: " + name[:100])
        resolved[name] = value
        if lo < hi:
            sliders.append(
                {"name": name, "type": kind, "lower": lo, "upper": hi, "default": default}
            )
    motions = {}
    for name, (kind, _, _, axis, _) in definitions.items():
        driver, m, b = relations[name]
        value = resolved[driver] * m + b
        require(np.isfinite(value))
        motions[name] = (
            tm.transformations.translation_matrix(axis * value)
            if kind == "prismatic"
            else tm.transformations.rotation_matrix(value, axis)
        )
    return motions, sliders


def poses(root, values=None, scale=None):
    links = root.findall("link")
    require(0 < len(links) <= 256)
    names = {link.get("name") for link in links}
    require(len(names) == len(links) and all(names))
    require(len(root.findall("joint")) == len(links) - 1)
    motions, sliders = controls(root, values or {})
    children = {name: [] for name in names}
    parents = set()
    joints = set()
    for joint in root.findall("joint"):
        if joint.get("type") not in {"fixed", "revolute", "continuous", "prismatic"}:
            raise ImportIssue("Unsupported joint type for " + str(joint.get("name"))[:100])
        name = joint.get("name")
        require(name and name not in joints)
        joints.add(name)
        parent = joint.find("parent")
        child = joint.find("child")
        require(parent is not None and child is not None)
        a, b = parent.get("link"), child.get("link")
        require(a in names and b in names and b not in parents)
        parents.add(b)
        children[a].append((b, transform(joint), motions.get(name, np.eye(4))))
    base = names - parents
    require(len(base) == 1)
    # ROS Z-up -> glTF Y-up: (x,y,z) -> (x,z,-y), metres in both.
    stack = [(base.pop(), tm.transformations.rotation_matrix(-np.pi / 2, [1, 0, 0]))]
    world = {}
    rest = {}
    stack = [(name, mat, mat) for name, mat in stack]
    while stack:
        name, mat, neutral = stack.pop()
        require(name not in world)
        world[name] = mat
        rest[name] = neutral
        for child, offset, motion in children[name]:
            joint_frame = neutral @ offset
            if scale is not None:
                for local, basis in ((offset, neutral), (motion, joint_frame)):
                    axes = basis[:3, :3]
                    local[:3, 3] = axes.T @ (scale * (axes @ local[:3, 3]))
            stack.append((child, mat @ offset @ motion, joint_frame))
    require(len(world) == len(links))
    return world, rest, sliders


# Cache untransformed geometry only. Each request still supplies its own verified
# source, and each visual is copied before applying colors or scale.
MESH_BUDGET = 64 * 1024**2
_meshes = OrderedDict()
_mesh_lock = Lock()


def mesh_file(name, data):
    key = (PurePosixPath(name).suffix.lower(), hashlib.sha256(data).digest())
    with _mesh_lock:
        if key in _meshes:
            _meshes.move_to_end(key)
            return _meshes[key][0]
    mesh = decode_mesh(name, data)
    if mesh is None:
        return None
    size = mesh.vertices.nbytes + mesh.faces.nbytes
    if size <= MESH_BUDGET:
        with _mesh_lock:
            _meshes[key] = (mesh, size)
            while len(_meshes) > 128 or sum(n for _, n in _meshes.values()) > MESH_BUDGET:
                _meshes.popitem(last=False)
    return mesh


def decode_mesh(name, data):
    ext = PurePosixPath(name).suffix.lower()
    if ext == ".obj":
        obj = obj_surface(data)
    elif ext == ".dae":
        obj = dae_surface(data)
    elif ext == ".stl":
        obj = tm.load_mesh(io.BytesIO(data), file_type="stl", process=False, allow_remote=False)
    elif ext == ".ply":
        # Only parse PLY vertex and face data. Never resolve texture references.
        result = tm.exchange.ply.load_ply(io.BytesIO(data), resolver=None, fix_texture=False)
        if "faces" not in result:
            return None
        obj = tm.Trimesh(vertices=result["vertices"], faces=result["faces"], process=False)
    else:
        raise ImportIssue("Use STL, OBJ, static DAE or PLY meshes.")
    if obj is None:
        return None
    require(0 < len(obj.faces) <= FACE_LIMIT and np.isfinite(obj.vertices).all())
    return obj


def primitive(node):
    if node.tag == "box":
        size = numbers(node.attrib["size"])
        require((size > 0).all())
        return tm.creation.box(extents=size)
    require(node.tag in ("sphere", "cylinder"))
    radius = numbers(node.attrib["radius"], 1)[0]
    require(radius > 0)
    if node.tag == "sphere":
        return tm.creation.icosphere(subdivisions=3, radius=radius)
    length = numbers(node.attrib["length"], 1)[0]
    require(length > 0)
    return tm.creation.cylinder(radius=radius, height=length, sections=48)


def articulate(data, values=None, scale=None):
    with decode_input():
        return _articulate(data, values, scale)


def _articulate(data, values, scale):
    xml, origin, files = bundle(data)
    root = fromstring(xml, forbid_dtd=True, forbid_entities=True, forbid_external=True)
    if root.tag != "robot" or any("xacro" in node.tag for node in root.iter()):
        raise ImportIssue("Provide an expanded URDF robot description.")

    world, rest, sliders = poses(root, values, scale)
    palette = {m.get("name"): m for m in root.findall("material")}

    scene = tm.Scene()
    cache = {}
    faces = vertices = 0
    for link in root.findall("link"):
        name = link.attrib["name"]
        for i, visual in enumerate(link.findall("visual")):
            require(len(scene.geometry) < 512)
            geom = visual.find("geometry")
            require(geom is not None and len(geom) == 1)
            shape = geom[0]
            if shape.tag == "mesh":
                path = resolve(shape.attrib["filename"], origin, files)
                if path not in cache:
                    cache[path] = mesh_file(path, files[path])
                mesh = cache[path]
                if mesh is None:
                    continue
            else:
                mesh = primitive(shape)
            faces += len(mesh.faces)
            vertices += len(mesh.vertices)
            require(faces <= FACE_LIMIT and vertices <= 1_500_000)
            if shape.tag == "mesh":
                mesh = mesh.copy()
                mesh_scale = numbers(shape.get("scale", "1 1 1"))
                require((mesh_scale > 0).all())
                mesh.apply_scale(mesh_scale)
            material = visual.find("material")
            if material is not None and material.find("color") is None:
                material = palette.get(material.get("name"))
            if material is not None and material.find("color") is not None:
                rgba = numbers(material.find("color").attrib["rgba"], 4)
                require((rgba >= 0).all() and (rgba <= 1).all())
                mesh.visual.vertex_colors = np.rint(rgba * 255).astype(np.uint8)
            local = transform(visual)
            if scale is not None:
                axes = rest[name][:3, :3]
                local[:3, :] = (axes.T @ np.diag(scale) @ axes) @ local[:3, :]
            scene.add_geometry(mesh, node_name=f"{name}_{i}", transform=world[name] @ local)
    if not faces:
        raise ImportIssue(
            "No renderable surface found. Lines and points alone cannot be picked."
        )
    require(
        faces
        and np.isfinite(scene.bounds).all()
        and (scene.extents > 1e-7).all()
        and max(scene.extents) < 1000
    )
    return scene, world, sliders


def convert(data: bytes) -> bytes:
    return binary(articulate(data)[0])
