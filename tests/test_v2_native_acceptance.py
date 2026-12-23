"""Native HTTP acceptance for the private VTK worker, using generated models only."""

import asyncio
import base64
import importlib
import io
import json
import math
from zipfile import ZipFile

import httpx
import pytest
import trimesh as tm

from workshop_render.geometry.assembly import assemble
from workshop_render.geometry.glb import read
from workshop_render.samples import fixture


def make_package(layout):
    buffer = io.BytesIO()
    with ZipFile(buffer, "w") as package:
        for name, data in layout.items():
            package.writestr(name, data)
    return buffer.getvalue()


def factory_arm():
    links = ['<link name="base"><visual><geometry><mesh filename="package://fab_arm/meshes/base.stl"/></geometry></visual></link>']
    joints = []
    for i in range(8):
        parent = "base" if i == 0 else f"arm_{i}"
        child = f"arm_{i + 1}"
        links.append(f'<link name="{child}"/>')
        joints.append(
            f'<joint name="axis_{i + 1}" type="revolute"><parent link="{parent}"/>'
            f'<child link="{child}"/><origin xyz=".04 0 0"/><axis xyz="0 0 1"/>'
            '<limit lower="-1.7" upper="1.7"/></joint>'
        )
    return ("<robot name='arm'>" + "".join(links + joints) + "</robot>").encode()


GRIPPER = b"""<robot name="gripper">
<link name="mount"><visual><geometry><box size=".18 .15 .10"/></geometry></visual></link>
<link name="jaw_a"><visual><geometry><box size=".025 .025 .20"/></geometry></visual></link>
<link name="jaw_b"><visual><geometry><box size=".025 .025 .20"/></geometry></visual></link>
<joint name="open" type="prismatic"><parent link="mount"/><child link="jaw_a"/>
<origin xyz=".05 0 .14"/><axis xyz="1 0 0"/><limit lower="0" upper=".08"/></joint>
<joint name="mirror" type="prismatic"><parent link="mount"/><child link="jaw_b"/>
<origin xyz="-.05 0 .14"/><axis xyz="1 0 0"/><limit lower="-.08" upper="0"/>
<mimic joint="open" multiplier="-1"/></joint>
</robot>"""


def arm_package():
    return make_package({
        "vendor/fab_arm/arm.urdf": factory_arm(),
        "vendor/fab_arm/meshes/base.stl": tm.creation.box(extents=[.25, .3, .2]).export(file_type="stl"),
    })


def item(id, asset, **overrides):
    return {
        "id": id, "asset": asset, "position": [0, 0, 0], "rotation": [0, 0, 0],
        **overrides,
    }


def request_one(module):
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=module.app),
        base_url="http://local",
        headers={"Authorization": "Bearer " + module.TOKEN},
    )


@pytest.fixture()
def module(monkeypatch):
    monkeypatch.setenv("WORKER_TOKEN", "synthetic-acceptance-render-worker-token")
    return importlib.import_module("workshop_render.main")


