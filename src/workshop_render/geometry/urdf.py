"""URDF visual geometry and manual joint transforms, entirely in memory."""

import hashlib
import io
import logging
import os
import posixpath
import stat
import subprocess
import sys
from collections import OrderedDict
from pathlib import PurePosixPath
from queue import Empty, Queue
from threading import Lock, Thread
from typing import NamedTuple
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

import numpy as np
import trimesh as tm
from defusedxml.ElementTree import fromstring

from ..errors import InvalidInput, decode_input
from . import sevenzip_decode as sevenzip
from . import urdf_axis
from .glb import (
    GLB_SAFE_DIAGNOSTICS,
    MAX_BYTES,
    binary,
    read_visual_mesh,
    require,
    require_triangle_mesh,
)
from .surfaces import FACE_LIMIT, ImportIssue, dae_surface, obj_surface

XML_LIMIT = 2 * 1024**2
MAX_NATIVE_NAME_LENGTH = 255  # Existing API catalog identifier envelope.


_archive_cache = None
_archive_lock = Lock()
_SEVENZIP_ERRORS = {
    sevenzip.MALFORMED: "Unreadable 7z. Use one complete, unsplit 7z or ZIP archive.",
    sevenzip.ENCRYPTED: "Encrypted 7z is not supported. Repack without a password.",
    sevenzip.INVALID_CONTENTS: (
        "Use exactly one expanded .urdf with relative dependencies. "
        "Links and unsafe paths are not supported."
    ),
    sevenzip.LIMIT: "7z exceeds import limits. Use a smaller archive or repack as ZIP.",
    sevenzip.UNAVAILABLE: "7z decoder unavailable. Repack the URDF dependencies as ZIP.",
}


