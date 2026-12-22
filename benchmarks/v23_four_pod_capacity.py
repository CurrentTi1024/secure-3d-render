"""Bounded synthetic dense GLB loopback Docker benchmark; no production models."""
import base64
import concurrent.futures as cf
import http.client
import json
import math
import secrets
import statistics
import struct
import subprocess
import sys
import threading
import time
from pathlib import Path

import numpy as np


def docker(*args):
    return subprocess.check_output(["docker", *args], text=True, timeout=60).strip()


def fixture(grid=707):
    y, x = np.mgrid[0:grid+1, 0:grid+1]
    x, y = x/grid, y/grid
    vertices = np.column_stack([x.ravel(), y.ravel(), (.12*np.sin(x*13)*np.cos(y*11)).ravel()]).astype("<f4")
    a = (np.arange(grid)[:, None]*(grid+1)+np.arange(grid)).ravel()
    b, c, d = a+1, a+grid+1, a+grid+2
    ix = np.concatenate([np.column_stack([a,b,c]), np.column_stack([b,d,c])]).astype("<u4")
    vb, ib = vertices.tobytes(), ix.tobytes()
    obj = {"asset":{"version":"2.0"},"scene":0,"scenes":[{"nodes":[0]}],"nodes":[{"mesh":0}],
           "meshes":[{"primitives":[{"attributes":{"POSITION":0},"indices":1,"mode":4}]}],
           "buffers":[{"byteLength":len(vb)+len(ib)}],
           "bufferViews":[{"buffer":0,"byteOffset":0,"byteLength":len(vb),"target":34962},
                          {"buffer":0,"byteOffset":len(vb),"byteLength":len(ib),"target":34963}],
           "accessors":[{"bufferView":0,"componentType":5126,"count":len(vertices),"type":"VEC3",
                         "min":vertices.min(axis=0).tolist(),"max":vertices.max(axis=0).tolist()},
                        {"bufferView":1,"componentType":5125,"count":int(ix.size),"type":"SCALAR",
                         "min":[int(ix.min())],"max":[int(ix.max())]}]}
    js = json.dumps(obj,separators=(",",":")).encode()
    js += b" "*(-len(js)%4)
    payload = struct.pack("<I4s",len(js),b"JSON")+js+struct.pack("<I4s",len(vb)+len(ib),b"BIN\x00")+vb+ib
    return struct.pack("<4sII",b"glTF",2,12+len(payload))+payload


def request(port, token, payload, boundary):
    start=time.perf_counter()
    conn=http.client.HTTPConnection("127.0.0.1",port,timeout=40)
    try:
        conn.request("POST","/api/v1/render/frame",body=payload,headers={
            "Authorization":"Bearer "+token, "Content-Type":"multipart/form-data; boundary="+boundary})
        r=conn.getresponse()
        body=r.read(12*1024**2+1024)
        obj=json.loads(body)
        if r.status==200 and obj["code"]==0:
            if not base64.b64decode(obj["data"]["image"]).startswith(b"\x89PNG\r\n\x1a\n"):
                raise ValueError("invalid PNG")
            result="ok"
        else: result=str(r.status)+":"+str(obj["code"])
    except Exception as exc:
        result="error:"+type(exc).__name__
    finally:
        conn.close()
    return result,round(1000*(time.perf_counter()-start),2)


def health(port):
    conn=http.client.HTTPConnection("127.0.0.1",port,timeout=3)
    try:
        conn.request("GET","/health")
        r=conn.getresponse()
        return json.loads(r.read())["data"] if r.status==200 else None
    except Exception:
        return None
    finally: conn.close()


def collect(ids, stop, rows):
    while not stop.is_set():
        try:
            data=docker("stats","--no-stream","--format","{{json .}}",*ids)
            rows.extend(json.loads(s) for s in data.splitlines())
        except Exception:
            pass
        stop.wait(.5)


