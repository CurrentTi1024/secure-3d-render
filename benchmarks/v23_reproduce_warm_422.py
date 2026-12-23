
"""Reproduce recorded warm-soak 422s without production data or shared cache credentials.

One isolated Linux CPU container. Start only after the previous soak ends.
This diagnostic wrapper adds internal stack location and stage metrics without
printing model details or bearer tokens. It leaves the actual app contract
and production source unchanged. Only generated machine + approved public
vendor archives with exact SHA from the original run are accepted.
"""
from __future__ import annotations

import argparse
import hashlib
import http.client
import json
import os
import secrets
import threading
import time
import traceback
from pathlib import Path

from benchmarks.v23_four_pod_capacity import fixture

TOKEN = "warm-422-private-local-diagnostic"
CASES = {
    "fab_arm": ("machine", "arm", "gripper"),
    "fab_dog": ("machine", "dog"),
    "dual_arm": ("machine", "arm", "arm", "gripper"),
}
SAMPLES = {
    "arm": "AgileX/nero_description-0f78c9-roslayout.zip",
    "gripper": "AgileX/agx_gripper_description-91a67a-roslayout.zip",
    "dog": "Unitree/b1-84c2e0.zip",
}
FACE_COUNTS = {"machine": 999698, "arm": 256485, "gripper": 40928, "dog": 787407}


def scope_for(team):
    from uuid import UUID

    return str(UUID(int=0x11111111111141118111111111111111 + team - 1))


def stable_spec(row):
    return {k:row[k] for k in ("phase","sequence","team","pod","case","action",
                               "angle_z_deg","hip_rad","source_sha256")}


def options(spec):
    return {
        "nodes": [
            {"id":f"m{i}", "asset":name, "position":[i*1600,0,0],
             "rotation":[0,0,spec["angle_z_deg"]],
             **({"joints":{"FR_hip_joint":spec["hip_rad"]}} if name=="dog" else {})}
            for i,name in enumerate(CASES[spec["case"]])
        ],
        "rigs":[name for name in dict.fromkeys(CASES[spec["case"]]) if name!="machine"],
        "interactionProxy":True, "cacheScope":scope_for(spec["team"]),
        **({"view":"iso"} if spec["action"]=="frame" else {}),
    }


def payload(spec, assets):
    boundary = "wk"+secrets.token_hex(12)
    body = [
        f'--{boundary}\r\nContent-Disposition: form-data; name="options"\r\n\r\n'.encode()
        + json.dumps(options(spec)).encode()
    ]
    for name in dict.fromkeys(CASES[spec["case"]]):
        ext,mime = (("glb","model/gltf-binary") if name=="machine"
                    else ("zip","application/zip"))
        body.append(
            f'\r\n--{boundary}\r\nContent-Disposition: form-data; name="{name}"; filename="{name}.{ext}"\r\nContent-Type: {mime}\r\n\r\n'.encode()
            + assets[name]
        )
    body.append(f"\r\n--{boundary}--\r\n".encode())
    return b"".join(body), boundary


def request(port, spec, assets):
    body,boundary = payload(spec, assets)
    conn=http.client.HTTPConnection("127.0.0.1",port,timeout=40)
    start=time.perf_counter()
    try:
        conn.request("POST","/api/v1/render/"+spec["action"], body=body,
                     headers={"Authorization":"Bearer "+TOKEN,
                              "Content-Type":"multipart/form-data; boundary="+boundary})
        response=conn.getresponse()
        raw=response.read(12*1024**2+1024)
        obj=json.loads(raw)
        result={"http":response.status,"code":obj["code"],"message":obj["message"]}
        if response.status==200 and obj["code"]==0:
            data=obj["data"]
            result.update({k:data[k] for k in ("originalTriangles","renderedTriangles","approximate")})
            expected=sum(FACE_COUNTS[n] for n in CASES[spec["case"]])
            assert data["originalTriangles"]==expected and data["renderedTriangles"]<=1_000_000
        result["wall_s"]=time.perf_counter()-start
        return result
    finally:
        conn.close()


