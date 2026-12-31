import asyncio
import json

import numpy as np
import pytest
from test_assembly import ROBOT
from test_v2_native_acceptance import item, module, request_one  # noqa: F401
from trimesh.transformations import euler_matrix

from workshop_render.geometry.assembly import assemble
from workshop_render.geometry.glb import read
from workshop_render.samples import fixture


def test_selected_world_pose_detach_preserves_nested_assembly(module):  # noqa: F811
    block = fixture("block")
    nodes = [
        item("parent", "robot", joints={"J2": 1.2}, position=[100, 200, 300],
             rotation=[30, -45, 65], scale=[1.4] * 3),
        item("child", "robot", parentId="parent", linkId="flange",
             position=[40, 50, 60], rotation=[-10, 25, 90], joints={"J2": .4}),
        item("tool", "block", parentId="child", linkId="flange",
             position=[20, -15, 85], rotation=[2, 6, 8]),
    ]
    assets = {"robot": ROBOT, "block": read(block)}
    before = {n["id"]: n["world"] for n, _ in assemble(nodes, assets)}

    async def run():
        async with request_one(module) as client:
            rig = await client.post("/api/render/v1/rig", files={"file": ("arm.urdf", ROBOT)})
            assert rig.status_code == 200, rig.text
            assert "flange" in rig.json()["data"]["links"]
            files = {"robot": ("arm.urdf", ROBOT), "block": ("block.glb", block)}
            opts = {"nodes": nodes, "rigs": ["robot"], "selected": "child", "view": "iso"}
            for display in (True, False):
                response = await client.post("/api/render/v1/frame", files=files, data={
                    "options": json.dumps({**opts, "interactionProxy": display})})
                assert response.status_code == 200, response.text
                data = response.json()["data"]
                pose = data["selectedWorldPose"]
                matrix = euler_matrix(*np.radians(pose["rotationDeg"]))
                matrix[:3, 3] = np.asarray(pose["positionMm"]) / 1000
                assert matrix == pytest.approx(before["child"], abs=1e-10)
                detached = [n if n["id"] != "child" else item(
                    "child", "robot", position=pose["positionMm"], rotation=pose["rotationDeg"],
                    joints=n["joints"]) for n in nodes]
                after = {n["id"]: n["world"] for n, _ in assemble(detached, assets)}
                for name in after:
                    assert after[name] == pytest.approx(before[name], abs=1e-10)
            response = await client.post("/api/render/v1/frame", files=files, data={
                "options": json.dumps({**opts, "selected": ""})})
            assert response.status_code == 200, response.text
            assert "selectedWorldPose" not in response.json()["data"]
    asyncio.run(run())