def test_native_articulated_mixed_scene(module):
    async def exercise():
        arm = arm_package()
        async with request_one(module) as client:
            rig = await client.post("/api/v1/render/rig", files={"file": ("arm.zip", arm)})
            assert rig.status_code == 200, rig.text
            controls = rig.json()["data"]["controls"]
            assert len(controls) == 8
            assert controls[-1] == {
                "name": "axis_8", "type": "revolute", "lower": -1.7, "upper": 1.7,
                "default": 0.0,
            }
            static = await client.post("/api/v1/render/urdf", files={"file": ("arm.zip", arm)})
            assert static.status_code == 200
            assert read(static.content).extents == pytest.approx([.25, .2, .3])
            raw = {
                "robot": ("arm.zip", arm),
                "tool": ("pedestal.glb", fixture("block")),
                "grip": ("gripper.urdf", GRIPPER),
            }
            nodes = [
                item("robotA", "robot"),
                item("robotB", "robot", position=[-800, 0, 0]),
                item("gripper", "grip", parentId="robotA", linkId="arm_8", position=[600, 0, 0]),
                item("pedestal", "tool", position=[200, -700, -500]),
            ]
            options = {"view": "iso", "rigs": ["robot", "grip"], "nodes": nodes,
                       "center": [0, 200, 0], "span": 2500}

            async def submit(action, current):
                return await client.post(
                    f"/api/v1/render/{action}", files=raw, data={"options": json.dumps(current)},
                )

            neutral = await submit("frame", options)
            assert neutral.status_code == 200, neutral.text
            nodes[0]["joints"] = {"axis_8": math.pi / 2}
            bent = await submit("frame", options)
            assert bent.status_code == 200, bent.text
            assert base64.b64decode(neutral.json()["data"]["image"]) != base64.b64decode(bent.json()["data"]["image"])
            assert not set(bent.json()["data"]) & {"vertices", "faces", "mesh", "source", "geometry"}
            nodes[2]["joints"] = {"open": .08}
            gripping = await submit("frame", options)
            assert gripping.status_code == 200, gripping.text
            assert gripping.json()["data"]["image"] != bent.json()["data"]["image"]
            axial = await submit("preview-six", options)
            assert axial.status_code == 200, axial.text
            rasters = [base64.b64decode(s, validate=True) for s in axial.json()["data"]["views"].values()]
            assert len(set(rasters)) == 6
            seven = await submit("preview-views", {"rigs": options["rigs"], "nodes": nodes})
            assert seven.status_code == 200, seven.text
            seven_views = seven.json()["data"]["views"]
            assert set(seven.json()["data"]) == {"views"}
            assert set(seven_views) == set(axial.json()["data"]["views"]) | {"iso"}
            assert all(seven_views[name] == png for name, png in axial.json()["data"]["views"].items())
            assert len(set(seven_views.values())) == 7
            # The isometric image must respond to native joint state too.
            nodes[2]["joints"] = {"open": 0}
            closed = await submit("preview-views", {"rigs": options["rigs"], "nodes": nodes})
            assert closed.json()["data"]["views"]["iso"] != seven_views["iso"]
            nodes[0]["joints"]["axis_8"] = 1.71
            invalid = await submit("frame", options)
            assert invalid.json()["code"] == 422
            assert "outside its allowed range" in invalid.json()["message"]

    asyncio.run(exercise())


def test_per_request_reuse_preserves_pose_and_face_bounds(monkeypatch):
    from workshop_render.geometry import urdf

    native = urdf.articulate
    invocations = []

    def count(*args, **kwargs):
        invocations.append(1)
        return native(*args, **kwargs)

    monkeypatch.setattr(urdf, "articulate", count)
    arm, block = arm_package(), read(fixture("block"))
    nodes = [
        item("armA", "robot", joints={"axis_1": .2, "axis_2": .3}),
        item("armB", "robot", joints={"axis_2": .3, "axis_1": .2}, position=[500, 0, 0]),
        item("armC", "robot", joints={"axis_1": .2}),
        item("toolA", "tool", scale=[2, 1, 1], parentId="armA", linkId="arm_8"),
        item("toolB", "tool", scale=[2, 1, 1], parentId="armB", linkId="arm_8"),
    ]
    a, b, c, d, e = assemble(nodes, {"robot": arm, "tool": block})
    assert len(invocations) == 2
    assert a[1] is b[1] and a[1] is not c[1]
    assert d[1] is e[1] and d[1].extents[0] == pytest.approx(2 * block.extents[0])
    assert b[0]["world"][:3, 3] - a[0]["world"][:3, 3] == pytest.approx([.5, 0, 0])
    assert e[0]["world"][:3, 3] - d[0]["world"][:3, 3] == pytest.approx([.5, 0, 0])
    assert block.bounds[0, 1] == pytest.approx(0)
    # A repeated asset is reused, but each placement counts toward raster work.
    from workshop_render.geometry import assembly

    with monkeypatch.context() as patch:
        patch.setattr(assembly, "SCENE_FACE_LIMIT", 15)
        assert assemble([item("one", "tool")], {"tool": block})
        with pytest.raises(ValueError, match="triangle budget"):
            assemble([item("one", "tool"), item("two", "tool")], {"tool": block})
    for bad in [
        [item("self", "tool", parentId="self", linkId="nonexistent")],
        [item("root", "tool"), item("child", "tool", parentId="root", linkId="nonexistent")],
        [item("root", "robot"), item("child", "tool", parentId="root", linkId="nonexistent")],
    ]:
        with pytest.raises(ValueError):
            assemble(bad, {"robot": arm, "tool": block})


