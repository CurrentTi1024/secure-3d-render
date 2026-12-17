"""Resolve all instances in metres before rasterization or export."""

import numpy as np
import trimesh as tm

from . import urdf
from .glb import require


def assemble(nodes, assets):
    remaining = {n["id"]: n for n in nodes}
    require(len(remaining) == len(nodes))
    resolved = {}
    parts = []
    faces = 0
    while remaining:
        ready = [
            n for n in remaining.values() if not n.get("parentId") or n["parentId"] in resolved
        ]
        require(ready)
        for node in ready:
            source = assets[node["asset"]]
            scale = np.asarray(node.get("scale", [1, 1, 1]), dtype=float)
            require(scale.shape == (3,) and np.isfinite(scale).all() and min(scale) > 0)
            links = {}
            if isinstance(source, bytes):
                model, links, _ = urdf.articulate(source, node.get("joints"), scale)
            else:
                require(not node.get("joints"))
                model = source
                if np.any(scale != 1):
                    model = source.copy()
                    model.apply_transform(np.diag([*scale, 1]))
            faces += sum(
                len(model.geometry[model.graph[g][1]].faces) for g in model.graph.nodes_geometry
            )
            require(faces <= 1_500_000)
            world = tm.transformations.euler_matrix(*np.radians(node["rotation"]))
            world[:3, 3] = np.array(node["position"]) / 1000
            basis = np.eye(3)
            if node.get("parentId"):
                parent, mounts = resolved[node["parentId"]]
                require(node.get("linkId") in mounts)
                mount = parent @ mounts[node["linkId"]]
                basis = mount[:3, :3]
                world = mount @ world
            else:
                require(not node.get("linkId"))
            resolved[node["id"]] = world, links
            parts.append(({**node, "world": world, "basis": basis, "rig": bool(links)}, model))
            del remaining[node["id"]]
    return parts
