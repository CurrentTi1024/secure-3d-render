"""Explicit, bounded display-only scene LOD. Never serves pick/measure/export geometry."""

import hashlib
import logging
import math
from collections import Counter, OrderedDict
from dataclasses import dataclass

import numpy as np
import trimesh as tm
import vtk

from ..errors import InvalidInput, decode_input
from ..simplify_mesh import polydata
from . import urdf
from .assembly import SCENE_VERTEX_LIMIT, SCENE_VISUAL_LIMIT, assemble
from .glb import (
    DISPLAY_SOURCE_FACE_LIMIT,
    EXACT_FACE_LIMIT,
    binary,
    inspect_glb,
    posed,
    read,
    read_visual_mesh,
    require,
)
from .proxy import count, shrink, simplify
from .shared_proxy_cache import configured_cache, validated_scope

# Render budget is separate from authoritative original complexity. A single
# exact input remains limited to 1M triangles; display-only static GLB may reach 1.5M.
ORIGINAL_VISIBLE_LIMIT = 3_000_000
DISPLAY_FACE_LIMIT = 1_000_000
# Important: a one-inflight worker may retain this cache concurrently with a
# cold native decode/decimation. Keep it deliberately small, process-local,
# disposable, and keyed by source bytes and exact chosen cap.
CACHE_BYTES = 24 * 1024**2
CACHE_ENTRIES = 6
STATS_ENTRIES = 32
MAX_RELATIVE_DRIFT = 0.005
_proxy_cache = OrderedDict()
_stats_cache = OrderedDict()
_proxy_bytes = 0


@dataclass(frozen=True)
class Stats:
    triangles: int
    corners: np.ndarray
    texture_pixels: int = 0
    vertices: int = 0
    visuals: int = 0
    decoded_vertices: int = 0
    decoded_visuals: int = 0
    attribute_bytes: int = 0


def scene_geometry_stats(model):
    """Measure already bounded decoded arrays without materializing extra normals."""
    occurrences = [model.geometry[model.graph[node][1]] for node in model.graph.nodes_geometry]
    vertices = sum(len(mesh.vertices) for mesh in occurrences)
    visuals = len(occurrences)
    decoded_vertices = sum(len(mesh.vertices) for mesh in model.geometry.values())
    decoded_visuals = len(model.geometry)
    # Vertex and index arrays plus conservative per-vertex normal/color/UV allowance.
    attribute_bytes = sum(mesh.vertices.nbytes + mesh.faces.nbytes + len(mesh.vertices)*32
                          for mesh in model.geometry.values())
    return vertices, visuals, decoded_vertices, decoded_visuals, attribute_bytes


def clear_cache():
    global _proxy_bytes
    _proxy_cache.clear()
    _stats_cache.clear()
    _proxy_bytes = 0


def corners(scene):
    """Actual local graph bounds, one transformed mesh AABB per geometry occurrence."""
    pieces = []
    for name in scene.graph.nodes_geometry:
        transform, key = scene.graph[name]
        box = tm.bounds.corners(scene.geometry[key].bounds)
        pieces.append(tm.transform_points(box, transform))
    return np.concatenate(pieces)


def source_key(raw):
    return hashlib.sha256(raw).digest()


def _cached_stats(kind, key, scope, load):
    cache_key = (scope, kind, key)
    hit = _stats_cache.pop(cache_key, None) if scope is not None else None
    if hit is None:
        hit = load()
    if scope is not None:
        _stats_cache[cache_key] = hit
        while len(_stats_cache) > STATS_ENTRIES:
            _stats_cache.popitem(last=False)
    return hit


def static_stats(raw, key, scope=None):
    def load():
        with decode_input():
            budget = inspect_glb(raw, max_faces=DISPLAY_SOURCE_FACE_LIMIT, return_budget=True)
        scene = read(raw, max_faces=DISPLAY_SOURCE_FACE_LIMIT, _validated_pixels=budget.pixels)
        return Stats(count(scene), corners(scene), budget.pixels, budget.vertices,
                     budget.visuals, budget.decoded_vertices, budget.decoded_visuals,
                     budget.attribute_bytes)

    return _cached_stats("glb", key, scope, load)


def native_stats(raw, scope=None):
    """Cache only bounded native preflight metadata, never a posed rig or mesh."""

    def load():
        scene, _, _ = urdf.articulate(raw)
        return Stats(
            count(scene), corners(scene), scene.metadata.get("urdf_glb_texture_pixels", 0),
            *scene_geometry_stats(scene),
        )

    return _cached_stats("urdf", source_key(raw), scope, load)


