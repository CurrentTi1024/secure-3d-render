"""Shared pure orthographic camera frame calculation (no native VTK context)."""

import numpy as np

from .geometry.glb import require

W, H = 1000, 700
ANGLES = {
    "front": (0, 0, 1),
    "right": (1, 0, 0),
    "left": (-1, 0, 0),
    "back": (0, 0, -1),
    "top": (0, 1, 0),
    "bottom": (0, -1, 0),
    "iso": (1, 0.7, 1.4),
}


def camera_frame(bounds, view, opts, *, true_isometric=False, fit_projected=False):
    if view == "orbit":
        yaw, pitch = np.radians([opts["azimuth"], opts["elevation"]])
        direction = np.array(
            [np.sin(yaw) * np.cos(pitch), np.sin(pitch), np.cos(yaw) * np.cos(pitch)]
        )
    elif view == "iso" and true_isometric:
        # The result preview uses equal-axis foreshortening. Leave the existing
        # interactive editor's historical oblique preset unchanged.
        direction = np.ones(3, dtype=float)
    else:
        direction = np.array(ANGLES[view], float)
    direction /= np.linalg.norm(direction)
    up = [0, 0, -1] if view in ("top", "bottom") else [0, 1, 0]
    right = np.cross(up, direction)
    right /= np.linalg.norm(right)
    up = np.cross(direction, right)
    extent = bounds[1] - bounds[0]
    width, height = opts.get("viewport", (W, H))
    # ParallelScale is vertical. In fit mode also reserve horizontal room on
    # portrait displays; explicit camera replays must never auto-refit.
    if fit_projected:
        # Fit the conservative world AABB in the camera's actual projected
        # axes. This uses the existing raster more efficiently without changing
        # physical dimensions, direction, aspect or explicit camera replays.
        projected_width = float(np.abs(right) @ extent)
        projected_height = float(np.abs(up) @ extent)
        fit_span = max(projected_height, projected_width * height / width) * 1.12
    else:
        # Fixed-scale catalog and canonical surface-cut projection remain stable.
        fit_span = float(np.linalg.norm(extent)) * 1.12 * max(1, height / width)
    span = opts.get("span", 0) / 1000 or max(fit_span, 0.01)
    center = np.array(opts["center"]) / 1000 if opts.get("span") else bounds.mean(axis=0)
    # All returned cameras must also be valid replay requests.
    require(
        np.isfinite(center).all()
        and np.abs(center).max() <= 10_000
        and 0.00001 <= span <= 10_000,
        "Camera exceeds replayable bounds",
    )
    return direction, right, up, span, center
