"""Validate instance transforms and render assembled scenes."""

import numpy as np
from fastapi import Response

from . import renderer
from .geometry.assembly import assemble
from .geometry.glb import binary, posed, require


def render_scene(action: str, opts: dict, assets: dict):
    nodes = opts["nodes"]
    require(0 < len(nodes) <= 24 and len({n["id"] for n in nodes}) == len(nodes))
    for n in nodes:
        require(isinstance(n["id"], str) and 0 < len(n["id"]) <= 64)
        for key in ("position", "rotation"):
            vec = np.asarray(n[key])
            require(vec.shape == (3,) and vec.dtype.kind in "iuf" and np.isfinite(vec).all())
    parts = assemble(nodes, assets)
    require(
        sum(
            sum(len(s.geometry[s.graph[g][1]].faces) for g in s.graph.nodes_geometry)
            for _, s in parts
        )
        <= 1_500_000
    )
    scene = posed(parts)
    require(np.isfinite(scene.bounds).all())
    if action == "export":
        return Response(binary(scene), media_type="model/gltf-binary")
    require(action == "frame")
    result = renderer.render(scene, opts)
    for node, _ in parts:
        if node.get("parentId") and node["id"] == result.get("selected"):
            for axis in ("right", "up"):
                result["local" + axis.title()] = (node["basis"].T @ result[axis]).tolist()
    return result