def error_stack(exc):
    # Avoid printing input values, credentials, or model bytes. Function/line
    # and exception class are sufficient to isolate a decoder or guard.
    chain=[]
    seen=set()
    while exc is not None and id(exc) not in seen and len(chain)<8:
        seen.add(id(exc))
        chain.append({"exception":type(exc).__name__,"stack":[
            {"file":Path(x.filename).name,"line":x.lineno,"function":x.name}
            for x in traceback.extract_tb(exc.__traceback__)
        ]})
        exc=exc.__cause__ or exc.__context__
    return chain


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixtures",type=Path,required=True)
    parser.add_argument("--original-report",type=Path,required=True)
    parser.add_argument("--original-rows",type=Path,required=True)
    parser.add_argument("--output",type=Path,required=True)
    parser.add_argument("--machine",type=Path)
    parser.add_argument("--cold-repeats",type=int,default=3)
    args=parser.parse_args()
    if not 1 <= args.cold_repeats <= 12:
        raise ValueError("bounded cold repetition 1..12")
    args.output.mkdir(parents=True,exist_ok=True)
    original=json.loads(args.original_report.read_bytes())
    rows=[json.loads(line) for line in args.original_rows.read_bytes().splitlines()]
    failures=[stable_spec(r) for r in rows if r.get("code")==422]
    assert 0 < len(failures) <= 24, "Expected bounded recorded 422 set"
    assets={"machine":args.machine.read_bytes() if args.machine else fixture(707),
            **{name:(args.fixtures/path).read_bytes() for name,path in SAMPLES.items()}}
    for name,raw in assets.items():
        expected=original["samples"]["synthetic_machine_base" if name=="machine" else name]["sha256"]
        actual=hashlib.sha256(raw).hexdigest()
        if actual!=expected:
            raise RuntimeError(f"Exact fixture SHA mismatch: {name}: {actual}")
    assert all(r["source_sha256"]==hashlib.sha256(assets["machine"]).hexdigest() for r in failures)

    os.environ.update(WORKER_TOKEN=TOKEN,RENDER_DEVICE="cpu",RENDER_PROXY_CACHE_ENABLED="0")
    import uvicorn

    from workshop_render import main as app_module
    from workshop_render.geometry import scene_budget

    events=[]
    calls=[]
    origin_lock=threading.Lock()
    def record(value):
        with origin_lock:
            events.append(value)

    old_compute=app_module.compute
    def diagnostic_compute(action,opts,payloads):
        try:
            return old_compute(action,opts,payloads)
        except Exception as exc:
            record({"stage":"compute","error":error_stack(exc)})
            raise
    app_module.compute=diagnostic_compute

    old_parse=app_module.parse_payload
    async def diagnostic_parse(request,action):
        try:
            return await old_parse(request,action)
        except Exception as exc:
            record({"stage":"parse","error":error_stack(exc)})
            raise
    app_module.parse_payload=diagnostic_parse

    old_proxy=scene_budget.proxy_model
    def proxy(raw,key,stats,cap,scope=None):
        record({"stage":"proxy-begin","cap":cap,"source_faces":stats.triangles,
                "local_hit":(scope,key,cap) in scene_budget._proxy_cache})
        try:
            output=old_proxy(raw,key,stats,cap,scope)
            record({"stage":"proxy-end","faces":scene_budget.count(output)})
            return output
        except Exception as exc:
            record({"stage":"proxy-error","error":error_stack(exc)})
            raise
    scene_budget.proxy_model=proxy

    old_simplify=scene_budget.simplify
    def simplifier(mesh,target_faces=None):
        before=len(mesh.faces)
        try:
            return old_simplify(mesh,target_faces=target_faces)
        finally:
            record({"stage":"simplify","before":before,"target":target_faces,"after":len(mesh.faces)})
    scene_budget.simplify=simplifier

    port=18924
    config=uvicorn.Config(app_module.app,host="127.0.0.1",port=port,log_level="warning")
    server=uvicorn.Server(config)
    thread=threading.Thread(target=server.run,daemon=True)
    thread.start()
    try:
        for _ in range(100):
            if server.started:
                break
            if not thread.is_alive():
                raise RuntimeError("Server failed")
            time.sleep(.1)
        else:
            raise RuntimeError("Server did not start")
        def execute(spec, mode, repetition, clear):
            if clear:
                # Calls are sequential; previous HTTP response is fully drained.
                scene_budget.clear_cache()
            with origin_lock:
                events.clear()
            result=request(port,spec,assets)
            with origin_lock:
                row={**spec,"mode":mode,"repetition":repetition,
                     **result,"events":events.copy()}
            calls.append(row)
            print(json.dumps(row),flush=True)
            (args.output/"reproduction.json").write_text(json.dumps(calls,indent=2))
        for repeat in range(args.cold_repeats):
            for spec in failures:
                execute(spec,"cold",repeat,clear=True)
                execute(spec,"warm-local-hit",repeat,clear=False)
    finally:
        server.should_exit=True
        thread.join(15)
        if thread.is_alive():
            raise RuntimeError("Server shutdown did not complete")
        metrics={}
        for key in ("memory.peak","memory.max","memory.events","cpu.stat"):
            path=Path("/sys/fs/cgroup")/key
            if path.exists():
                metrics[key]=path.read_text().strip()
        (args.output/"cgroup.json").write_text(json.dumps(metrics,indent=2))


if __name__=="__main__":
    main()
