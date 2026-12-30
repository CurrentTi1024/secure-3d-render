"""Conservative, optional evidence for a URDF's GLB visual axis convention.

glTF defines Y-up; URDF link coordinates are ROS Z-up. Older conversion
pipelines may place raw ROS coordinates in GLBs or compensate in visual origin.
The extension alone cannot distinguish these. Only correct a consistently
supported package, using the actual authored collision reference as evidence.
This module never changes or rejects uploaded source bytes.
"""

from collections import OrderedDict
from threading import Lock
from typing import NamedTuple

import numpy as np

GLTF_TO_ROS = np.array([
    [1., 0., 0., 0.],
    [0., 0., -1., 0.],
    [0., 1., 0., 0.],
    [0., 0., 0., 1.],
])

# These are conservative *inference confidence* criteria, not model admission
# limits. A near match to the collision envelope and a substantial relative
# improvement are required. A single suggestive or symmetric part is not proof.
MATCH_RESIDUAL = .10
INFORMATIVE_ADVANTAGE = .05
INFORMATIVE_RATIO = 2.
MIN_INFORMATIVE_LINKS = 2
NUMERICAL_TIE = 1e-5
_BLOCK = 8192  # Bounded temporary point array; all points are considered.
_STL_FACET = np.dtype([
    ("normal", "<f4", (3,)), ("vertices", "<f4", (3, 3)), ("attribute", "<u2"),
])


class AxisDecision(NamedTuple):
    corrected: bool
    reason: str
    evidence_links: int
    inverse_votes: int


def combine_bounds(items):
    if not items:
        raise ValueError("No evidence geometry")
    return np.stack([np.min([b[0] for b in items], axis=0),
                     np.max([b[1] for b in items], axis=0)])


def transformed_bounds(points, matrix):
    """Exact AABB after an affine, without a full transformed point copy."""
    lo = np.full(3, np.inf)
    hi = np.full(3, -np.inf)
    for start in range(0, len(points), _BLOCK):
        block = np.asarray(points[start:start + _BLOCK], dtype=np.float64).reshape(-1, 3)
        transformed = block @ matrix[:3, :3].T + matrix[:3, 3]
        if not np.isfinite(transformed).all():
            raise ValueError("Nonfinite optional axis evidence")
        lo = np.minimum(lo, transformed.min(axis=0))
        hi = np.maximum(hi, transformed.max(axis=0))
    if not np.isfinite([lo, hi]).all():
        raise ValueError("Empty optional axis evidence")
    return np.stack([lo, hi])


def binary_stl_bounds(data, matrix):
    """Read only triangle positions in a bounded binary STL, never load native.

    ASCII STL or malformed collision is not evidence, but remains allowed
    wherever the existing collision/visual policy already permits it.
    """
    if len(data) < 84:
        raise ValueError("No binary STL evidence")
    count = int.from_bytes(data[80:84], "little")
    if count < 1 or 84 + count * _STL_FACET.itemsize != len(data):
        raise ValueError("No complete binary STL evidence")
    vertices = np.frombuffer(data, dtype=_STL_FACET, count=count, offset=84)["vertices"]
    return transformed_bounds(vertices, matrix)


def comparison_score(visual, reference):
    diagonal = max(np.linalg.norm(visual[1] - visual[0]),
                   np.linalg.norm(reference[1] - reference[0]))
    if not np.isfinite(diagonal) or diagonal <= 0:
        raise ValueError("Degenerate axis evidence")
    return float(np.linalg.norm(visual - reference) / diagonal)


def decide_axis(expected_links, scores):
    """Choose a single package convention only if all GLB visual links agree.

    Symmetric links may give a tie; multiple independent informative matches
    establish the convention for the package. Missing or contradictory
    collision evidence leaves authored behavior unchanged, never rejects it.
    """
    count = len(scores)
    if set(scores) != set(expected_links):
        return AxisDecision(False, "incomplete_collision_evidence", count, 0)
    inverse_votes = sum(
        corrected <= MATCH_RESIDUAL and authored - corrected >= INFORMATIVE_ADVANTAGE
        and authored >= INFORMATIVE_RATIO * corrected
        for authored, corrected in scores.values()
    )
    if inverse_votes < MIN_INFORMATIVE_LINKS:
        return AxisDecision(False, "insufficient_inverse_evidence", count, inverse_votes)
    if any(corrected > MATCH_RESIDUAL or corrected > authored + NUMERICAL_TIE
           for authored, corrected in scores.values()):
        return AxisDecision(False, "mixed_or_inconsistent_evidence", count, inverse_votes)
    return AxisDecision(True, "consistent_collision_evidence", count, inverse_votes)


# Only tiny decisions are cached, never source bytes. Eviction does not affect
# validity or correctness; any Pod can deterministically recompute the result.
_decisions = OrderedDict()
_lock = Lock()


def cached_axis(key):
    with _lock:
        decision = _decisions.get(key)
        if decision is not None:
            _decisions.move_to_end(key)
        return decision


def store_axis(key, decision):
    with _lock:
        _decisions[key] = decision
        _decisions.move_to_end(key)
        while len(_decisions) > 128:
            _decisions.popitem(last=False)
