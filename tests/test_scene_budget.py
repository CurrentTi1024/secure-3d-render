"""Model-aware triangle allocation, original geometry and explicit LOD acceptance."""

import base64
import io

import numpy as np
import pytest
from PIL import Image

from benchmarks.bench_high_density import surface
from workshop_render.geometry import scene_budget
from workshop_render.geometry.glb import binary
from workshop_render.geometry.proxy import count
from workshop_render.samples import fixture
from workshop_render.scene import compute
from workshop_render.scheduling import PinnedWorker, capacity_env

URDF = b"""<robot name="fixture">
<link name="base"><visual><geometry><box size=".12 .12 .12"/></geometry></visual></link>
<link name="tool"><visual><origin xyz=".1 0 0"/><geometry><box size=".20 .04 .06"/></geometry></visual></link>
<joint name="hinge" type="revolute"><parent link="base"/><child link="tool"/>
<origin xyz=".1 0 0"/><axis xyz="0 0 1"/><limit lower="-1" upper="1"/></joint>
</robot>"""


def node(ident, asset, **extra):
    return {"id": ident, "asset": asset, "position": [0, 0, 0], "rotation": [0, 0, 0], **extra}


@pytest.fixture(autouse=True)
def empty_proxy_cache():
    scene_budget.clear_cache()
    yield
    scene_budget.clear_cache()


def test_default_one_inflight(monkeypatch):
    monkeypatch.delenv("WORKER_MAX_INFLIGHT", raising=False)
    assert capacity_env() == 1
    worker = PinnedWorker()
    try:
        with worker.slot() as first:
            assert first.acquired
            with worker.slot() as second:
                assert not second.acquired
        with worker.slot() as later:
            assert later.acquired
    finally:
        worker.close(lambda: None)


def test_allocate_uses_screen_salience_occurrence_and_protected_floor():
    counts = {"large_on_screen": 200_000, "small_on_screen": 200_000, "rig": 1500}
    repeats = {"large_on_screen": 2, "small_on_screen": 1, "rig": 3}
    areas = {"large_on_screen": 20, "small_on_screen": 0.25, "rig": 1}
    caps = scene_budget.allocate(counts, repeats, areas, {"rig"}, 300_000)
    assert caps["rig"] == 1500
    assert caps["large_on_screen"] > caps["small_on_screen"] >= 20_000
    assert sum(caps[k] * repeats[k] for k in counts) <= 300_000
    assert scene_budget.allocate(counts, repeats, areas, {"rig"}, 300_000) == caps
    with pytest.raises(ValueError, match="Protected model minimum"):
        scene_budget.allocate(counts, repeats, areas, {"rig"}, 100)


def test_dynamic_proxy_preserves_authoritative_bounds_original_bytes_and_cache(monkeypatch):
    # Two curved static GLBs plus a repeated source. Deliberately vary scale
    # and placement to exercise orthographic salience and original world AABB.
    a = binary(surface(100))
    b = binary(surface(90))
    payloads = {"a": a, "b": b}
    nodes = [
        node("left", "a", position=[-1200, 0, 0], scale=[1.4, 1, 1]),
        node("center", "a"),
        node("right", "b", position=[1200, 0, 0], rotation=[0, 35, 0]),
    ]
    _, exact, report = scene_budget.display_scene(
        nodes,
        payloads,
        set(),
        {"view": "iso", "cacheScope": "11111111-1111-4111-8111-111111111111"},
        target=100_000,
    )
    assert report["approximate"] is False
    _, reduced, lod = scene_budget.display_scene(
        nodes,
        payloads,
        set(),
        {"view": "iso", "cacheScope": "11111111-1111-4111-8111-111111111111"},
        target=30_000,
    )
    assert lod["approximate"] is True and lod["renderedTriangles"] <= 30_000
    assert lod["originalTriangles"] == 56_200
    assert lod["dimensionsMm"] == pytest.approx(report["dimensionsMm"], abs=1e-4)
    assert reduced.metadata["owners"] == exact.metadata["owners"]
    assert payloads == {"a": a, "b": b}
    assert scene_budget._proxy_bytes <= scene_budget.CACHE_BYTES
    assert len(scene_budget._proxy_cache) <= scene_budget.CACHE_ENTRIES

    # Repeated unchanged view must use the cached derivatives (no cold decimation).
    def no_decimation(*args):
        raise AssertionError("Expected existing verified display proxy")

    monkeypatch.setattr(scene_budget, "simplify_model", no_decimation)
    _, cached, warm = scene_budget.display_scene(
        nodes,
        payloads,
        set(),
        {
            "view": "orbit",
            "azimuth": 73,
            "elevation": 28,
            "cacheScope": "11111111-1111-4111-8111-111111111111",
        },
        target=30_000,
    )
    assert warm == lod and count(cached) == lod["renderedTriangles"]


