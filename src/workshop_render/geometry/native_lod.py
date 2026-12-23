"""Experimental, opt-in native link visual LOD; source/FK remains authoritative.

Process-local scoped cache stores only immutable source face-index selections.
Never stores a posed mesh or serializes/recenters a link; all attributes are
selected from the source decoded again by the existing exact URDF importer.
"""

import hashlib
import math
import os
from collections import OrderedDict
from dataclasses import dataclass

import numpy as np
import trimesh as tm

from ..plan_mesh_proxy import allocate as allocate_parts
from .glb import require
from .proxy import reduced_faces

MIN_FACES = 4096
KEEP_PERCENT = 25
CACHE_BYTES = 12 * 1024**2
CACHE_ENTRIES = 128
VERSION = "native-index-lod-v1"
_cache = OrderedDict()
_cache_bytes = 0


@dataclass(frozen=True)
class Part:
    name: str
    faces: int
    reducible: bool

    @property
    def floor(self):
        return (
            min(self.faces, max(MIN_FACES, math.ceil(self.faces * KEEP_PERCENT / 100)))
            if self.reducible else self.faces
        )


def enabled():
    # Existing interactionProxy additionally required by scene.compute().
    return os.getenv("URDF_DISPLAY_LOD") == "1"


def _material_fingerprint(material):
    result = {"type": type(material).__name__}
    for name in (
        "baseColorFactor", "metallicFactor", "roughnessFactor", "emissiveFactor",
        "alphaMode", "alphaCutoff", "doubleSided", "diffuse", "ambient", "specular",
        "glossiness",
    ):
        value = getattr(material, name, None)
        if value is not None:
            result[name] = np.asarray(value).tolist()
    for name in (
        "baseColorTexture", "image", "normalTexture", "emissiveTexture",
        "occlusionTexture", "metallicRoughnessTexture",
    ):
        value = getattr(material, name, None)
        if value is not None:
            result[name] = (value.size, value.mode, hashlib.sha256(value.tobytes()).digest())
    return result


def _neutral_face_attributes(mesh):
    # Trimesh retains the binary STL per-face uint16 attribute word. A zero
    # word is neutral; nonzero or other per-face attributes are protected.
    if not mesh.face_attributes:
        return True
    if set(mesh.face_attributes) != {"stl"}:
        return False
    attr = np.asarray(mesh.face_attributes["stl"])
    return (attr.shape == (len(mesh.faces),) and attr.dtype == np.uint16
            and not np.any(attr))


def _nondegenerate(mesh):
    # Exact importer can accept degenerate triangles in vendor meshes.
    # The display simplifier cannot; protect their entire visual before
    # allocation, without repairing or rewriting source geometry.
    faces = np.asarray(mesh.faces)
    vertices = np.asarray(mesh.vertices)
    if faces.min() < 0 or faces.max() >= len(vertices):
        return False
    for start in range(0, len(faces), 65_536):
        tri = vertices[faces[start:start + 65_536]]
        normal = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
        if not np.isfinite(normal).all() or np.any(~np.any(normal != 0, axis=1)):
            return False
    return True


def can_reduce(mesh):
    if (len(mesh.faces) <= MIN_FACES or mesh.vertex_attributes
            or not _neutral_face_attributes(mesh) or not _nondegenerate(mesh)):
        return False
    visual = mesh.visual
    if type(visual) is tm.visual.ColorVisuals:
        if visual.kind is None:
            return True
        if visual.kind != "vertex":
            return False
        colors = np.asarray(visual.vertex_colors)
        return colors.shape == (len(mesh.vertices), 4) and bool(np.all(colors[:, 3] == 255))
    if type(visual) is not tm.visual.TextureVisuals or visual.kind != "texture":
        return False
    material = visual.material
    if type(material) not in (tm.visual.material.PBRMaterial, tm.visual.material.SimpleMaterial):
        return False
    uv = np.asarray(visual.uv)
    if uv.shape != (len(mesh.vertices), 2) or not np.isfinite(uv).all():
        return False
    if set(visual.vertex_attributes.keys()) - {"uv"}:
        return False
    if getattr(material, "alphaMode", None) not in (None, "OPAQUE"):
        return False
    if np.asarray(material.main_color)[3] != 255:
        return False
    # Protect alpha channels and multi-map cases until separately evaluated.
    if any(getattr(material, n, None) is not None for n in (
        "normalTexture", "emissiveTexture", "occlusionTexture", "metallicRoughnessTexture",
    )):
        return False
    image = getattr(material, "baseColorTexture", None)
    if image is None:
        image = getattr(material, "image", None)
    return image is None or (image.mode in {"RGB", "L"} and "transparency" not in image.info)


