"""Synthetic interaction LOD on real 1CPU/1GiB Docker Render, isolated per case."""
import base64
import http.client
import json
import secrets
import statistics
import sys
import time
from pathlib import Path
from v23_four_pod_capacity import docker, fixture, health

IMAGE="workshop-render:v23-lod-final-20261223"


def body(assets,aliases,proxy,action,scope="11111111-1111-4111-8111-111111111111"):
    boundary="wk"+secrets.token_hex(12)
    options={"nodes":[{"id":f"m{i}","asset":a,"position":[i*1100,0,0],"rotation":[0,0,0]} for i,a in enumerate(aliases)]}
    if action=="frame": options["view"]="iso"
    if proxy:
        options["interactionProxy"]=True
        options["cacheScope"]=scope
    parts=[f'--{boundary}\r\nContent-Disposition: form-data; name="options"\r\n\r\n'.encode()+json.dumps(options).encode()]
    for key,v in assets.items():
        parts.append(f'\r\n--{boundary}\r\nContent-Disposition: form-data; name="{key}"; filename="synthetic.glb"\r\nContent-Type: model/gltf-binary\r\n\r\n'.encode()+v)
    parts.append(f"\r\n--{boundary}--\r\n".encode())
    return b"".join(parts),boundary


def cgroup(ident):
    raw=docker("exec",ident,"sh","-c","cat /sys/fs/cgroup/cpu.stat; cat /sys/fs/cgroup/memory.current; cat /sys/fs/cgroup/memory.peak; grep VmHWM /proc/1/status")
    rows=raw.splitlines()
    return dict(cpu_usec=int(next(v.split()[1] for v in rows if v.startswith("usage_usec "))),
                memory_current=int(rows[-3]),memory_peak=int(rows[-2]),rss_hwm_kib=int(rows[-1].split()[1]))


def req(port,token,payload,boundary,action,*,extra_headers=None):
    start=time.perf_counter()
    conn=http.client.HTTPConnection("127.0.0.1",port,timeout=90)
    try:
        conn.request("POST","/api/v1/render/"+action,body=payload,headers={
            "Authorization":"Bearer "+token,"Content-Type":"multipart/form-data; boundary="+boundary,**(extra_headers or {})})
        r=conn.getresponse(); obj=json.loads(r.read(12*1024**2+1024)); elapsed=1000*(time.perf_counter()-start)
        data=obj.get("data") or {}
        if r.status==200 and obj["code"]==0:
            pictures=[data["image"]] if action=="frame" else list(data["views"].values())
            assert len(pictures)==(1 if action=="frame" else 6)
            assert all(base64.b64decode(p).startswith(b"\x89PNG\r\n\x1a\n") for p in pictures)
        return {"http":r.status,"code":obj["code"],"message":obj.get("message"),"wall_ms":elapsed,
                **{k:data[k] for k in ("approximate","originalTriangles","renderedTriangles","dimensionsMm") if k in data}}
    finally:conn.close()


def case(name,assets,aliases,expected,action="frame"):
    token=secrets.token_hex(24); cn="wk-v23-lod-"+secrets.token_hex(6)
    ident=docker("run","-d","--name",cn,"--cpus=1","--memory=1g","--memory-swap=1g",
                 "-p","127.0.0.1::8921","-e","WORKER_TOKEN="+token,"-e","WORKER_MAX_INFLIGHT=1",
                 "-e","OPENBLAS_NUM_THREADS=1",IMAGE)
    report={"case":name,"mesh_bytes":sum(map(len,assets.values())),"instances":len(aliases),"samples":[]}
    try:
        port=int(docker("port",ident,"8921/tcp").rsplit(":",1)[-1]); deadline=time.monotonic()+90
        while time.monotonic()<deadline:
            status=health(port)
            if status and status.get("ready"):break
            time.sleep(1)
        else:raise RuntimeError("worker not ready")
        report["health"]=status
        for j in range(4):
            payload,boundary=body(assets,aliases,True,action)
            before=cgroup(ident); row=req(port,token,payload,boundary,action); after=cgroup(ident)
            row.update(core_s=(after["cpu_usec"]-before["cpu_usec"])/1e6,memory_peak_mib=after["memory_peak"]/2**20,
                       process_rss_peak_mib=after["rss_hwm_kib"]/1024)
            report["samples"].append(row)
            assert row["http"]==200 and row["code"]==0 and row["approximate"] is True
            assert row["originalTriangles"]==expected and 0<row["renderedTriangles"]<=1_000_000
            print(name,j,row,flush=True)
        warm=[r["wall_ms"] for r in report["samples"][1:]]
        report["warm_p50_ms"]=statistics.median(warm); report["warm_p95_ms"]=max(warm)
        # Full fidelity must reject over-limit scene, never silently show proxy.
        p,b=body(assets,aliases,False,action)
        report["exact"]=req(port,token,p,b,action)
        assert report["exact"]["code"]==422,report["exact"]
    except Exception as exc:
        report["failure"]=type(exc).__name__+": "+str(exc)
    finally:
        actual=docker("inspect",ident,"--format","{{.Name}}")
        assert actual=="/"+cn
        report["container_state"]=json.loads(docker("inspect",ident,"--format","{{json .State}}"))
        docker("rm","-f",ident)
    return report


def main():
    out=Path(sys.argv[1]); a=fixture(707); b=fixture(706); c=fixture(866)
    report={"image":docker("image","inspect",IMAGE,"--format","{{.Id}}"),"cases":[]}
    for name,models,aliases,expected in (
        ("1-large",{"a0":c},["a0"],2*866**2),
        ("2-distinct",{"a0":a,"a1":b},["a0","a1"],2*707**2+2*706**2),
        ("3-shared",{"a0":a},["a0"]*3,6*707**2)):
        for action in ("frame","preview-six"):
            row=case(name+"-"+action,models,aliases,expected,action)
            report["cases"].append(row);out.write_text(json.dumps(report,indent=2),encoding="utf8")
            print(json.dumps(row),flush=True)
            if row.get("failure") or row["container_state"]["OOMKilled"]:break
        if row.get("failure") or row["container_state"]["OOMKilled"]:break


if __name__=="__main__":main()