def test_native_joint_visuals_are_exact_even_when_other_model_is_simplified():
    raw = binary(surface(100))
    nodes = [
        node("robot", "native", joints={"hinge": 0.7}),
        node("part", "dense", parentId="robot", linkId="tool"),
    ]
    payloads = {"native": URDF, "dense": raw}
    exact_parts, _, exact = scene_budget.display_scene(
        nodes,
        payloads,
        {"native"},
        {"view": "front"},
        target=30_000,
    )
    reduced_parts, reduced, detail = scene_budget.display_scene(
        nodes,
        payloads,
        {"native"},
        {"view": "front"},
        target=10_000,
    )
    assert detail["approximate"] and detail["dimensionsMm"] == pytest.approx(
        exact["dimensionsMm"]
    )
    assert detail["renderedTriangles"] <= 10_000
    assert count(exact_parts[0][1]) == count(reduced_parts[0][1])
    assert np.allclose(exact_parts[1][0]["world"], reduced_parts[1][0]["world"])
    assert reduced.metadata["links"]
    with pytest.raises(ValueError, match="Protected model minimum"):
        scene_budget.display_scene(nodes, payloads, {"native"}, {"view": "front"}, target=1)


def test_display_only_contract_and_exact_measurement(monkeypatch):
    payloads = {"a": fixture("block")}
    nodes = [node("a", "a")]
    # Small source remains exact, even with the explicit display request.
    result = compute(
        "frame", {"nodes": nodes, "view": "front", "interactionProxy": True}, payloads
    )
    assert result["approximate"] is False and result["originalTriangles"] > 0
    assert result["originalTriangles"] == result["renderedTriangles"]
    with Image.open(io.BytesIO(base64.b64decode(result["image"]))) as png:
        assert png.size == (1000, 700)
    opts = {
        "nodes": nodes,
        "view": "front",
        "center": [0, 250, 0],
        "span": 1000,
        "points": [[0.43, 0.5], [0.57, 0.5]],
    }
    assert compute("frame", opts, payloads)["distance"] == 200
    with pytest.raises(ValueError, match="Display proxy cannot be used"):
        compute("frame", {**opts, "interactionProxy": True}, payloads)
    with pytest.raises(ValueError, match="Display proxy cannot be used"):
        compute("export", {"nodes": nodes, "interactionProxy": True}, payloads)


def test_exact_preflight_rejects_combined_budget_before_decode(monkeypatch):
    from workshop_render import scene
    from workshop_render.geometry.glb import DecodeBudget

    def fail_decode(*args, **kwargs):
        raise AssertionError("Preflight should reject before decoding static meshes")

    monkeypatch.setattr(scene, "read", fail_decode)
    monkeypatch.setattr(scene, "inspect_glb", lambda *a, **k: DecodeBudget(900_000, 0, 3, 1, 3, 1, 72))
    options = {"nodes": [node("a", "a"), node("b", "b")], "view": "front"}
    with pytest.raises(ValueError, match="Scene triangle budget exceeded"):
        compute("frame", options, {"a": fixture("block"), "b": fixture("block")})
    monkeypatch.setattr(scene, "inspect_glb", lambda *a, **k: DecodeBudget(12, 20_000_000, 3, 1, 3, 1, 72))
    with pytest.raises(ValueError, match="Scene texture pixel budget exceeded"):
        compute("frame", options, {"a": fixture("block"), "b": fixture("block")})


def test_native_metadata_cache_scopes_pose_and_eviction(monkeypatch):
    scope = "11111111-1111-4111-8111-111111111111"
    other = "22222222-2222-4222-8222-222222222222"
    scope_key = scene_budget.validated_scope(scope)
    other_key = scene_budget.validated_scope(other)
    real = scene_budget.urdf.articulate
    calls = []

    def observed(raw, values=None, scale=None):
        calls.append(values)
        return real(raw, values, scale)

    monkeypatch.setattr(scene_budget.urdf, "articulate", observed)
    first = scene_budget.native_stats(URDF, scope_key)
    assert first.triangles == 24
    assert scene_budget.native_stats(URDF, scope_key) is first
    assert len(calls) == 1
    assert scene_budget.native_stats(URDF, other_key) is not first
    assert scene_budget.native_stats(URDF) is not scene_budget.native_stats(URDF)
    assert len(calls) == 4

    # A source or scope change cannot reuse the old preflight key.
    changed = URDF.replace(b".20 .04 .06", b".30 .04 .06")
    assert scene_budget.native_stats(changed, scope_key) is not first
    assert len(calls) == 5

    def display(angle):
        return scene_budget.display_scene(
            [node("robot", "native", joints={"hinge": angle})],
            {"native": URDF},
            {"native"},
            {"view": "front", "cacheScope": scope},
        )[2]

    before, after = display(0), display(0.7)
    assert before["renderedTriangles"] == after["renderedTriangles"] == 24
    assert before["dimensionsMm"] != after["dimensionsMm"]
    assert len(calls) == 7  # only real requested pose, no duplicate rest-pose decode
    with pytest.raises(ValueError):
        display(5)  # cached stats cannot override invalid joint range
    monkeypatch.setattr(scene_budget, "STATS_ENTRIES", 1)
    scene_budget.native_stats(changed, scope_key)
    assert len(scene_budget._stats_cache) == 1
    assert scene_budget.native_stats(URDF, scope_key) is not first