def geometric_salience(stats, node):
    """Orientation-independent upper bound on projected area (world diagonal²).

    Scale changes affect allocation, but camera orbit, object rotation,
    translation, attachment orientation and zoom cannot invalidate the proxy.
    """
    span = np.ptp(stats.corners, axis=0) * np.asarray(node.get("scale", [1, 1, 1]))
    return float(max(1e-12, np.dot(span, span)))


def allocate(counts, repeats, areas, protected, target):
    """One per-source cap; every visible occurrence consumes that cap.

    Keep native and small sources exact. Protect at least 10% of each larger
    static model, then water-fill the remaining visible budget according to
    sqrt(face count) * sqrt(geometric salience), clamped around the median.
    """
    keys = list(counts)
    floors = {
        k: counts[k]
        if k in protected or counts[k] <= 4096
        else min(counts[k], max(4096, math.ceil(counts[k] * 0.1)))
        for k in keys
    }
    floor = sum(floors[k] * repeats[k] for k in keys)
    require(
        floor <= target, "Protected model minimum exceeds display capacity; isolate a subset"
    )
    cap = floors.copy()
    remaining = target - floor
    available = [k for k in keys if cap[k] < counts[k]]
    baseline = max(1e-12, float(np.median([areas[k] for k in available]))) if available else 1
    weight = {
        k: math.sqrt(counts[k]) * math.sqrt(max(0.0625, min(16.0, areas[k] / baseline)))
        for k in available
    }
    while remaining > 0 and available:
        total = sum(weight[k] * repeats[k] for k in available)
        increments = {
            k: min(counts[k] - cap[k], int(remaining * weight[k] / total)) for k in available
        }
        # Integer rounding may leave fewer than one visible occurrence. Use a
        # deterministic best-weight source when one still fits.
        if not any(increments.values()):
            fitting = [k for k in available if repeats[k] <= remaining]
            if not fitting:
                break
            increments[max(fitting, key=lambda k: weight[k])] = 1
        for k, n in increments.items():
            cap[k] += n
            remaining -= n * repeats[k]
        available = [k for k in available if cap[k] < counts[k]]
    return cap


def sample_points(mesh, n=256):
    indices = np.linspace(0, len(mesh.faces) - 1, min(n, len(mesh.faces)), dtype=np.int64)
    tri = mesh.vertices[mesh.faces[indices]]
    return np.concatenate((tri.mean(axis=1), tri.reshape(-1, 3)))


def quality_check(mesh, before_bounds, points):
    """Bound sampled original→proxy surface deviation plus local AABB drift.

    This is a deterministic subset, not a certified Hausdorff maximum.
    DecimatePro also retains boundary vertices and topology.
    """
    diag = float(np.linalg.norm(before_bounds[1] - before_bounds[0]))
    require(diag > 0)
    require(
        np.max(np.abs(mesh.bounds - before_bounds)) <= diag * MAX_RELATIVE_DRIFT,
        "Display proxy would change model bounds beyond tolerance",
    )
    locator = vtk.vtkImplicitPolyDataDistance()
    locator.SetInput(polydata(mesh.vertices, mesh.faces))
    drift = max(abs(locator.EvaluateFunction(point)) for point in points)
    require(
        drift <= diag * MAX_RELATIVE_DRIFT,
        "Display proxy sampled surface drift exceeds tolerance",
    )


def simplify_model(model, target):
    """Reduce only an independently decoded working copy; original bytes untouched."""
    before = count(model)
    if before <= target:
        return model
    repeats = Counter(model.graph[g][1] for g in model.graph.nodes_geometry)
    counts = {k: len(model.geometry[k].faces) for k in repeats}
    area = {
        k: max(1e-12, float(np.linalg.norm(model.geometry[k].extents) ** 2)) for k in repeats
    }
    protected = {k for k in repeats if model.geometry[k].visual.kind == "face"}
    targets = allocate(counts, repeats, area, protected, target)
    for key, cap in targets.items():
        mesh = model.geometry[key]
        if len(mesh.faces) > cap:
            bounds = mesh.bounds.copy()
            points = sample_points(mesh)
            simplify(mesh, target_faces=cap)
            require(
                0 < len(mesh.faces) <= cap,
                "Topology-preserving display reduction could not reach its safe budget",
            )
            quality_check(mesh, bounds, points)
        shrink(mesh)
    require(count(model) <= target, "Display triangle budget exceeded")
    return model


def _valid_proxy_bounds(model, stats):
    require(
        np.max(
            np.abs(
                model.bounds
                - np.array(
                    [
                        stats.corners.min(axis=0),
                        stats.corners.max(axis=0),
                    ]
                )
            )
        )
        <= max(1e-12, float(np.linalg.norm(np.ptp(stats.corners, axis=0))))
        * MAX_RELATIVE_DRIFT,
        "Display model bounds changed beyond tolerance",
    )