def _normalized_7z(data):
    global _archive_cache

    key = hashlib.sha256(data).digest()
    with _archive_lock:
        if _archive_cache is not None and _archive_cache[0] == key:
            return _archive_cache[1]
    env = {
        name: os.environ[name]
        for name in ("PATH", "PYTHONPATH", "SYSTEMROOT", "WINDIR", "LANG", "LC_ALL")
        if name in os.environ
    }
    limit = sevenzip.MAX_EXPANDED + 1024**2
    try:
        proc = subprocess.Popen(
            [sys.executable, "-B", "-m", "workshop_render.geometry.sevenzip_decode"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            env=env, creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
    except OSError:
        raise ImportIssue(_SEVENZIP_ERRORS[sevenzip.UNAVAILABLE]) from None
    output = Queue(maxsize=1)

    def write():
        try:
            with proc.stdin:
                proc.stdin.write(data)
        except (BrokenPipeError, OSError):
            pass

    def read():
        chunks = bytearray()
        try:
            with proc.stdout:
                while chunk := proc.stdout.read(65536):
                    if len(chunks) + len(chunk) > limit:
                        output.put(None)
                        return
                    chunks.extend(chunk)
            output.put(bytes(chunks))
        except OSError:
            output.put(None)

    writer = Thread(target=write, daemon=True)
    reader = Thread(target=read, daemon=True)
    writer.start()
    reader.start()
    try:
        normalized = output.get(timeout=6)
        if normalized is None:
            raise ImportIssue(_SEVENZIP_ERRORS[sevenzip.LIMIT])
        code = proc.wait(timeout=1)
        if code != 0:
            raise ImportIssue(_SEVENZIP_ERRORS.get(code, _SEVENZIP_ERRORS[sevenzip.LIMIT]))
        if not normalized.startswith(b"PK"):
            raise ImportIssue(_SEVENZIP_ERRORS[sevenzip.INVALID_CONTENTS])
    except (Empty, subprocess.TimeoutExpired):
        raise ImportIssue(_SEVENZIP_ERRORS[sevenzip.LIMIT]) from None
    finally:
        if proc.poll() is None:
            proc.kill()
        proc.wait()
        writer.join(timeout=1)
        reader.join(timeout=1)
    with _archive_lock:
        _archive_cache = (key, normalized)
    return normalized


def bundle(data):
    require(0 < len(data) <= MAX_BYTES)
    if data.startswith(sevenzip.MAGIC):
        data = _normalized_7z(data)
    if not data.startswith(b"PK"):
        require(len(data) <= XML_LIMIT)
        return data, "", {}
    files = {}
    total = 0
    seen = set()
    with ZipFile(io.BytesIO(data)) as archive:
        require(len(archive.infolist()) <= 256)
        for info in archive.infolist():
            name = info.filename
            require(info.orig_filename == name)
            canonical = name[:-1] if info.is_dir() else name
            require(sevenzip._valid_name(canonical) and canonical not in seen)
            seen.add(canonical)
            kind = stat.S_IFMT(info.external_attr >> 16)
            require(kind in (0, stat.S_IFDIR if info.is_dir() else stat.S_IFREG))
            require(info.compress_type in (ZIP_STORED, ZIP_DEFLATED) and not info.flag_bits & 1)
            if info.is_dir():
                continue
            # Retain unrelated attachments as bounded opaque bytes. Never
            # unpack archives recursively or execute their content.
            total += info.file_size
            require(total <= 64 * 1024**2 and info.file_size <= MAX_BYTES)
            if name.lower().endswith(".urdf"):
                require(info.file_size <= XML_LIMIT)
            with archive.open(info) as member:
                payload = member.read(info.file_size + 1)
            require(len(payload) == info.file_size)
            files[name] = payload
    urdfs = [name for name in files if name.lower().endswith(".urdf")]
    if len(urdfs) != 1:
        raise ImportIssue("Include exactly one expanded .urdf in the archive. Expand Xacro first.")
    return files[urdfs[0]], urdfs[0], files


def resolve(uri, origin, files):
    require(isinstance(uri, str) and uri.isprintable() and not any(c in uri for c in ('%', '?', '#')))
    if uri.startswith("package://"):
        rel = uri[len("package://") :]
        require("/" in rel and ".." not in rel.split("/") and not rel.startswith("/"))
        names = [k for k in files if k == rel or k.endswith("/" + rel)]
        # A zip of just the package contents may omit the package folder.
        if not names:
            tail = rel.split("/", 1)[1]
            names = [k for k in files if k == tail or k.endswith("/" + tail)]
        if len(names) != 1:
            raise ImportIssue("Missing or ambiguous archive mesh path: " + rel[:160])
        return names[0]
    require(uri and not uri.startswith("/") and ":" not in uri and "\\" not in uri)
    name = posixpath.normpath(posixpath.join(posixpath.dirname(origin), uri))
    if name.startswith("../") or name not in files:
        raise ImportIssue(
            "Package the URDF and its dependencies in a ZIP or 7z preserving relative paths. Missing mesh: "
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
        if kind not in {"fixed", "revolute", "continuous", "prismatic"}:
            raise ImportIssue("Unsupported joint type for " + str(joint.get("name"))[:100])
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


def native_name(value):
    return isinstance(value, str) and 0 < len(value) <= MAX_NATIVE_NAME_LENGTH and value.isprintable()


def poses(root, values=None, scale=None):
    links = root.findall("link")
    require(0 < len(links) <= 256)
    names = {link.get("name") for link in links}
    require(len(names) == len(links) and all(native_name(n) for n in names))
    require(len(root.findall("joint")) == len(links) - 1)
    motions, sliders = controls(root, values or {})
    children = {name: [] for name in names}
    parents = set()
    joints = set()
    for joint in root.findall("joint"):
        name = joint.get("name")
        require(native_name(name) and name not in joints)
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
MAX_GLB_MESH_PIXELS = 8_388_608
MAX_URDF_GLB_PIXELS = 16_777_216
IDENTITY = np.eye(4)


class VisualMesh(NamedTuple):
    parts: tuple
    texture_pixels: int = 0


def mesh_file(name, data):
    key = (PurePosixPath(name).suffix.lower(), hashlib.sha256(data).digest())
    with _mesh_lock:
        if key in _meshes:
            _meshes.move_to_end(key)
            return _meshes[key][0]
    if key[0] == ".glb":
        visual = decode_glb_visual(data)
    else:
        mesh = decode_mesh(name, data)
        visual = VisualMesh(((mesh, IDENTITY),)) if mesh is not None else VisualMesh(())
    size = visual.texture_pixels * 4 + sum(
        mesh.vertices.nbytes + mesh.faces.nbytes + mesh.vertices.shape[0] * 32
        for mesh, _ in visual.parts
    )
    if size <= MESH_BUDGET:
        with _mesh_lock:
            _meshes[key] = (visual, size)
            while len(_meshes) > 128 or sum(n for _, n in _meshes.values()) > MESH_BUDGET:
                _meshes.popitem(last=False)
    return visual


def decode_glb_visual(data):
    from .display_lod import authoritative
    from .preview_compat import GLB_COMPAT_DIAGNOSTICS, prepare_render_glb

    try:
        authoritative(data)
        src, pixels = read_visual_mesh(prepare_render_glb(data), max_texture_pixels=MAX_GLB_MESH_PIXELS,
                                       max_vertices=1_500_000)
        parts = []
        rendered_pixels = 0
        for key in src.graph.nodes_geometry:
            matrix, geometry = src.graph[key]
            mesh = src.geometry[geometry]
            require_triangle_mesh(mesh, vertex_limit=1_500_000, face_limit=FACE_LIMIT)
            require(np.isfinite(matrix).all())
            require(np.allclose(matrix[3], [0, 0, 0, 1]))
            if mesh.visual.kind == "texture":
                material = mesh.visual.material
                image = getattr(material, "baseColorTexture", None)
                if image is None:
                    image = getattr(material, "image", None)
                if image is not None:
                    rendered_pixels += image.width * image.height
            parts.append((mesh, matrix))
        return VisualMesh(tuple(parts), max(rendered_pixels, pixels))
    except (ValueError, TypeError, KeyError, AttributeError, IndexError, OverflowError, OSError) as exc:
        message = "Use a valid static GLB visual mesh with embedded resources within texture limits."
        # Only stable diagnostics owned by our validation boundary are exposed.
        if isinstance(exc, InvalidInput) and str(exc) in GLB_SAFE_DIAGNOSTICS | GLB_COMPAT_DIAGNOSTICS:
            message += " " + str(exc)
        raise ImportIssue(message) from exc


def preflight_ply(data):
    """Bound declared PLY rows before a generic parser allocates per-row arrays."""
    require(0 < len(data) <= MAX_BYTES)
    header = data[:64 * 1024]
    pos = header.find(b"\nend_header")
    require(pos >= 0, "Invalid PLY header")
    newline = header.find(b"\n", pos + 1)
    require(newline >= 0 and header[pos + 1:newline].strip() == b"end_header",
            "Invalid PLY header")
    elements = {}
    ascii_mode = False
    for line in header[:newline].splitlines():
        fields = line.split()
        if fields[:1] == [b"format"]:
            require(len(fields) == 3 and fields[2] == b"1.0")
            ascii_mode = fields[1] == b"ascii"
        elif fields[:1] == [b"element"]:
            require(len(fields) == 3 and fields[1] not in elements
                    and len(fields[2]) <= 8 and fields[2].isdigit())
            elements[fields[1]] = int(fields[2])
    require(elements.get(b"vertex", 0) <= 1_500_000
            and elements.get(b"face", 0) <= FACE_LIMIT
            and sum(elements.values()) <= 2_500_000,
            "Scene vertex or visual budget exceeded")
    if ascii_mode:
        # Standard ASCII PLY has one row per element, allowing trailing CR/LF.
        require(data.count(b"\n", newline + 1) <= sum(elements.values()) + 64,
                "Scene vertex or visual budget exceeded")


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
        preflight_ply(data)
        result = tm.exchange.ply.load_ply(io.BytesIO(data), resolver=None, fix_texture=False,
                                          skip_materials=True)
        if "faces" not in result:
            return None
        obj = tm.Trimesh(vertices=result["vertices"], faces=result["faces"], process=False)
    else:
        raise ImportIssue("Use STL, OBJ, static DAE, PLY or self-contained static GLB visual meshes.")
    if obj is None:
        return None
    return require_triangle_mesh(obj, vertex_limit=1_500_000, face_limit=FACE_LIMIT)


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


def _glb_axis_scores(link, visual, decoded, mesh_scale, local, origin, files):
    """Optional link-local comparison with the authored binary STL collision.

    Do not decode otherwise-unused collision geometry through a native loader.
    Unusable collision references are not an import failure when valid visual
    geometry exists; they merely cannot corroborate this coordinate inference.
    """
    if len(link.findall("visual")) != 1 or not decoded.parts:
        return None
    collisions = link.findall("collision")
    if not collisions:
        return None
    try:
        references = []
        for item in collisions:
            shape = item.find("geometry/mesh")
            if shape is None:
                return None
            path = resolve(shape.attrib["filename"], origin, files)
            if not path.lower().endswith(".stl"):
                return None
            cs = numbers(shape.get("scale", "1 1 1"))
            if (cs == 0).any():
                return None
            cm = transform(item) @ np.diag([*cs, 1])
            references.append(urdf_axis.binary_stl_bounds(files[path], cm))
        reference = urdf_axis.combine_bounds(references)
        parent = local @ np.diag([*mesh_scale, 1])
        scores = []
        for axis in (IDENTITY, urdf_axis.GLTF_TO_ROS):
            parts = [
                urdf_axis.transformed_bounds(mesh.vertices, parent @ axis @ matrix)
                for mesh, matrix in decoded.parts
            ]
            scores.append(urdf_axis.comparison_score(
                urdf_axis.combine_bounds(parts), reference,
            ))
        return tuple(scores)
    except (ValueError, TypeError, KeyError, AttributeError, IndexError, OverflowError, OSError):
        # Existing authored visual parsing remains authoritative, including the
        # previous behavior for an unused broken/missing collision reference.
        return None


def _articulate(data, values, scale):
    xml, origin, files = bundle(data)
    root = fromstring(xml, forbid_dtd=True, forbid_entities=True, forbid_external=True)
    if root.tag != "robot" or any("xacro" in node.tag for node in root.iter()):
        raise ImportIssue("Provide an expanded URDF robot description.")

    world, rest, sliders = poses(root, values, scale)
    palette = {m.get("name"): m for m in root.findall("material")}

    scene = tm.Scene()
    cache = {}
    faces = vertices = pixels = 0
    fallback_links = 0
    glb_links = {
        link.attrib["name"] for link in root.findall("link")
        if any(mesh.get("filename", "").lower().endswith(".glb")
               for mesh in link.findall("visual/geometry/mesh"))
    }
    axis_key = hashlib.sha256(data).digest() if glb_links else None
    axis_decision = urdf_axis.cached_axis(axis_key) if axis_key is not None else None
    pending_axis = axis_key is not None and axis_decision is None
    scores = {}
    alternates = {}
    for link in root.findall("link"):
        name = link.attrib["name"]
        part_index = 0
        def append_visual(visual, authored_visual=False):
            nonlocal faces, vertices, pixels, part_index
            is_glb_visual = False
            geom = visual.find("geometry")
            require(geom is not None and len(geom) == 1)
            shape = geom[0]
            if shape.tag == "mesh":
                path = resolve(shape.attrib["filename"], origin, files)
                is_glb_visual = authored_visual and path.lower().endswith(".glb")
                if path not in cache:
                    cache[path] = mesh_file(path, files[path])
                decoded = cache[path]
                mesh_scale = numbers(shape.get("scale", "1 1 1"))
                if (mesh_scale == 0).any():
                    raise ImportIssue("URDF mesh scale must be nonzero.")
            else:
                decoded = VisualMesh(((primitive(shape), IDENTITY),))
                mesh_scale = np.ones(3)
            pixels += decoded.texture_pixels
            require(pixels <= MAX_URDF_GLB_PIXELS, "URDF GLB texture budget exceeded")
            material = visual.find("material")
            if material is not None and material.find("color") is None:
                material = palette.get(material.get("name"))
            if material is not None and material.find("color") is not None:
                rgba = numbers(material.find("color").attrib["rgba"], 4)
                require((rgba >= 0).all() and (rgba <= 1).all())
            else:
                rgba = None
            authored_local = transform(visual)
            local = authored_local.copy()
            if scale is not None:
                axes = rest[name][:3, :3]
                local[:3, :] = (axes.T @ np.diag(scale) @ axes) @ local[:3, :]
            parent = world[name] @ local @ np.diag([*mesh_scale, 1])
            axis = (
                urdf_axis.GLTF_TO_ROS
                if is_glb_visual and axis_decision is not None and axis_decision.corrected
                else IDENTITY
            )
            for mesh, mesh_transform in decoded.parts:
                require_triangle_mesh(mesh, vertex_limit=1_500_000, face_limit=FACE_LIMIT)
                faces += len(mesh.faces)
                vertices += len(mesh.vertices)
                require(faces <= FACE_LIMIT and vertices <= 1_500_000 and part_index < 512)
                require(len(scene.geometry) < 512)
                mesh = mesh.copy()
                if rgba is not None:
                    mesh.visual.vertex_colors = np.rint(rgba * 255).astype(np.uint8)
                matrix = parent @ axis @ mesh_transform
                alternate = (
                    parent @ urdf_axis.GLTF_TO_ROS @ mesh_transform
                    if is_glb_visual and pending_axis else None
                )
                # Factor a local reflection into this per-instance mesh copy.
                # Trimesh corrects face winding and normals. The remaining
                # affine preserves world vertices, UV associations, link
                # transforms and the cached source without reversing winding.
                if np.linalg.slogdet(matrix[:3, :3])[0] < 0:
                    reflect = np.diag([-1.0, 1.0, 1.0, 1.0])
                    mesh.apply_transform(reflect)
                    matrix = matrix @ reflect
                    if alternate is not None:
                        alternate = alternate @ reflect
                node_name = f"{name}_{part_index}"
                scene.add_geometry(
                    mesh, node_name=node_name, transform=matrix,
                )
                if alternate is not None:
                    alternates[node_name] = alternate
                part_index += 1
            if is_glb_visual and pending_axis:
                # Evidence uses the raw link-local visual, independent of
                # current joint pose or user scale. Compute only after normal
                # native geometry budgets have admitted these parts.
                score = _glb_axis_scores(
                    link, visual, decoded, mesh_scale, authored_local, origin, files,
                )
                if score is not None:
                    scores[name] = score

        for visual in link.findall("visual"):
            append_visual(visual, authored_visual=True)
        # Some vendor robot packages provide only the collision *mesh* for
        # a physical link, or a line-only visual guide. If no visible triangle
        # was authored for this link, render its collision mesh at the exact
        # collision origin/scale instead of making the link disappear.
        # Do not render dummy collision primitives or overlay collision on a
        # valid visual. A broken/missing authored visual still fails above.
        if part_index == 0:
            for collision in link.findall("collision"):
                if collision.find("geometry/mesh") is not None:
                    append_visual(collision)
            fallback_links += part_index > 0
    if pending_axis:
        axis_decision = urdf_axis.decide_axis(glb_links, scores)
        if axis_decision.corrected:
            # Same admitted meshes, no re-decode, no source mutation. Updating
            # graph matrices gives the identical result to a cache hit.
            for node_name, matrix in alternates.items():
                _, geometry_name = scene.graph[node_name]
                scene.graph.update(
                    frame_to=node_name, frame_from=scene.graph.base_frame,
                    geometry=geometry_name, matrix=matrix,
                )
        urdf_axis.store_axis(axis_key, axis_decision)
        logging.getLogger(__name__).info(
            "urdf_glb_visual_axis corrected=%s glb_links=%d paired_links=%d inverse_votes=%d reason=%s",
            axis_decision.corrected, len(glb_links), axis_decision.evidence_links,
            axis_decision.inverse_votes, axis_decision.reason,
        )
    if fallback_links:
        logging.getLogger(__name__).info("urdf_collision_mesh_fallback links=%d", fallback_links)
    scene.metadata["urdf_collision_mesh_fallback_links"] = fallback_links
    scene.metadata["urdf_glb_texture_pixels"] = pixels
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
