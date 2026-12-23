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
from . import native_lod, urdf
from .assembly import assemble
from .glb import (
    DISPLAY_SOURCE_FACE_LIMIT,
    EXACT_FACE_LIMIT,
    binary,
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
    native_parts: tuple = ()


def clear_cache():
    global _proxy_bytes
    _proxy_cache.clear()
    _stats_cache.clear()
    _proxy_bytes = 0
    native_lod.clear_cache()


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
        scene = read(raw, max_faces=DISPLAY_SOURCE_FACE_LIMIT)
        return Stats(count(scene), corners(scene), scene.metadata["glb_texture_pixels"])

    return _cached_stats("glb", key, scope, load)


def native_stats(raw, scope=None, *, include_parts=False):
    """Cache only bounded native preflight metadata, never a posed rig or mesh."""

    def load():
        scene, _, _ = urdf.articulate(raw)
        return Stats(
            count(scene), corners(scene), scene.metadata.get("urdf_glb_texture_pixels", 0),
            native_lod.specs(scene) if include_parts else (),
        )

    return _cached_stats("urdf-parts" if include_parts else "urdf", source_key(raw), scope, load)


def geometric_salience(stats, node):
    """Orientation-independent upper bound on projected area (world diagonal²).

    Scale changes affect allocation, but camera orbit, object rotation,
    translation, attachment orientation and zoom cannot invalidate the proxy.
    """
    span = np.ptp(stats.corners, axis=0) * np.asarray(node.get("scale", [1, 1, 1]))
    return float(max(1e-12, np.dot(span, span)))


def _source_floor(count, protected):
    return count if protected or count <= 4096 else min(count, max(4096, math.ceil(count * 0.1)))


def allocate(counts, repeats, areas, protected, target, *, native_floors=None):
    """One per-source cap; every visible occurrence consumes that cap.

    Keep native and small sources exact unless explicit native floors are supplied.
    Protect at least 10% of each larger
    static model, then water-fill the remaining visible budget according to
    sqrt(face count) * sqrt(geometric salience), clamped around the median.
    """
    keys = list(counts)
    floors = {k: _source_floor(counts[k], k in protected) for k in keys}
    if native_floors:
        for k, n in native_floors.items():
            require(k in floors and 0 < n <= counts[k])
            floors[k] = n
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

    Decode each original source independently; native URDF controls always
    exact, with optional scoped last-resort visual LOD. Static candidates are decimated one source at a time
    before building the visible scene. Exact original bounds are computed from
    the original mesh-local corners and the actual resolved world transforms.
    """
    target = DISPLAY_FACE_LIMIT if target is None else target
    original_limit = ORIGINAL_VISIBLE_LIMIT if original_limit is None else original_limit
    scope = validated_scope(opts.get("cacheScope"))
    allow_native = native_lod.enabled()
    repeats = Counter(n["asset"] for n in nodes)
    stats, keys, areas = {}, {}, {}
    original = 0
    for asset, raw in payloads.items():
        if asset in rigs:
            # Counts and rest-pose salience are source-invariant. Final assembly
            # always articulates the original bytes at the requested joint pose.
            stats[asset] = native_stats(raw, scope, include_parts=allow_native)
        else:
            keys[asset] = source_key(raw)
            stats[asset] = static_stats(raw, keys[asset], scope)
        original += stats[asset].triangles * repeats[asset]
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
    budget = min(target, original)
    exact_native_floor = sum(
        _source_floor(ceilings[k], k in rigs) * repeats[k] for k in counts
    )
    # Preserve legacy exact native visuals whenever static reduction alone
    # can meet the display budget. Native LOD is only a last-resort option.
    native_floors = {
        k: sum(p.floor for p in stats[k].native_parts) for k in rigs
    } if allow_native and exact_native_floor > budget else {}
    caps = allocate(ceilings, repeats, areas, set(rigs), budget, native_floors=native_floors)
    # Coarse 32k bins stabilize cache keys for unequal multi-source budgets.
    # Never round exact/native sources, a sole reduced source, or below floor.
    reduced = [k for k in caps if caps[k] < counts[k]]
    if len(reduced) > 1 and len({caps[k] for k in reduced}) > 1:
        for k in reduced:
            if k in rigs:
                continue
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
    assets = {}
    visible_pixels = fixed_pixels
    for asset, raw in payloads.items():
        if asset in rigs:
            assets[asset] = raw
        elif caps[asset] < counts[asset]:
            assets[asset] = proxy_model(raw, keys[asset], stats[asset], caps[asset], scope)
            visible_pixels += assets[asset].metadata["glb_texture_pixels"] * repeats[asset]
            require(visible_pixels <= 32_000_000, "Scene texture pixel budget exceeded")
        else:
            assets[asset] = read(raw)
    native_display = {
        asset: native_lod.VisualReducer(
            source_key(payloads[asset]), stats[asset].native_parts, caps[asset], scope,
        )
        for asset in rigs if caps[asset] < counts[asset]
    }
    parts = assemble(nodes, assets, face_limit=target, native_display=native_display)
    actual = sum(count(model) for _, model in parts)
    require(actual <= target, "Display triangle budget exceeded")
    # Independent original bounds: native geometry exact at the current
    # articulation, static uses pre-decimation projected corners with the
    # requested scale and resolved placement. This prevents camera shifts caused
    # by approximate bounds and provides an authoritative scene AABB summary.
    world = []
    for node, model in parts:
        if node["rig"]:
            local = model.metadata.get("urdf_original_corners")
            if local is None:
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
