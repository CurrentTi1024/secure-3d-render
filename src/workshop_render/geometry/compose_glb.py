"""Compose compatible core GLBs without reserializing mesh/material attributes.

The source documents have already passed the native static compatibility and
geometry/resource checks. We retain their binary accessors, all core material
maps, UV sets, tangents and local graph nodes; only file-local indices and the
instance transform are changed. A shared source is copied into the output once.
"""
from copy import deepcopy

import numpy as np

from .glb import MAX_BYTES, inspect_glb, require
from .preview_compat import MAX_GLTF_TABLE_ENTRIES, _pack, _parse

_TABLES = ("bufferViews", "accessors", "samplers", "images", "textures", "materials", "meshes")
_MATERIAL_MAPS = ("normalTexture", "occlusionTexture", "emissiveTexture")
_PBR_MAPS = ("baseColorTexture", "metallicRoughnessTexture")


def _matrix(value):
    matrix = np.asarray(value, dtype=float)
    require(matrix.shape == (4, 4) and np.isfinite(matrix).all()
            and np.allclose(matrix[3], [0, 0, 0, 1]), "Invalid render transform")
    return matrix.T.ravel().tolist()


def compose_instances(instances):
    """Join validated core GLBs, each with its world affine transform.

    Input is iterable of (unique source key, bytes, transform, node name).
    Every output graph contains only active scene nodes. No external resources,
    animated or compressed payload references pass this core output boundary.
    """
    result = {"asset": {"version": "2.0", "generator": "Workbench exact assembly"},
              "scene": 0, "scenes": [{"nodes": []}], "nodes": []}
    result.update({name: [] for name in _TABLES})
    binary = bytearray()
    known = {}

    def register(data):
        doc, source = _parse(data)
        # The caller already validated input. Only core canonical assets can
        # be composed by index offsets, not opaque extension reference graphs.
        require(not doc.get("extensionsUsed") and not doc.get("extensionsRequired"))
        offsets = {name: len(result[name]) for name in _TABLES}
        # Exported sources must pass the same input table budget on re-import.
        # Guard accumulated allocations before copying a source's tables.
        for table in ("bufferViews", "accessors"):
            require(offsets[table] + len(doc.get(table, [])) <= MAX_GLTF_TABLE_ENTRIES,
                    "Scene vertex or visual budget exceeded")
        base = len(binary)
        length = doc["buffers"][0]["byteLength"]
        require(type(length) is int and 0 < length <= len(source) <= length+3)
        require(base+len(source) <= MAX_BYTES, "Derived GLB exceeds 32 MiB limit")
        binary.extend(source)
        binary.extend(b"\0"*(-len(binary)%4))
        for name in _TABLES:
            for original in doc.get(name, []):
                item = deepcopy(original)
                if name == "bufferViews":
                    item["byteOffset"] = base + item.get("byteOffset", 0)
                elif name == "accessors":
                    item["bufferView"] += offsets["bufferViews"]
                elif name == "images":
                    item["bufferView"] += offsets["bufferViews"]
                elif name == "textures":
                    item["source"] += offsets["images"]
                    if "sampler" in item:
                        item["sampler"] += offsets["samplers"]
                elif name == "materials":
                    for container, keys in ((item, _MATERIAL_MAPS),
                                            (item.get("pbrMetallicRoughness", {}), _PBR_MAPS)):
                        for key in keys:
                            if key in container:
                                container[key]["index"] += offsets["textures"]
                elif name == "meshes":
                    for primitive in item["primitives"]:
                        for semantic in primitive["attributes"]:
                            primitive["attributes"][semantic] += offsets["accessors"]
                        if "indices" in primitive:
                            primitive["indices"] += offsets["accessors"]
                        if "material" in primitive:
                            primitive["material"] += offsets["materials"]
                result[name].append(item)
        return doc, offsets["meshes"]

    for key, data, transform, name in instances:
        if key not in known:
            known[key] = register(data)
        doc, mesh_offset = known[key]
        nodes = doc["nodes"]
        roots = doc["scenes"][doc.get("scene", 0)]["nodes"]
        wrapper = len(result["nodes"])
        result["scenes"][0]["nodes"].append(wrapper)
        result["nodes"].append({"matrix": _matrix(transform), "name": name, "children": []})
        mapping = {}
        stack = list(reversed(roots))
        while stack:
            index = stack.pop()
            require(index not in mapping and 0 <= index < len(nodes))
            mapping[index] = len(result["nodes"])
            original = nodes[index]
            item = deepcopy(original)
            if "mesh" in item:
                item["mesh"] += mesh_offset
            item.pop("camera", None)
            result["nodes"].append(item)
            stack.extend(reversed(original.get("children", [])))
            require(len(result["nodes"]) <= 1000, "Scene vertex or visual budget exceeded")
        for source_index, out_index in mapping.items():
            item = result["nodes"][out_index]
            if "children" in item:
                item["children"] = [mapping[c] for c in nodes[source_index]["children"]]
        result["nodes"][wrapper]["children"] = [mapping[root] for root in roots]
    require(result["nodes"] and binary)
    result["buffers"] = [{"byteLength": len(binary)}]
    for name in ("samplers", "images", "textures", "materials"):
        if not result[name]:
            result.pop(name)
    raw = _pack(result, bytes(binary))
    inspect_glb(raw)
    return raw
