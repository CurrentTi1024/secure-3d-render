"""Validate, resolve and render private scene assets on the pinned worker."""

import time
from collections import Counter

import numpy as np
from fastapi import Response
from trimesh.transformations import euler_from_matrix

from . import renderer
from .errors import decode_input
from .geometry import display_lod, urdf
from .geometry.assembly import (
    SCENE_FACE_LIMIT,
    SCENE_VERTEX_LIMIT,
    SCENE_VISUAL_LIMIT,
    assemble,
)
from .geometry.compose_glb import compose_instances
from .geometry.glb import (
    DISPLAY_SOURCE_FACE_LIMIT,
    EXACT_FACE_LIMIT,
    binary,
    inspect_glb,
    posed,
    read,
    require,
)
from .geometry.preview_compat import (
    GLB_COMPAT_BUDGET,
    GLB_COMPAT_PRESERVE,
    needs_material_preserving_resize,
    prepare_render_glb,
)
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
    if action == "lod-build":
        require(set(payloads) == {"asset"}, "Expected exactly one GLB file")
        return display_lod.build(payloads["asset"], opts)
    rigs = set(opts.get("rigs", []))
    lods = opts.get("displayLods", {})
    require(set(lods) <= set(payloads), display_lod.BAD_LOD)
    for alias, raw in payloads.items():
        if alias not in lods and alias not in rigs:
            display_lod.authoritative(raw)
    require(not rigs.difference(payloads), "Missing rig upload")
    if action in {"inspect", "resize"}:
        require(len(payloads) == 1 and not rigs, "Expected a static asset")
    proxy_request = opts.get("interactionProxy") is True
    original_payloads = payloads
    # A compatible static GLB must be usable throughout its lifecycle. Decode
    # the same bounded, undecimated triangle representation for import, frame,
    # resizing and assembly export. Derived GLBs carry the core renderable
    # representation; original uploaded object bytes are never rewritten here.
    # Exact routes below still enforce their own (smaller) resource envelope.
    if action in PREVIEW_ACTIONS or action in {"frame", "inspect", "resize", "export"}:
        deadline = time.monotonic() + 35
        compatible = {}
        decoded_size = 0
        for key, raw in payloads.items():
            result = raw if key in rigs or key in lods else prepare_render_glb(
                raw, opts.get("cacheScope"), deadline=deadline,
                preserve_uv=action in {"export", "resize"},
            )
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
        source_limit = (DISPLAY_SOURCE_FACE_LIMIT if action == "inspect" and proxy_request
                        else EXACT_FACE_LIMIT)
        pixels_by_asset = {}
        visible_faces = visible_pixels = visible_vertices = visible_visuals = 0
        decoded_vertices = decoded_visuals = decoded_bytes = 0
        for key, data in payloads.items():
            if key in rigs:
                continue
            with decode_input():
                budget = inspect_glb(data, max_faces=source_limit, return_budget=True)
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
            key: data if key in rigs else read(data, max_faces=source_limit, _validated_pixels=pixels_by_asset[key])
            for key, data in payloads.items()
        }
        report = None
    if action == "inspect":
        require(len(assets) == 1 and not rigs, "Expected a static asset")
        asset, model = next(iter(assets.items()))
        info = {"dimensions": (model.extents * 1000).round(4).tolist()}
        if proxy_request and visible_faces <= EXACT_FACE_LIMIT:
            info.update(optional_proxy(model, len(payloads[asset])))
        return info
    if action == "resize":
        require(len(assets) == 1 and not rigs, "Expected a static asset")
        asset, model = next(iter(assets.items()))
        require(not needs_material_preserving_resize(original_payloads[asset]),GLB_COMPAT_PRESERVE)
        scale = np.asarray(opts["dimensions"]) / 1000 / model.extents
        require(np.isfinite(scale).all() and (scale > 0).all())
        transform = np.diag([*scale, 1])
        transform[:3, 3] = -scale*np.asarray(model.metadata["glb_base_origin"])
        raw = compose_instances([(asset, payloads[asset], transform, "asset")])
        return Response(raw, media_type="model/gltf-binary")
    if report is None:
        parts = assemble(opts["nodes"], assets)
        scene = posed(parts, share_geometry=True)
    require(np.isfinite(scene.bounds).all())
    if action == "export":
        instances = []
        for node, model in parts:
            asset = node["asset"]
            world = node["world"]
            if asset in rigs:
                # Native articulated geometry already includes joint poses and
                # user scale. Its own generated core GLB preserves the rig's
                # current local geometry; the assembly world transform is separate.
                instances.append(((asset, id(model)), binary(model), world, node["id"]))
            else:
                scale = np.asarray(node.get("scale", [1, 1, 1]))
                local = np.diag([*scale, 1])
                local[:3, 3] = -scale*np.asarray(assets[asset].metadata["glb_base_origin"])
                instances.append((asset, payloads[asset], world @ local, node["id"]))
        return Response(compose_instances(instances), media_type="model/gltf-binary")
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
        if node["id"] != result.get("selected"):
            continue
        if not opts.get("points"):
            world = node["world"]
            result["selectedWorldPose"] = {
                "positionMm": (world[:3, 3] * 1000).tolist(),
                "rotationDeg": np.degrees(euler_from_matrix(world)).tolist(),
            }
        if node.get("parentId"):
            for axis in ("right", "up"):
                result["local" + axis.title()] = (node["basis"].T @ result[axis]).tolist()
    return result
