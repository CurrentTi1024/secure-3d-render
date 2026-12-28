"""Validate, resolve and render private scene assets on the pinned worker."""

import time
from collections import Counter

import numpy as np
from fastapi import Response

from . import renderer
from .errors import decode_input
from .geometry import urdf
from .geometry.assembly import (
    SCENE_FACE_LIMIT,
    SCENE_VERTEX_LIMIT,
    SCENE_VISUAL_LIMIT,
    assemble,
)
from .geometry.glb import binary, inspect_glb, posed, read, require, resized
from .geometry.preview_compat import GLB_COMPAT_BUDGET, prepare_render_glb
from .geometry.proxy import optional_proxy
from .geometry.scene_budget import display_scene
from .protocol import PREVIEW_ACTIONS, validate_options
from .samples import fixture


def compute(action, opts, payloads):
    """Runs only on the worker's pinned compute thread."""
    if action == "demo":
        require(opts.get("name") in ("chamber", "arm", "block"))
        return Response(fixture(opts["name"]), media_type="model/gltf-binary")
    if action in {"rig", "urdf"}:
        upload = payloads["file"]
        if action == "rig":
            _, links, sliders = urdf.articulate(upload)
            return {"links": list(links), "controls": sliders}
        return Response(urdf.convert(upload), media_type="model/gltf-binary")
    validate_options(opts, action, renderer.ANGLES)
    rigs = set(opts.get("rigs", []))
    require(not rigs.difference(payloads), "Missing rig upload")
    if action in {"inspect", "resize"}:
        require(len(payloads) == 1 and not rigs, "Expected a static asset")
    proxy_request = opts.get("interactionProxy") is True
    # Import/seven views and ordinary canvas frames accept canonical preview
    # representations of standard extended GLBs. Original object bytes stay
    # untouched in Workbench storage; exact geometry mutation/export remains
    # governed by its separate authored-format contract.
    if action in PREVIEW_ACTIONS or action in {"frame", "inspect"}:
        deadline = time.monotonic() + 35
        compatible = {}
        decoded_size = 0
        for key, raw in payloads.items():
            result = raw if key in rigs else prepare_render_glb(raw, opts.get("cacheScope"), deadline=deadline)
            decoded_size += len(result)
            require(decoded_size <= 64*1024**2, GLB_COMPAT_BUDGET)
            compatible[key] = result
        payloads = compatible
    if proxy_request and action != "inspect":
        require(
            (action in PREVIEW_ACTIONS or action == "frame") and not opts.get("points"),
            "Display proxy cannot be used for pick, measurement or export",
        )
        parts, scene, report = display_scene(opts["nodes"], payloads, rigs, opts)
    else:
        # Refuse large exact static requests before materializing every source.
        # Native archive totals remain independently checked by assemble().
        repeats = Counter(n["asset"] for n in opts.get("nodes", []))
        pixels_by_asset = {}
        visible_faces = visible_pixels = visible_vertices = visible_visuals = 0
        decoded_vertices = decoded_visuals = decoded_bytes = 0
        for key, data in payloads.items():
            if key in rigs:
                continue
            with decode_input():
                budget = inspect_glb(data, return_budget=True)
            pixels_by_asset[key] = budget.pixels
            occurrences = repeats.get(key, 1)
            visible_faces += budget.faces * occurrences
            visible_pixels += budget.pixels * occurrences
            visible_vertices += budget.vertices * occurrences
            visible_visuals += budget.visuals * occurrences
            decoded_vertices += budget.decoded_vertices
            decoded_visuals += budget.decoded_visuals
            decoded_bytes += budget.attribute_bytes * occurrences
            require(visible_faces <= SCENE_FACE_LIMIT, "Scene triangle budget exceeded")
            require(visible_pixels <= 32_000_000, "Scene texture pixel budget exceeded")
            require(max(visible_vertices, decoded_vertices) <= SCENE_VERTEX_LIMIT
                    and max(visible_visuals, decoded_visuals) <= SCENE_VISUAL_LIMIT
                    and decoded_bytes <= 256 * 1024**2,
                    "Scene vertex or visual budget exceeded")
        assets = {
            key: data if key in rigs else read(data, _validated_pixels=pixels_by_asset[key])
            for key, data in payloads.items()
        }
        report = None
    if action == "inspect":
        require(len(assets) == 1 and not rigs, "Expected a static asset")
        asset, model = next(iter(assets.items()))
        info = {"dimensions": (model.extents * 1000).round(4).tolist()}
        if opts.get("interactionProxy") is True:
            info.update(optional_proxy(model, len(payloads[asset])))
        return info
    if action == "resize":
        require(len(assets) == 1 and not rigs, "Expected a static asset")
        return Response(
            resized(next(iter(assets.values())), opts["dimensions"]),
            media_type="model/gltf-binary",
        )
    if report is None:
        parts = assemble(opts["nodes"], assets)
        scene = posed(parts, share_geometry=True)
    require(np.isfinite(scene.bounds).all())
    if action == "export":
        return Response(binary(scene), media_type="model/gltf-binary")
    if action in PREVIEW_ACTIONS:
        response = {"views": renderer.render_preview_set(
            scene, include_iso=action == "preview-views", catalog_quality=opts.get("catalogQuality", False),
        )}
        if report is not None:
            response.update(report)
        return response
    result = renderer.render(scene, opts)
    if report is not None:
        result.update({k: v for k, v in report.items() if k != "dimensionsMm"})
    elif not opts.get("points"):
        # Exact zero-point frames expose counts from rendered original instances,
        # never inferred from a proxy or post-decimation source.
        original = sum(len(model.geometry[model.graph[g][1]].faces)
                       for _, model in parts for g in model.graph.nodes_geometry)
        result.update(approximate=False, originalTriangles=original,
                      renderedTriangles=original)
    for node, _ in parts:
        if node.get("parentId") and node["id"] == result.get("selected"):
            for axis in ("right", "up"):
                result["local" + axis.title()] = (node["basis"].T @ result[axis]).tolist()
    return result
