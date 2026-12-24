"""Canonical source-bound surface-prism projection; private Render only."""

from __future__ import annotations

import hashlib
import json

import numpy as np

from .camera_frame import H, W, camera_frame
from .geometry.glb import require

ALGORITHM_V2 = "surface-prism-v2"
FRAME_FIELDS = frozenset(
    {
        "algorithm",
        "sourceSha256",
        "view",
        "boundsMinM",
        "boundsMaxM",
        "width",
        "height",
        "spanM",
        "centerM",
        "right",
        "up",
        "depthMaxMm",
    }
)


def projection_id(frame):
    payload = {key: frame[key] for key in FRAME_FIELDS}
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False).encode(
            "utf-8"
        )
    ).hexdigest()


def canonical_frame(capability, source_sha, view):
    lo = np.asarray(capability["boundsMinM"], float)
    hi = np.asarray(capability["boundsMaxM"], float)
    anchor = (lo + hi) / 2
    anchor[1] = lo[1]
    anchored = np.vstack([lo - anchor, hi - anchor])
    direction, right, up, span, center = camera_frame(anchored, view, {})
    depth = float((hi - lo) @ np.abs(direction)) * 1000
    frame = {
        "algorithm": ALGORITHM_V2,
        "sourceSha256": source_sha,
        "sourceFaces": capability["sourceFaces"],
        "view": view,
        "boundsMinM": lo.tolist(),
        "boundsMaxM": hi.tolist(),
        "width": W,
        "height": H,
        "spanM": span,
        "centerM": (center + anchor).tolist(),
        "right": right.tolist(),
        "up": up.tolist(),
        "depthMaxMm": depth,
    }
    frame["projectionId"] = projection_id(frame)
    return frame, anchor


def verified_scene_bounds(scene, frame, anchor):
    expected = np.vstack([frame["boundsMinM"], frame["boundsMaxM"]]) - anchor
    require(
        np.allclose(scene.bounds, expected, rtol=0, atol=1e-7),
        "Canonical source bounds disagree with Render",
    )
    return {
        "view": frame["view"],
        "span": frame["spanM"] * 1000,
        "center": ((np.asarray(frame["centerM"]) - anchor) * 1000).tolist(),
    }