def _restore_proxy(encoded, stats, cap):
    # The derivative already has the original centered coordinates. Never
    # recenter it via read(), which would introduce source pivot drift.
    with decode_input():
        model, pixels = read_visual_mesh(encoded, max_texture_pixels=32_000_000)
    model.metadata["glb_texture_pixels"] = pixels
    require(0 < count(model) <= cap, "Display triangle budget exceeded")
    _valid_proxy_bounds(model, stats)
    return model


def _remember_proxy(cache_key, encoded):
    global _proxy_bytes
    previous = _proxy_cache.pop(cache_key, None)
    if previous is not None:
        _proxy_bytes -= len(previous)
    size = len(encoded)
    if size <= CACHE_BYTES:
        while _proxy_cache and (
            _proxy_bytes + size > CACHE_BYTES or len(_proxy_cache) >= CACHE_ENTRIES
        ):
            _, removed = _proxy_cache.popitem(last=False)
            _proxy_bytes -= len(removed)
        _proxy_cache[cache_key] = encoded
        _proxy_bytes += size


def proxy_model(raw, key, stats, cap, scope=None):
    global _proxy_bytes
    cache_key = (scope, key, cap)
    hit = _proxy_cache.pop(cache_key, None) if scope is not None else None
    if hit is not None:
        _proxy_bytes -= len(hit)
        try:
            restored = _restore_proxy(hit, stats, cap)
        except InvalidInput:
            logging.getLogger(__name__).warning("Local display proxy rejected; cache miss")
        else:
            _remember_proxy(cache_key, hit)
            return restored
    shared = configured_cache() if scope is not None else None
    if shared is not None:
        encoded = shared.get(scope, key, cap)
        if encoded is not None:
            try:
                restored = _restore_proxy(encoded, stats, cap)
            except InvalidInput:
                # Only format/contract failures are cache misses. Do not repeat
                # large allocations after resource exhaustion or internal errors.
                logging.getLogger(__name__).warning("Shared display proxy rejected; cache miss")
            else:
                _remember_proxy(cache_key, encoded)
                return restored
    # Do not retain the original or any live VTK/mesh objects in the cache.
    model = simplify_model(read(raw, max_faces=DISPLAY_SOURCE_FACE_LIMIT), cap)
    require(count(model) <= cap)
    _valid_proxy_bounds(model, stats)
    encoded = binary(model)
    del model
    restored = _restore_proxy(encoded, stats, cap)
    if scope is not None:
        _remember_proxy(cache_key, encoded)
    if shared is not None:
        shared.put(scope, key, cap, encoded)
    return restored


