"""Loopback-only test fixture adapter from Web frame DTO to real private Render API.
No company service/credentials/models; asymmetric generated GLB and URDF only.
"""
import contextlib
import json
import os

import httpx
import trimesh as tm
from fastapi import FastAPI

from workshop_render import main, renderer

if os.getenv("WORKSHOP_MOTION_FIXTURE") != "1" or os.getenv("WORKSHOP_ENV") != "development":
    raise RuntimeError("Explicit isolated motion fixture opt-in is required")


def glb_fixture():
    scene = tm.Scene()
    for name, extents, center, color in (
        ("body", [.40,.24,.20], [0,.12,0], [30,85,180,255]),
        ("nose", [.12,.12,.12], [0,.16,.19], [245,20,20,255]),
        ("back", [.08,.08,.08], [-.09,.06,-.18], [20,30,60,255]),
    ):
        mesh = tm.creation.box(extents=extents)
        mesh.apply_translation(center)
        mesh.visual.vertex_colors = [color] * len(mesh.vertices)
        scene.add_geometry(mesh, node_name=name, geom_name=name)
    return scene.export(file_type="glb")


# ROS y-negative corresponds to +Z in the renderer's Y-up world frame.
URDF = b"""<robot name="asymmetric_urdf">
<link name="base"><visual><origin xyz="0 0 .12"/><geometry><box size=".40 .20 .24"/></geometry><material name="green"><color rgba=".1 .65 .3 1"/></material></visual>
<visual><origin xyz="0 -.19 .16"/><geometry><box size=".12 .12 .12"/></geometry><material name="yellow"><color rgba="1 .75 .02 1"/></material></visual>
<visual><origin xyz="-.09 .18 .06"/><geometry><box size=".08 .08 .08"/></geometry><material name="black"><color rgba=".1 .1 .2 1"/></material></visual></link></robot>"""
GLB = glb_fixture()


@contextlib.asynccontextmanager
async def lifespan(_app):
    yield
    main._test_worker.close(renderer.close_window)
    renderer.close_window()


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


@app.get("/health")
async def health():
    return {"fixture": "native-private-render"}


@app.post("/frame")
async def frame(payload: dict):
    files, rigs, nodes = {}, [], []
    for row in payload["scene"]["instances"]:
        rig = row["assetId"] == "urdf-fixture"
        key = "rig" if rig else "glb"
        if key not in files:
            files[key] = ("fixture.urdf", URDF, "application/xml") if rig else ("fixture.glb", GLB, "model/gltf-binary")
            if rig:
                rigs.append(key)
        node = {"id": row["id"], "asset": key, "position": row["positionMm"], "rotation": row["rotationDeg"]}
        if row.get("parentId"):
            node.update(parentId=row["parentId"], linkId=row["linkId"])
        if row.get("joints"):
            node["joints"] = row["joints"]
        nodes.append(node)
    opts = {
        "nodes":nodes, "rigs":rigs, "view":payload["view"],
        "azimuth":payload["azimuth"], "elevation":payload["elevation"],
        "viewport":payload["viewport"], "points":payload.get("points",[]),
        "selected":payload.get("selected",""),
    }
    if payload.get("spanMm"):
        opts.update(span=payload["spanMm"], center=payload["centerMm"])
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=main.app),
        base_url="http://private-render",
        headers={"X-API-Key":main.API_KEY},
    ) as client:
        response = await client.post(
            "/api/render/v1/frame",
            files=files,
            data={"options":json.dumps(opts)},
        )
    envelope = response.json()
    if envelope["code"]:
        return envelope
    raw = envelope["data"]
    mapped = {**raw, "frameSeq": payload["frameSeq"]}
    for source, target in {"image":"imageBase64","layer":"layerBase64","background":"backgroundBase64","span":"spanMm","center":"centerMm","distance":"distanceMm"}.items():
        if source in mapped:
            mapped[target] = mapped.pop(source)
    if len(payload.get("points",[])) == 1:
        mapped["hit"] = {"instanceId":raw["selected"],"linkId":raw.get("linkId")} if raw.get("selected") else None
    return {"code":0,"message":"Success","data":mapped}
