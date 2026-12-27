"""Diagnostic only: true textured ~40MiB GLB, isolated temporary cap override."""
import io,json,secrets,struct,sys,time
from pathlib import Path
import numpy as np
from PIL import Image
from v23_four_pod_capacity import docker, fixture, health
from v23_lod_capacity import body, cgroup, req, IMAGE

def textured(n=800):
    original=fixture(n)
    jslen=struct.unpack_from("<I",original,12)[0]
    obj=json.loads(original[20:20+jslen])
    raw=original[28+jslen:]
    y,x=np.mgrid[0:n+1,0:n+1]
    uv=np.column_stack([(x/n).ravel(),(y/n).ravel()]).astype("<f4").tobytes()
    image=np.random.default_rng(20261223).integers(0,256,(2048,2048,3),dtype=np.uint8)
    out=io.BytesIO(); Image.fromarray(image).save(out,format="PNG"); png=out.getvalue()
    obj["bufferViews"] += [{"buffer":0,"byteOffset":len(raw),"byteLength":len(uv),"target":34962},
                           {"buffer":0,"byteOffset":len(raw)+len(uv),"byteLength":len(png)}]
    obj["accessors"].append({"bufferView":2,"componentType":5126,"count":(n+1)**2,"type":"VEC2"})
    primitive=obj["meshes"][0]["primitives"][0]
    primitive["attributes"]["TEXCOORD_0"]=2; primitive["material"]=0
    obj["images"]=[{"mimeType":"image/png","bufferView":3}]
    obj["textures"]=[{"source":0}]
    obj["materials"]=[{"pbrMetallicRoughness":{"baseColorTexture":{"index":0},"metallicFactor":0,"roughnessFactor":1},"doubleSided":True}]
    raw+=uv+png; obj["buffers"][0]["byteLength"]=len(raw)
    raw+=b"\0"*(-len(raw)%4)
    js=json.dumps(obj,separators=(",",":")).encode();js+=b" "*(-len(js)%4)
    payload=struct.pack("<I4s",len(js),b"JSON")+js+struct.pack("<I4s",len(raw),b"BIN\x00")+raw
    return struct.pack("<4sII",b"glTF",2,12+len(payload))+payload

def run(raw,override):
    name="wk-v23-textured-"+secrets.token_hex(5);token=secrets.token_hex(24)
    extra=["python","-c","import workshop_render.geometry.glb as g; g.MAX_BYTES=48*1024**2; import uvicorn; uvicorn.run('workshop_render.main:app',host='0.0.0.0',port=8921)"] if override else []
    ident=docker("run","-d","--name",name,"--cpus=1","--memory=1g","--memory-swap=1g",
        "-p","127.0.0.1::8921","-e","WORKSHOP_INTERNAL_API_KEY="+token,"-e","WORKER_MAX_INFLIGHT=1","-e","OPENBLAS_NUM_THREADS=1",IMAGE,*extra)
    report={"override48MiB":override,"bytes":len(raw),"triangles":2*800**2,"samples":[]}
    try:
        port=int(docker("port",ident,"8921/tcp").rsplit(":",1)[-1])
        deadline=time.monotonic()+60
        while time.monotonic()<deadline:
            if health(port):break
            time.sleep(1)
        else:raise RuntimeError("worker not ready")
        for i in range(2 if override else 1):
            p,b=body({"a0":raw},["a0"],True,"frame"); pre=cgroup(ident)
            row=req(port,token,p,b,"frame")
            after=cgroup(ident)
            row.update(core_s=(after["cpu_usec"]-pre["cpu_usec"])/1e6,memory_peak_mib=after["memory_peak"]/2**20,process_rss_peak_mib=after["rss_hwm_kib"]/1024)
            report["samples"].append(row);print(row,flush=True)
            if row["code"]!=0:break
    except Exception as exc: report["failure"]=type(exc).__name__+": "+str(exc)
    finally:
        assert docker("inspect",ident,"--format","{{.Name}}")=="/"+name
        report["container_state"]=json.loads(docker("inspect",ident,"--format","{{json .State}}"))
        docker("rm","-f",ident)
    return report
def main():
    raw=textured()
    print("valid textured fixture bytes",len(raw),flush=True)
    assert 32*2**20<len(raw)<48*2**20
    data=[]
    for override in (False,True):
        data.append(run(raw,override)); Path(sys.argv[1]).write_text(json.dumps(data,indent=2),encoding="utf8")
        print(json.dumps(data[-1]),flush=True)
if __name__=="__main__":main()
