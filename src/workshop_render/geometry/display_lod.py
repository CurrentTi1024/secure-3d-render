"""Private, revision-bound display LODs; never an authoritative model.

Canonical metres/Y-up floor-centre coordinates are retained. Each reduction
is independently derived from the source, not another LOD.
"""
import base64
import hashlib
import math
import re
import struct

import numpy as np

from ..errors import InvalidInput
from ..protocol import MAX_SCENE_INSTANCES
from ..strict_json import strict_loads
from .glb import DISPLAY_SOURCE_FACE_LIMIT, binary, inspect_glb, read, read_visual_mesh, require
from .preview_compat import _pack, _parse, prepare_render_glb

ALGORITHM_VERSION = "workbench-static-lod-v1"
TARGETS = (100_000, 250_000)
MAX_LOD_BYTES = 24 * 1024**2
MAX_CORNERS = 8_000
MARKER = "workbenchDisplayLod"
REBUILD_REQUIRED = "Display LOD rebuild required"
BAD_LOD = "Invalid display LOD metadata"
FORBIDDEN = "Display proxy cannot be used for pick, measurement or export"
SHA = re.compile(r"[0-9a-f]{64}\Z")
SOURCE_FIELDS = {
    "sourceSha256", "algorithmVersion", "sourceFaces", "sourceBoundsM",
    "sourceAnchorM", "sourceDimensionsMm", "sourceCornersM",
}
DESCRIPTOR_FIELDS = SOURCE_FIELDS | {"proxyFaces", "proxySha256"}


def hex_sha(value):
    return type(value) is str and SHA.fullmatch(value) is not None


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def marker(raw):
    """Inspect reserved metadata before any normalization can discard extras."""
    if not isinstance(raw, bytes) or not raw.startswith(b"glTF") or len(raw) < 20:
        return None
    size = struct.unpack_from("<I", raw, 12)[0]
    if not 0 < size <= 4 * 1024**2 or size + 20 > len(raw):
        return None  # ordinary format validator owns invalid framing
    header = raw[20:20 + size]
    if b'"workbenchDisplayLod"' not in header and b"\\u" not in header:
        return None
    doc = strict_loads(header)
    asset = doc.get("asset", {}) if isinstance(doc, dict) else {}
    extras = asset.get("extras", {}) if isinstance(asset, dict) else {}
    # Presence, even null, is reserved. Distinguish absent vs invalid.
    if isinstance(extras, dict) and MARKER in extras:
        return extras[MARKER] if isinstance(extras[MARKER], dict) else {}
    return None


def authoritative(raw):
    require(marker(raw) is None, FORBIDDEN)


def _vec(value, size):
    require(isinstance(value, list) and len(value) == size and all(
        type(v) in (float, int) and math.isfinite(v) for v in value
    ), BAD_LOD)
    return np.asarray(value, dtype=float)


def validate_descriptor(desc):
    require(type(desc) is dict and set(desc) == DESCRIPTOR_FIELDS, BAD_LOD)
    require(hex_sha(desc["sourceSha256"]) and hex_sha(desc["proxySha256"])
            and desc["sourceSha256"] != desc["proxySha256"]
            and desc["algorithmVersion"] == ALGORITHM_VERSION, BAD_LOD)
    source, proxy = desc["sourceFaces"], desc["proxyFaces"]
    require(type(source) is int and TARGETS[0] < source <= DISPLAY_SOURCE_FACE_LIMIT
            and type(proxy) is int and 0 < proxy < source and proxy <= TARGETS[-1], BAD_LOD)
    bounds = desc["sourceBoundsM"]
    require(type(bounds) is list and len(bounds) == 2, BAD_LOD)
    lo, hi = (_vec(v, 3) for v in bounds)
    dim = _vec(desc["sourceDimensionsMm"], 3)
    _vec(desc["sourceAnchorM"], 3)
    require(np.all(hi > lo) and np.allclose(dim, (hi - lo) * 1000, rtol=0, atol=.0001),
            BAD_LOD)
    points = desc["sourceCornersM"]
    require(type(points) is list and 8 <= len(points) <= MAX_CORNERS and len(points) % 8 == 0,
            BAD_LOD)
    points = np.asarray([_vec(p, 3) for p in points])
    require(np.allclose(points.min(axis=0), lo, rtol=0, atol=1e-8)
            and np.allclose(points.max(axis=0), hi, rtol=0, atol=1e-8), BAD_LOD)
    return points


def validate_build_options(opts):
    require(type(opts) is dict and set(opts) == {"sourceSha256"}
            and hex_sha(opts["sourceSha256"]), BAD_LOD)


