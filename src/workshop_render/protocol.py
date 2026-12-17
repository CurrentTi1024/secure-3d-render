"""Validation for the private rendering protocol, independent of VTK."""
from math import isfinite

from .geometry.glb import require


def number(value, lower, upper):
    return type(value) in (int, float) and lower <= value <= upper and isfinite(value)


def vector(value, size, lower, upper):
    return (
        isinstance(value, list)
        and len(value) == size
        and all(number(item, lower, upper) for item in value)
    )


def identifier(value):
    return isinstance(value, str) and 0 < len(value) <= 64


def validate_options(opts, action, views):
    require(isinstance(opts, dict), "options must be an object")
    if action == "resize":
        require(vector(opts.get("dimensions"), 3, .01, 100_000), "Invalid dimensions")
        return
    if action == "inspect":
        return
    rigs = opts.get("rigs", [])
    require(
        isinstance(rigs, list) and len(rigs) <= 24 and all(identifier(x) for x in rigs)
        and len(set(rigs)) == len(rigs),
        "Invalid rig references",
    )
    nodes = opts.get("nodes")
    require(isinstance(nodes, list) and 0 < len(nodes) <= 24, "Invalid scene node count")
    ids = set()
    for node in nodes:
        require(isinstance(node, dict), "Invalid node")
        key = node.get("id")
        require(identifier(key) and key not in ids, "Invalid or duplicate instance ID")
        ids.add(key)
        require(identifier(node.get("asset")), "Invalid asset reference")
        require(vector(node.get("position"), 3, -100_000, 100_000), "Invalid position")
        require(vector(node.get("rotation"), 3, -360_000, 360_000), "Invalid rotation")
        if "scale" in node:
            require(vector(node["scale"], 3, .000001, 100_000), "Invalid scale")
        parent, link = node.get("parentId"), node.get("linkId")
        require(
            (parent in (None, "") and link in (None, ""))
            or (identifier(parent) and identifier(link)),
            "Invalid parent or link",
        )
        if "joints" in node:
            values = node["joints"]
            require(isinstance(values, dict) and len(values) <= 256, "Invalid joint values")
            require(all(identifier(k) and number(v, -1e6, 1e6) for k, v in values.items()),
                    "Invalid joint values")
    if action != "frame":
        return
    view = opts.get("view")
    require(isinstance(view, str) and (view in views or view == "orbit"), "Invalid view")
    if view == "orbit":
        require(number(opts.get("azimuth"), -360_000, 360_000), "Invalid azimuth")
        require(number(opts.get("elevation"), -89.99, 89.99), "Invalid elevation")
    points = opts.get("points", [])
    require(
        isinstance(points, list) and len(points) <= 2
        and all(vector(x, 2, 0, 1) for x in points),
        "Invalid pick coordinates",
    )
    if "selected" in opts:
        selected = opts["selected"]
        require(selected == "" or identifier(selected) and selected in ids, "Invalid selection")
    span = opts.get("span", 0)
    require(
        (type(span) in (int, float) and span == 0) or number(span, .01, 10_000_000),
        "Invalid viewport span",
    )
    if span or "center" in opts:
        require(vector(opts.get("center"), 3, -1e7, 1e7), "Invalid viewport centre")
