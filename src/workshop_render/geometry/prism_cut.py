"""Bounded surface-only orthogonal prism subtraction for rectangle/ellipse/lasso.

No solid Boolean or caps. All clipping vertices retain barycentric weights in
the original triangle; caller performs shared GLB attribute reconstruction.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from ..errors import InvalidInput
from .glb import require
from .glb_edit_study import EPS

CAP = 64
MAX_PLANE_WORK = 10_000_000
MAX_FRAGMENTS_PER_FACE = 256
MAX_FRAGMENT_PLANE_WORK = 2_000_000


def _polygon_area(poly):
    return sum(
        float(
            np.linalg.norm(np.cross(poly[j][:3] - poly[0][:3], poly[j + 1][:3] - poly[0][:3]))
        )
        / 2
        for j in range(1, len(poly) - 1)
    )


def cross(a, b, c):
    x, y = b - a, c - a
    return float(x[0] * y[1] - x[1] * y[0])


def signed_area(p):
    q = np.roll(p, -1, axis=0)
    return float(np.sum(p[:, 0] * q[:, 1] - p[:, 1] * q[:, 0]) / 2)


def orientation(a, b, p):
    raw = cross(a, b, p)
    tol = EPS * max(float(np.linalg.norm(b - a)), EPS)
    return 0 if abs(raw) <= tol else (1 if raw > 0 else -1)


def on(a, b, p):
    return (
        orientation(a, b, p) == 0
        and all(np.minimum(a, b) - EPS <= p)
        and all(p <= np.maximum(a, b) + EPS)
    )


def intersects(a, b, c, d):
    v = (orientation(a, b, c), orientation(a, b, d), orientation(c, d, a), orientation(c, d, b))
    return (
        ((v[0] * v[1] < 0) and (v[2] * v[3] < 0))
        or on(a, b, c)
        or on(a, b, d)
        or on(c, d, a)
        or on(c, d, b)
    )


def validated(points):
    p = np.asarray(points, float)
    require(
        p.ndim == 2
        and p.shape[1] == 2
        and 3 <= len(p) <= CAP
        and np.isfinite(p).all()
        and (np.abs(p) <= 100).all(),
        "Invalid polygon",
    )
    n = len(p)
    require(
        all(np.linalg.norm(p[(i + 1) % n] - p[i]) >= 1e-6 for i in range(n)), "Zero/short edge"
    )
    require(
        all(orientation(p[i - 1], p[i], p[(i + 1) % n]) != 0 for i in range(n)),
        "Collinear polygon vertices unsupported",
    )
    for i in range(n):
        for j in range(i + 1, n):
            if (j - i) % n in (0, 1, n - 1):
                continue
            require(
                not intersects(p[i], p[(i + 1) % n], p[j], p[(j + 1) % n]),
                "Self-intersecting polygon",
            )
    a = signed_area(p)
    require(abs(a) > EPS**2, "Degenerate polygon")
    return p if a > 0 else p[::-1].copy()


def convex_cells(p):
    n = len(p)
    if all(cross(p[i - 1], p[i], p[(i + 1) % n]) > 0 for i in range(n)):
        return [list(range(n))]
    live = list(range(n))
    out = []
    while len(live) > 3:
        for i, b in enumerate(live):
            a, c = live[i - 1], live[(i + 1) % len(live)]
            if orientation(p[a], p[b], p[c]) <= 0:
                continue
            if any(
                min(
                    orientation(p[a], p[b], p[j]),
                    orientation(p[b], p[c], p[j]),
                    orientation(p[c], p[a], p[j]),
                )
                >= 0
                for j in live
                if j not in (a, b, c)
            ):
                continue
            out.append([a, b, c])
            live.pop(i)
            break
        else:
            raise InvalidInput("Cannot triangulate simple polygon")
    out.append(live)
    require(
        abs(sum(signed_area(p[c]) for c in out) - signed_area(p)) < 1e-7,
        "Triangulation area disagreement",
    )
    return out


def planes(points, zlo, zhi):
    p = validated(points)
    n = len(p)
    require(-21 <= zlo < zhi <= 21 and zhi - zlo >= 1e-4, "Invalid depth")
    result = []
    for cell in convex_cells(p):
        pl = []
        for a, b in zip(cell, cell[1:] + cell[:1]):
            d = p[b] - p[a]
            normal = np.array([-d[1], d[0], 0.0]) / np.linalg.norm(d)
            pl.append((normal, float(normal[:2] @ p[a]), (b - a) % n == 1))
        pl.extend(
            [(np.array([0.0, 0.0, 1.0]), zlo, True), (np.array([0.0, 0.0, -1.0]), -zhi, True)]
        )
        result.append(pl)
    return p, result, np.array([*p.min(axis=0), zlo]), np.array([*p.max(axis=0), zhi])


def split(poly, normal, c, external):
    if len(poly) < 3:
        return [], []
    vals = np.asarray([float(v[:3] @ normal - c) for v in poly])
    vals[np.abs(vals) <= EPS] = 0.0
    if vals.max() < 0 or (external and vals.max() == 0):
        return [], list(poly)
    if vals.min() >= 0:
        return list(poly), []
    inn = []
    out = []
    for i, x in enumerate(poly):
        j = (i + 1) % len(poly)
        y = poly[j]
        vx, vy = vals[i], vals[j]
        if vx >= 0:
            inn.append(x)
        if vx <= 0:
            out.append(x)
        if vx * vy < 0:
            z = x + (vx / (vx - vy)) * (y - x)
            inn.append(z)
            out.append(z)
    return inn, out


def cut_triangle(tri, cells, charge=None):
    parts = [list(np.column_stack([tri, np.eye(3)]))]
    removed = 0.0
    for cell in cells:
        new = []
        for poly in parts:
            if charge is not None:
                charge(len(poly) * len(cell))
            rest = poly
            outside = []
            for normal, c, ext in cell:
                rest, piece = split(rest, normal, c, ext)
                if len(piece) >= 3:
                    outside.append(piece)
                if len(rest) < 3:
                    break
            area = _polygon_area(rest)
            if area <= EPS**2:
                new.append(poly)
            else:
                removed += area
                new.extend(outside)
        parts = new
        require(len(parts) <= MAX_FRAGMENTS_PER_FACE, "Polygon fragment complexity limit")
        if not parts:
            break
    return parts, removed


@dataclass
class PrismCutter:
    """World positions are mapped into a right/up/toward-camera orthonormal basis."""

    basis: np.ndarray
    cells: list
    lo: np.ndarray
    hi: np.ndarray
    work: int = 0
    fragment_work: int = 0

    def classify(self, triangles):
        local = triangles @ self.basis
        lower, upper = local.min(axis=1), local.max(axis=1)
        aabb = np.all((upper > self.lo + EPS) & (lower < self.hi - EPS), axis=1)
        candidates = np.flatnonzero(aabb)
        possible = np.zeros(len(triangles), bool)
        inside = np.zeros(len(triangles), bool)
        if len(candidates):
            points = local[candidates]
            for cell in self.cells:
                self.work += len(candidates) * len(cell)
                require(
                    self.work <= MAX_PLANE_WORK, "Prism candidate plane work budget exceeded"
                )
                pos = np.ones(len(candidates), bool)
                wholly = pos.copy()
                for normal, c, external in cell:
                    v = points @ normal - c
                    pos &= v.max(axis=1) > EPS if external else v.max(axis=1) >= -EPS
                    wholly &= v.min(axis=1) >= -EPS
                possible[candidates] |= pos
                inside[candidates] |= pos & wholly
        return possible, inside

    def _charge_fragments(self, work):
        self.fragment_work += work
        require(
            self.fragment_work <= MAX_FRAGMENT_PLANE_WORK, "Prism fragment work budget exceeded"
        )

    def subtract_triangle(self, triangle):
        return cut_triangle(triangle @ self.basis, self.cells, self._charge_fragments)


def build_cutter(frame, selection, depth_mm, through):
    """Construct immutable prism from canonical authored camera and normalized UV."""
    right = np.asarray(frame["right"], float)
    up = np.asarray(frame["up"], float)
    direction = np.cross(right, up)
    basis = np.column_stack([right, up, direction])
    require(
        np.allclose(basis.T @ basis, np.eye(3), rtol=0, atol=1e-12),
        "Invalid prism camera basis",
    )
    center = np.asarray(frame["centerM"], float) @ basis
    span = float(frame["spanM"])
    scale = np.array([span * frame["width"] / frame["height"], -span])
    shape = selection["shape"]
    if shape == "polygon":
        points = np.asarray(selection["points"], float)
    else:
        left, top, right_uv, bottom = selection["bbox"]
        if shape == "rectangle":
            points = np.asarray(
                [[left, top], [right_uv, top], [right_uv, bottom], [left, bottom]], float
            )
        else:
            cx, cy = (left + right_uv) / 2, (top + bottom) / 2
            rx, ry = (right_uv - left) / 2, (bottom - top) / 2
            rmax = max(abs(rx * scale[0]), abs(ry * scale[1]))
            require(rmax > 0, "Invalid ellipse dimensions")
            # Approximation error of affine-scaled unit circle is bounded by
            # max radius times polygonal sagitta; use half a source raster pixel,
            # but not sub-0.1 mm (the system's minimum editable extent).
            tolerance = max(0.0001, span / frame["height"] / 2)
            n = max(16, math.ceil(math.pi / math.acos(max(-1.0, 1 - tolerance / rmax))))
            n = ((n + 3) // 4) * 4
            require(n <= CAP, "Ellipse exceeds bounded chord tolerance")
            angle = np.arange(n) * (2 * np.pi / n)
            points = np.column_stack([cx + rx * np.cos(angle), cy + ry * np.sin(angle)])
    poly = center[:2] + (points - 0.5) * scale
    require((np.ptp(poly, axis=0) >= 0.0001).all(), "Cutter is below editable extent")
    corners = np.array(
        [
            [a, b, c]
            for a in [frame["boundsMinM"][0], frame["boundsMaxM"][0]]
            for b in [frame["boundsMinM"][1], frame["boundsMaxM"][1]]
            for c in [frame["boundsMinM"][2], frame["boundsMaxM"][2]]
        ]
    )
    depth_coords = (corners @ basis)[:, 2]
    near, far = float(depth_coords.max()), float(depth_coords.min())
    max_mm = (near - far) * 1000
    require(
        math.isfinite(depth_mm) and 0.1 <= depth_mm <= max_mm + 1e-6, "Cut depth outside source"
    )
    if through:
        require(
            math.isclose(depth_mm, max_mm, rel_tol=0, abs_tol=1e-6),
            "Through cut must use whole depth",
        )
    else:
        require(depth_mm <= max_mm, "Cut depth outside source")
    pad = max(1e-6, (near - far) * 1e-8)
    back = far - pad if through else near - depth_mm / 1000
    _, cells, lo, hi = planes(poly, back, near + pad)
    return PrismCutter(basis, cells, lo, hi)