def run_rate(ports, token, body, boundary, ids, rate, secs):
    stats=[]; stop=threading.Event()
    t=threading.Thread(target=collect,args=(ids,stop,stats),daemon=True);t.start()
    start=time.perf_counter()
    results=[]
    with cf.ThreadPoolExecutor(max_workers=12) as pool:
        for i in range(rate*secs):
            target=start+i/rate
            time.sleep(max(0,target-time.perf_counter()))
            results.append(pool.submit(request,ports[i%len(ports)],token,body,boundary))
        actual_submit=time.perf_counter()-start
        output=[f.result() for f in results]
    elapsed=time.perf_counter()-start
    stop.set(); t.join(timeout=65)
    good=[ms for result,ms in output if result=="ok"]
    hist={}
    for key,_ in output:hist[key]=hist.get(key,0)+1
    peaks={}
    def mib(s):
        units={"B":1/2**20,"KiB":1/1024,"MiB":1,"GiB":1024}
        for u in ("KiB","MiB","GiB","B"):
            if s.strip().endswith(u):return float(s.strip()[:-len(u)])*units[u]
        return 0
    for row in stats:
        name=row["Name"]
        p=peaks.setdefault(name,{"cpu_pct":0,"memory_mib":0})
        p["cpu_pct"]=max(p["cpu_pct"],float(row["CPUPerc"].rstrip("%")))
        p["memory_mib"]=max(p["memory_mib"],mib(row["MemUsage"].split("/")[0]))
    return dict(workers=len(ports),rate=rate,requests=len(output),actual_submit_s=actual_submit,
                elapsed_s=elapsed,achieved_rps=len(good)/elapsed,counts=hist,
                p50_ms=statistics.median(good) if good else None,
                p95_ms=sorted(good)[math.ceil(.95*len(good))-1] if good else None,
                peak_sampled=peaks,stat_samples=len(stats),responses=output)


def main():
    out=Path(sys.argv[1])
    inflight=int(sys.argv[2]) if len(sys.argv)>2 else 1
    if inflight not in (1,3): raise ValueError("inflight must be 1 or 3")
    token=secrets.token_hex(24)
    boundary="wk"+secrets.token_hex(12)
    glb=fixture()
    opts=json.dumps({"nodes":[{"id":"m0","asset":"a0","position":[0,0,0],"rotation":[0,0,0]}],"view":"iso"}).encode()
    body=(f"--{boundary}\r\nContent-Disposition: form-data; name=\"options\"\r\n\r\n".encode()+opts+
          f"\r\n--{boundary}\r\nContent-Disposition: form-data; name=\"a0\"; filename=\"synthetic.glb\"\r\nContent-Type: model/gltf-binary\r\n\r\n".encode()+glb+f"\r\n--{boundary}--\r\n".encode())
    data=dict(image=docker("image","inspect","workshop-render:v2.3-local","--format","{{.Id}}"),
              triangles=2*707**2,glb_bytes=len(glb),cpu_limit=1,mem_limit_mib=1024,inflight=inflight,results=[])
    ids=[]; ports=[]; names=[]
    try:
        for i in range(4):
            name=f"wk-v23-dense-{secrets.token_hex(5)}-{i}"
            ident=docker("run","-d","--name",name,"--cpus=1","--memory=1g","--memory-swap=1g",
                         "-p","127.0.0.1::8921","-e","WORKER_TOKEN="+token,
                         "-e","OPENBLAS_NUM_THREADS=1","-e",f"WORKER_MAX_INFLIGHT={inflight}","workshop-render:v2.3-local")
            ids.append(ident); names.append(name)
            port=int(docker("port",ident,"8921/tcp").rsplit(":",1)[-1]);ports.append(port)
        deadline=time.monotonic()+90
        while time.monotonic()<deadline:
            h=[health(p) for p in ports]
            if all(v and v.get("ready") for v in h):break
            time.sleep(1)
        else:raise RuntimeError("replicas not healthy")
        data["health"]=h
        for p in ports:
            result=request(p,token,body,boundary)
            print("warmup", result,flush=True)
            if result[0]!="ok":raise RuntimeError("warmup failed")
        for num,rate in [(1,1),(4,1),(4,2),(4,3),(4,4)]:
            row=run_rate(ports[:num],token,body,boundary,ids[:num],rate,12)
            data["results"].append(row)
            out.write_text(json.dumps(data,indent=2),encoding="utf8")
            print(json.dumps({k:v for k,v in row.items() if k!="responses"}),flush=True)
            if row["counts"].get("ok",0)<.9*row["requests"] and num==4:break
            time.sleep(3)
    finally:
        data["cleanup"]=[]
        for ident,name in zip(ids,names):
            try:
                actual=docker("inspect",ident,"--format","{{.Name}}")
                if actual!="/"+name:raise RuntimeError("identity mismatch")
                status=docker("inspect",ident,"--format","{{json .State}}")
                docker("rm","-f",ident)
                data["cleanup"].append({"name":name,"state":json.loads(status),"removed":True})
            except Exception as exc:data["cleanup"].append({"name":name,"error":type(exc).__name__})
        out.write_text(json.dumps(data,indent=2),encoding="utf8")


if __name__=="__main__":main()