def specs(scene):
    return tuple(
        Part(name, len(mesh.faces), can_reduce(mesh))
        for name in sorted(scene.graph.nodes_geometry)
        for mesh in (scene.geometry[scene.graph[name][1]],)
    )


def clear_cache():
    global _cache_bytes
    _cache.clear()
    _cache_bytes = 0


def _remember(key, value):
    global _cache_bytes
    if len(value) > CACHE_BYTES:
        return
    old = _cache.pop(key, None)
    if old is not None:
        _cache_bytes -= len(old)
    while _cache and (_cache_bytes + len(value) > CACHE_BYTES or len(_cache) >= CACHE_ENTRIES):
        _, old = _cache.popitem(last=False)
        _cache_bytes -= len(old)
    _cache[key] = value
    _cache_bytes += len(value)


def validate_selection(faces, vertex_count, cap):
    require(
        faces.ndim == 2 and faces.shape[1] == 3 and 0 < len(faces) <= cap
        and faces.min() >= 0 and faces.max() < vertex_count
        and not np.any(faces == np.roll(faces, 1, axis=1)),
        "Invalid native display reduction",
    )


def _candidate(mesh, faces):
    # Trimesh compacts retained vertices in ascending original-index order.
    used = np.unique(faces)
    candidate = mesh.copy()
    candidate.faces = faces.copy()
    candidate.remove_unreferenced_vertices()
    if "stl" in mesh.face_attributes:
        candidate.face_attributes["stl"] = np.zeros(len(faces), dtype=np.uint16)
    require(
        np.array_equal(candidate.vertices, mesh.vertices[used])
        and np.array_equal(candidate.faces, np.searchsorted(used, faces))
        and candidate.visual.kind == mesh.visual.kind,
        "Native display reduction changed source attributes",
    )
    if mesh.visual.kind == "vertex":
        require(np.array_equal(candidate.visual.vertex_colors, mesh.visual.vertex_colors[used]),
                "Native display reduction changed source colors")
    if mesh.visual.kind == "texture":
        require(np.array_equal(candidate.visual.uv, mesh.visual.uv[used]),
                "Native display reduction changed source UVs")
        require(_material_fingerprint(candidate.visual.material) ==
                _material_fingerprint(mesh.visual.material),
                "Native display reduction changed source material")
    return candidate


class VisualReducer:
    """A deterministic per-source budget attached to exact URDF articulation."""

    def __init__(self, raw_digest, parts, cap, scope):
        self.digest = raw_digest
        self.scope = scope
        require(len({p.name for p in parts}) == len(parts), "Duplicate native visual")
        rows = [{"triangles": p.faces, "external": p.reducible} for p in parts]
        try:
            caps, _ = allocate_parts(rows, cap, minimum=MIN_FACES, keep_percent=KEEP_PERCENT)
        except ValueError:
            require(False, "Protected native visual minimum exceeds display capacity")
        self.parts = {p.name: (p, n) for p, n in zip(parts, caps, strict=True)}

    def __call__(self, name, mesh):
        # Loaded lazily to avoid a module cycle with display preflight.
        from .scene_budget import quality_check, sample_points

        require(name in self.parts, "Native visual inventory changed")
        part, cap = self.parts[name]
        require(len(mesh.faces) == part.faces, "Native visual inventory changed")
        if part.faces <= cap:
            return mesh
        require(part.reducible and can_reduce(mesh), "Native visual cannot be safely reduced")
        key = (self.scope, self.digest, VERSION, name, cap)
        hit = _cache.pop(key, None) if self.scope is not None else None
        if hit is not None:
            _cache[key] = hit
            # Bytes produced only after validation, same source/scope/version.
            require(len(hit) % 12 == 0, "Invalid native display cache")
            faces = np.frombuffer(hit, dtype="<u4").reshape(-1, 3).astype(np.int64)
        else:
            faces = reduced_faces(mesh, cap)
            require(faces is not None, "Could not reduce native visual within safe budget")
        validate_selection(faces, len(mesh.vertices), cap)
        candidate = _candidate(mesh, faces)
        if hit is None:
            # Bounded deterministic bidirectional sampled distance, not a
            # certified Hausdorff or contact-feature error bound.
            quality_check(candidate, mesh.bounds, sample_points(mesh))
            quality_check(mesh, mesh.bounds, sample_points(candidate))
            if self.scope is not None:
                _remember(key, faces.astype("<u4").tobytes())
        return candidate

