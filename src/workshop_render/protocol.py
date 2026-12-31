"""Validation for the private rendering protocol, independent of VTK."""
import re
from math import isfinite
from uuid import UUID

from .geometry.glb import require
from .geometry.urdf import MAX_NATIVE_NAME_LENGTH

PREVIEW_ACTIONS = frozenset({"preview-six", "preview-views"})
# Coordinated Fab feature candidate; all other native/transport budgets unchanged.
MAX_SCENE_INSTANCES = 24


def number(value, lower, upper):
    return type(value) in (int, float) and lower <= value <= upper and isfinite(value)


def vector(value, size, lower, upper):
    return (
        isinstance(value, list)
        and len(value) == size
        and all(number(item, lower, upper) for item in value)
    )


def identifier(value):
    return (
        isinstance(value, str) and 0 < len(value) <= MAX_NATIVE_NAME_LENGTH
        and not any(ord(char) < 32 or ord(char) == 127 or 0xD800 <= ord(char) <= 0xDFFF for char in value)
    )


def alias(value):
    return isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,64}", value) is not None


def valid_scope(value):
    if not isinstance(value, str):
        return False
    try:
        parsed = UUID(value)
        return parsed.int != 0 and str(parsed) == value
    except (ValueError, AttributeError):
        return False


def validate_options(opts, action, views):
    require(isinstance(opts, dict), "options must be an object")
    if action == "lod-build":
        from .geometry.display_lod import validate_build_options
        validate_build_options(opts)
        return
    if action == "resize":
        require(set(opts) == {"dimensions"}, "Invalid resize options")
        require(vector(opts.get("dimensions"), 3, .01, 100_000), "Invalid dimensions")
        return
    if action == "inspect":
        require(set(opts) <= {"interactionProxy"}, "Invalid inspect options")
        require(type(opts.get("interactionProxy", False)) is bool, "Invalid proxy option")
        return
    allowed = {"rigs", "nodes"}
    if action in PREVIEW_ACTIONS or action == "frame":
        allowed |= {"interactionProxy", "cacheScope", "displayLods"}
    if action == "frame":
        allowed |= {"viewport", "detailPreview"}
        detail = opts.get("detailPreview", False)
        require(
            type(detail) is bool and (not detail or (
                not opts.get("selected") and not opts.get("points") and opts.get("interactionProxy") is True
            )), "Detail preview requires unselected display-only frame",
        )
        viewport = opts.get("viewport", [1000, 700])
        require(
            isinstance(viewport, list) and len(viewport) == 2
            and all(type(n) is int and 64 <= n <= 1600 for n in viewport)
            and viewport[0] * viewport[1] <= (1_800_000 if detail else 700_000),
            "Invalid frame viewport",
        )
    if action == "preview-views":
        allowed.add("catalogQuality")
        require(type(opts.get("catalogQuality", False)) is bool, "Invalid catalog quality option")
    if action in {"preview-six", "frame"}:
        allowed |= {"view", "azimuth", "elevation", "points", "selected", "span", "center"}
    require(not (action == "export" and opts.get("interactionProxy")), "Display proxy cannot be used for pick, measurement or export")
    require(action in PREVIEW_ACTIONS | {"frame", "export"} and set(opts) <= allowed,
            "Unknown render option")
    if "cacheScope" in opts:
        require(opts.get("interactionProxy") is True and valid_scope(opts["cacheScope"]),
                "Invalid private cache scope")
    require(type(opts.get("interactionProxy", False)) is bool, "Invalid proxy option")
    rigs = opts.get("rigs", [])
    require(
        isinstance(rigs, list) and len(rigs) <= MAX_SCENE_INSTANCES and all(alias(x) for x in rigs)
        and len(set(rigs)) == len(rigs),
        "Invalid rig references",
    )
    nodes = opts.get("nodes")
    require(isinstance(nodes, list) and 0 < len(nodes) <= MAX_SCENE_INSTANCES, "Invalid scene node count")
    require(not opts.get("catalogQuality") or len(nodes) == 1, "Catalog preview requires one model")
    ids = set()
    for node in nodes:
        require(isinstance(node, dict) and set(node) <= {
            "id", "asset", "position", "rotation", "scale", "parentId", "linkId", "joints",
        }, "Invalid node")
        key = node.get("id")
        require(alias(key) and key not in ids, "Invalid or duplicate instance ID")
        ids.add(key)
        require(alias(node.get("asset")), "Invalid asset reference")
        require(vector(node.get("position"), 3, -100_000, 100_000), "Invalid position")
        require(vector(node.get("rotation"), 3, -360_000, 360_000), "Invalid rotation")
        if "scale" in node:
            require(vector(node["scale"], 3, .000001, 100_000), "Invalid scale")
        parent, link = node.get("parentId"), node.get("linkId")
        require(
            (parent in (None, "") and link in (None, ""))
            or (alias(parent) and identifier(link)),
            "Invalid parent or link",
        )
        if "joints" in node:
            values = node["joints"]
            require(isinstance(values, dict) and len(values) <= 256, "Invalid joint values")
            require(all(identifier(k) and number(v, -1e6, 1e6) for k, v in values.items()),
                    "Invalid joint values")
    require(set(rigs) <= {node["asset"] for node in nodes}, "Unused rig upload")
    for node in nodes:
        require(not node.get("parentId") or (
            node["parentId"] in ids and node["parentId"] != node["id"]
        ), "Unknown or self parent")
    if "displayLods" in opts:
        from .geometry.display_lod import validate_scene_options
        validate_scene_options(opts)
    view = opts.get("view")
    if action == "frame" or "view" in opts:
        require(isinstance(view, str) and (view in views or view == "orbit"), "Invalid view")
    if "azimuth" in opts:
        require(number(opts["azimuth"], -360_000, 360_000), "Invalid azimuth")
    if "elevation" in opts:
        require(number(opts["elevation"], -89.99, 89.99), "Invalid elevation")
    if view == "orbit":
        require(number(opts.get("azimuth"), -360_000, 360_000), "Invalid azimuth")
        require(number(opts.get("elevation"), -89.99, 89.99), "Invalid elevation")
    points = opts.get("points", [])
    require(
        isinstance(points, list) and len(points) <= 2
        and all(vector(x, 2, 0, 1) for x in points),
        "Invalid pick coordinates",
    )
    if action == "preview-six":
        require(not points, "Preview does not accept pick points")
    if points:
        require(not opts.get("interactionProxy"), "Display proxy cannot be used for pick, measurement or export")
        require(action == "frame" and number(opts.get("span"), .01, 1e7) and "center" in opts,
                "Pick requires exact camera")
    if "selected" in opts:
        selected = opts["selected"]
        require(selected == "" or alias(selected) and selected in ids, "Invalid selection")
    span = opts.get("span", 0)
    require(
        (type(span) in (int, float) and span == 0) or number(span, .01, 10_000_000),
        "Invalid viewport span",
    )
    if span or "center" in opts:
        require(vector(opts.get("center"), 3, -1e7, 1e7), "Invalid viewport centre")