def display_scene(nodes, payloads, rigs, opts, *, target=None, original_limit=None):
    """Preflight and build only the display geometry required for explicit LOD.

    Decode each original source independently; native URDF controls/link visual
    meshes remain exact. Static candidates are decimated one source at a time
    before building the visible scene. Exact original bounds are computed from
    the original mesh-local corners and the actual resolved world transforms.
    """
    target = DISPLAY_FACE_LIMIT if target is None else target
    original_limit = ORIGINAL_VISIBLE_LIMIT if original_limit is None else original_limit
    scope = validated_scope(opts.get("cacheScope"))
    from . import display_lod

    lods = opts.get("displayLods", {})
    repeats = Counter(n["asset"] for n in nodes)
    stats, keys, areas = {}, {}, {}
    original = 0
    for asset, raw in payloads.items():
        if asset in rigs:
            # Counts and rest-pose salience are source-invariant. Final assembly
            # always articulates the original bytes at the requested joint pose.
            stats[asset] = native_stats(raw, scope)
        elif asset in lods:
            stats[asset] = display_lod.preflight(raw, lods[asset])
        else:
            keys[asset] = source_key(raw)
            stats[asset] = static_stats(raw, keys[asset], scope)
        source_faces = lods[asset]["sourceFaces"] if asset in lods else stats[asset].triangles
        original += source_faces * repeats[asset]
        require(
            original <= original_limit,
            "Original scene exceeds display capacity; isolate a subset",
        )
        areas[asset] = max(
            geometric_salience(stats[asset], n) for n in nodes if n["asset"] == asset
        )
    counts = {k: v.triangles for k, v in stats.items()}
    # A >1M admitted source is strictly display-only; never attempt to use
    # it as exact geometry. Keep any one such derivative below 750k faces.
    ceilings = {
        k: min(n, 750_000) if k not in rigs and n > EXACT_FACE_LIMIT else n
        for k, n in counts.items()
    }
    # A prepared LOD is a fixed candidate, never fed into the decimator. If
    # the chosen levels cannot satisfy a scene, the API may retry once with
    # L0 originals through the existing independent dynamic reduction path.
    try:
        caps = allocate(ceilings, repeats, areas, set(rigs) | set(lods), min(target, original))
    except InvalidInput as exc:
        if lods and str(exc) == "Protected model minimum exceeds display capacity; isolate a subset":
            raise InvalidInput(display_lod.REBUILD_REQUIRED) from exc
        raise
    # Coarse 32k bins stabilize cache keys for unequal multi-source budgets.
    # Never round exact/native sources, a sole reduced source, or below floor.
    reduced = [k for k in caps if caps[k] < counts[k]]
    if len(reduced) > 1 and len({caps[k] for k in reduced}) > 1:
        for k in reduced:
            floor = min(ceilings[k], max(4096, math.ceil(ceilings[k] * 0.1)))
            if caps[k] >= 65_536:
                caps[k] = max(floor, (caps[k] // 32_768) * 32_768)
    # Native and unreduced static textures cannot be reduced by scene LOD.
    # Bound their combined decoded pixels before retaining any full geometry.
    fixed_pixels = sum(
        stats[k].texture_pixels * repeats[k]
        for k in counts
        if k in rigs or caps[k] == counts[k]
    )
    require(fixed_pixels <= 32_000_000, "Scene texture pixel budget exceeded")
    # Sources that remain exact are known in the preflight. Refuse aggregate
    # resource amplification before retaining multiple decoded models, not just
    # after the assembled native scene is materialized.
    fixed = [k for k in counts if k in rigs or caps[k] == counts[k]]
    visible_vertices = sum(stats[k].vertices * repeats[k] for k in fixed)
    visible_visuals = sum(stats[k].visuals * repeats[k] for k in fixed)
    decoded_vertices = sum(stats[k].decoded_vertices for k in fixed)
    decoded_visuals = sum(stats[k].decoded_visuals for k in fixed)
    decoded_bytes = sum(stats[k].attribute_bytes * repeats[k] for k in fixed)

    def check_geometry_budget():
        require(max(visible_vertices, decoded_vertices) <= SCENE_VERTEX_LIMIT
                and max(visible_visuals, decoded_visuals) <= SCENE_VISUAL_LIMIT
                and decoded_bytes <= 256 * 1024**2,
                "Scene vertex or visual budget exceeded")

    check_geometry_budget()
    assets = {}
    visible_pixels = fixed_pixels
    for asset, raw in payloads.items():
        if asset in rigs:
            assets[asset] = raw
        elif asset in lods:
            assets[asset], _ = display_lod.restore(raw, lods[asset], stats[asset])
        elif caps[asset] < counts[asset]:
            assets[asset] = proxy_model(raw, keys[asset], stats[asset], caps[asset], scope)
            visible_pixels += assets[asset].metadata["glb_texture_pixels"] * repeats[asset]
            require(visible_pixels <= 32_000_000, "Scene texture pixel budget exceeded")
            v, g, dv, dg, memory = scene_geometry_stats(assets[asset])
            visible_vertices += v * repeats[asset]
            visible_visuals += g * repeats[asset]
            decoded_vertices += dv
            decoded_visuals += dg
            decoded_bytes += memory * repeats[asset]
            check_geometry_budget()
        else:
            assets[asset] = read(raw)
    parts = assemble(nodes, assets, face_limit=target)
    actual = sum(count(model) for _, model in parts)
    require(actual <= target, "Display triangle budget exceeded")
    # Independent original bounds: native geometry exact at the current
    # articulation, static uses pre-decimation projected corners with the
    # requested scale and resolved placement. This prevents camera shifts caused
    # by approximate bounds and provides an authoritative scene AABB summary.
    world = []
    for node, model in parts:
        if node["rig"]:
            local = corners(model)
        else:
            local = stats[node["asset"]].corners * np.asarray(node.get("scale", [1, 1, 1]))
        world.append(tm.transform_points(local, node["world"]))
    points = np.concatenate(world)
    bounds = np.array([points.min(axis=0), points.max(axis=0)])
    require(np.isfinite(bounds).all(), "Invalid original scene dimensions")
    scene = posed(parts, share_geometry=True)
    scene.metadata["authoritative_bounds"] = bounds
    return (
        parts,
        scene,
        {
            "approximate": actual < original,
            "originalTriangles": original,
            "renderedTriangles": actual,
            "dimensionsMm": ((bounds[1] - bounds[0]) * 1000).round(4).tolist(),
        },
    )