def test_native_measurement_and_failed_viewport_contract(module):
    async def exercise():
        async with request_one(module) as client:
            source = {"block": ("fixture.glb", fixture("block"))}
            options = {
                "nodes": [item("base", "block")], "view": "front", "span": 1000,
                "center": [0, 250, 0], "points": [[.45, .5], [.55, .5]],
            }

            async def submit(payload):
                return await client.post(
                    "/api/v1/render/frame", files=source, data={"options": json.dumps(payload)},
                )

            success = await submit(options)
            assert success.status_code == 200, success.text
            assert success.json()["data"] == {"distance": pytest.approx(142.857, abs=.001)}
            reversed_points = await submit({**options, "points": options["points"][::-1]})
            assert reversed_points.json() == success.json()
            same = await submit({**options, "points": [options["points"][0]] * 2})
            assert same.json()["data"] == {"distance": 0.0}
            miss = await submit({**options, "points": [[0, 0], [.55, .5]]})
            assert miss.json()["code"] == 422 and miss.json()["message"] == "No surface"
            for invalid in (
                {"span": None}, {"span": False}, {"span": []}, {"span": ""},
                {"span": -.01}, {"span": 0, "center": False},
                {"nodes": [item("bad", "block", parentId="", linkId="only-link")]},
                {"nodes": [item("bad", "block", parentId="only-parent", linkId="")]},
            ):
                result = await submit({**options, **invalid})
                assert result.json()["code"] == 422, (invalid, result.text)

    asyncio.run(exercise())


def test_zip_dependency_and_multipart_errors_are_not_previews(module):
    async def exercise():
        xml = factory_arm()
        mesh = tm.creation.box().export(file_type="stl")
        ambiguous = make_package({
            "arm.urdf": xml,
            "a/fab_arm/meshes/base.stl": mesh,
            "b/fab_arm/meshes/base.stl": mesh,
        })
        async with request_one(module) as client:
            for data, message in (
                (ambiguous, "Missing or ambiguous archive mesh path"),
                (make_package({"arm.urdf": xml}), "Missing or ambiguous archive mesh path"),
                (make_package({"arm.urdf": xml, "other.urdf": xml}), "exactly one"),
                (arm_package()[:-20], "Unsupported model or scene"),
            ):
                result = await client.post("/api/v1/render/urdf", files={"file": ("arm.zip", data)})
                assert result.json()["code"] == 422 and message in result.json()["message"]
                assert "no-store" in result.headers["cache-control"]
            for invalid in (
                [("file", ("one.zip", ambiguous)), ("file", ("two.zip", ambiguous))],
                [("file", (None, "not an upload"))],
                [("file", ("arm.zip", arm_package())), ("unexpected", (None, "true"))],
            ):
                result = await client.post("/api/v1/render/rig", files=invalid)
                assert result.json()["code"] == 422
                assert result.json()["data"] is None

    asyncio.run(exercise())


@pytest.mark.parametrize("failure", [RuntimeError, ValueError])
def test_native_exception_is_retryable_not_a_permanent_input_failure(module, monkeypatch, failure):
    from workshop_render import renderer

    original = renderer.render

    def fail_raster(*_):
        raise failure("private native diagnostic")

    async def exercise():
        async with request_one(module) as client:
            options = {"view": "front", "nodes": [item("base", "block")]}

            async def render_model(model, current=options):
                return await client.post(
                    "/api/v1/render/frame",
                    files={"block": ("fixture.glb", model)},
                    data={"options": json.dumps(current)},
                )

            monkeypatch.setattr(renderer, "render", fail_raster)
            invalid = await render_model(b"not a GLB")
            assert invalid.json()["code"] == 422
            missing = await render_model(fixture("block"), {
                **options, "nodes": [item("base", "missing-asset")],
            })
            assert missing.json()["code"] == 422

            unavailable = await render_model(fixture("block"))
            assert unavailable.status_code == 503
            assert unavailable.json()["code"] == 503
            assert unavailable.json() == {"code": 503, "message": "Render worker unavailable", "data": None}
            assert unavailable.headers["retry-after"] == "1"
            assert "no-store" in unavailable.headers["cache-control"]

            monkeypatch.setattr(renderer, "render", original)
            recovered = await render_model(fixture("block"))
            assert recovered.status_code == 200

    asyncio.run(exercise())
