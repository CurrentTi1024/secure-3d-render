"""Validate, resolve and render private scene assets on the pinned worker."""

import numpy as np
from fastapi import Response

from . import renderer
from .geometry import urdf
from .geometry.assembly import assemble
from .geometry.glb import binary, posed, read, require, resized
from .geometry.proxy import optional_proxy
from .protocol import validate_options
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
    assets = {key: data if key in rigs else read(data) for key, data in payloads.items()}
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
    parts = assemble(opts["nodes"], assets)
    scene = posed(parts)
    require(np.isfinite(scene.bounds).all())
    if action == "export":
        return Response(binary(scene), media_type="model/gltf-binary")
    if action == "preview-six":
        return {"views": renderer.render_preview_set(scene)}
    result = renderer.render(scene, opts)
    for node, _ in parts:
        if node.get("parentId") and node["id"] == result.get("selected"):
            for axis in ("right", "up"):
                result["local" + axis.title()] = (node["basis"].T @ result[axis]).tolist()
    return result
