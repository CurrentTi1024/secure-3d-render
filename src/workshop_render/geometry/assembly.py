"""Resolve all instances in metres before rasterization or export."""

import numpy as np
import trimesh as tm

from . import urdf
from .glb import require

SCENE_FACE_LIMIT = 1_500_000
SCENE_VERTEX_LIMIT = 4_500_000
SCENE_VISUAL_LIMIT = 2048


def assemble(nodes, assets, *, face_limit=None):
    face_limit = SCENE_FACE_LIMIT if face_limit is None else face_limit
    remaining = {n["id"]: n for n in nodes}
    require(len(remaining) == len(nodes))
    resolved = {}
    local_models = {}
    parts = []
    faces = embedded_pixels = vertices = visuals = 0
    while remaining:
        ready = [
            n for n in remaining.values() if not n.get("parentId") or n["parentId"] in resolved
        ]
        require(ready)
        for node in ready:
            require(node["asset"] in assets, "Missing asset upload")
            source = assets[node["asset"]]
            scale = np.asarray(node.get("scale", [1, 1, 1]), dtype=float)
            require(scale.shape == (3,) and np.isfinite(scale).all() and min(scale) > 0)
            joints = node.get("joints") or {}
            key = (node["asset"], tuple(scale), tuple(sorted(joints.items())))
            if key not in local_models:
                links = {}
                if isinstance(source, bytes):
                    model, links, _ = urdf.articulate(source, joints, scale)
                else:
                    require(not joints)
                    model = source
                    if np.any(scale != 1):
                        model = source.copy()
                        model.apply_transform(np.diag([*scale, 1]))
                num_faces = sum(
                    len(model.geometry[model.graph[g][1]].faces)
                    for g in model.graph.nodes_geometry
                )
                local_models[key] = (model, links, num_faces)
            model, links, num_faces = local_models[key]
            # Reusing a model never exempts its instances from the visible face budget.
            faces += num_faces
            require(faces <= face_limit, "Scene triangle budget exceeded")
            vertices += sum(len(model.geometry[model.graph[g][1]].vertices)
                            for g in model.graph.nodes_geometry)
            visuals += len(model.graph.nodes_geometry)
            require(vertices <= SCENE_VERTEX_LIMIT and visuals <= SCENE_VISUAL_LIMIT,
                    "Scene vertex or visual budget exceeded")
            embedded_pixels += model.metadata.get(
                "urdf_glb_texture_pixels" if links else "glb_texture_pixels", 0
            )
            require(embedded_pixels <= 32_000_000, "Scene texture pixel budget exceeded")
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