def validate_scene_options(opts):
    lods = opts.get("displayLods", {})
    require(type(lods) is dict and len(lods) <= MAX_SCENE_INSTANCES, BAD_LOD)
    if lods:
        require(opts.get("interactionProxy") is True and not opts.get("points"), FORBIDDEN)
        aliases = {node["asset"] for node in opts["nodes"]}
        require(set(lods) <= aliases and not set(lods).intersection(opts.get("rigs", [])), BAD_LOD)
        for desc in lods.values():
            validate_descriptor(desc)


def preflight(raw, desc):
    """Verify bytes/provenance and decoded allocation envelope before native load."""
    from .scene_budget import Stats

    points = validate_descriptor(desc)
    require(0 < len(raw) <= MAX_LOD_BYTES and digest(raw) == desc["proxySha256"], BAD_LOD)
    expected_marker = {k: desc[k] for k in DESCRIPTOR_FIELDS - {"proxySha256"}}
    require(marker(raw) == expected_marker, BAD_LOD)
    budget = inspect_glb(raw, max_faces=TARGETS[-1], return_budget=True)
    require(budget.faces == desc["proxyFaces"], BAD_LOD)
    return Stats(budget.faces, points, budget.pixels, budget.vertices, budget.visuals,
                 budget.decoded_vertices, budget.decoded_visuals, budget.attribute_bytes)


def restore(raw, desc, stats=None):
    """After aggregate budget checking, restore without recentering the LOD."""
    from .proxy import count
    from .scene_budget import Stats, _valid_proxy_bounds, scene_geometry_stats

    if stats is None:
        stats = preflight(raw, desc)
    model, pixels = read_visual_mesh(raw, max_texture_pixels=32_000_000)
    model.metadata["glb_texture_pixels"] = pixels
    require(count(model) == desc["proxyFaces"], BAD_LOD)
    _valid_proxy_bounds(model, Stats(desc["sourceFaces"], stats.corners))
    vertices, visuals, dv, dg, memory = scene_geometry_stats(model)
    # Native arrays are validated by the GLB reader and assembly admission.
    # Returned metrics reflect actual geometry, not a client-provided estimate.
    return model, Stats(desc["proxyFaces"], stats.corners, pixels, vertices, visuals, dv, dg, memory)


def build(raw, opts):
    """Build a single soft-target LOD, or leave the original untouched."""
    from .proxy import count
    from .scene_budget import Stats, corners

    validate_build_options(opts)
    authoritative(raw)
    source_sha = digest(raw)
    require(source_sha == opts["sourceSha256"], "Source digest mismatch")
    compatible = prepare_render_glb(raw)
    source = read(compatible, max_faces=DISPLAY_SOURCE_FACE_LIMIT)
    original = count(source)
    points = corners(source)
    lo, hi = points.min(axis=0), points.max(axis=0)
    metadata = {
        "sourceSha256": source_sha,
        "algorithmVersion": ALGORITHM_VERSION,
        "sourceFaces": original,
        "sourceBoundsM": [lo.tolist(), hi.tolist()],
        "sourceAnchorM": source.metadata["glb_base_origin"],
        "sourceDimensionsMm": ((hi - lo) * 1000).round(4).tolist(),
        "sourceCornersM": points.tolist(),
    }
    del source
    if original <= TARGETS[0]:
        return {**metadata, "status": "not_needed", "lod": None}
    stats = Stats(original, points)
    for cap in TARGETS:
        if cap >= original:
            continue
        try:
            # Candidate construction has its own scope. If a quality failure
            # occurs, release its decoded arrays before the next source decode.
            return _build_candidate(compatible, metadata, stats, cap)
        except InvalidInput:
            continue
    return {**metadata, "status": "unavailable", "lod": None}


def _build_candidate(compatible, metadata, stats, cap):
    from .proxy import count
    from .scene_budget import _valid_proxy_bounds, simplify_model

    result = simplify_model(read(compatible, max_faces=DISPLAY_SOURCE_FACE_LIMIT), cap)
    faces = count(result)
    require(0 < faces <= cap < metadata["sourceFaces"], BAD_LOD)
    _valid_proxy_bounds(result, stats)
    encoded = binary(result)
    del result
    doc, bin_chunk = _parse(encoded)
    doc["asset"].setdefault("extras", {})[MARKER] = {**metadata, "proxyFaces": faces}
    encoded = _pack(doc, bin_chunk)
    require(len(encoded) <= MAX_LOD_BYTES, BAD_LOD)
    proxy_sha = digest(encoded)
    # Verify complete roundtrip with the exact same restore path used
    # at render time, never trust just the reduction engine's counts.
    restored, _ = restore(encoded, {**metadata, "proxyFaces": faces, "proxySha256": proxy_sha})
    del restored
    return {
        **metadata, "status": "ready",
        "lod": {"faces": faces, "sha256": proxy_sha, "bytes": len(encoded),
                "base64": base64.b64encode(encoded).decode("ascii")},
    }
