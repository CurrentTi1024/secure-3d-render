"""Four replica warm LOD fixed-arrival sustained pressure."""
import json,secrets,sys,time
from pathlib import Path
from v23_four_pod_capacity import docker, fixture, health,run_rate
from v23_lod_capacity import body,req,cgroup,IMAGE

def main():
    out=Path(sys.argv[1]);secs=int(sys.argv[2]) if len(sys.argv)>2 else 90
    assert 60<=secs<=90
    rate=int(sys.argv[3]) if len(sys.argv)>3 else 2
    assert rate in (1,2)
    raw={"a0":fixture(707),"a1":fixture(706)};data,b=body(raw,["a0","a1"],True,"frame")
    token=secrets.token_hex(24);items=[]
    report={"image":docker("image","inspect",IMAGE,"--format","{{.Id}}"),
            "originalTriangles":1996570,"warmups":[]}
    try:
        for i in range(4):
            name="wk-v23-lod-soak-"+secrets.token_hex(4)
            ident=docker("run","-d","--name",name,"--cpus=1","--memory=1g","--memory-swap=1g",
                "-p","127.0.0.1::8921","-e","WORKSHOP_INTERNAL_API_KEY="+token,"-e","WORKER_MAX_INFLIGHT=1",
                "-e","OPENBLAS_NUM_THREADS=1",IMAGE)
            items.append((ident,name))
        ports=[int(docker("port",ident,"8921/tcp").rsplit(":",1)[-1]) for ident,_ in items]
        deadline=time.monotonic()+90
        while time.monotonic()<deadline:
            if all(health(p) for p in ports):break
            time.sleep(1)
        else:raise RuntimeError("workers not ready")
        for p in ports:
            row=req(p,token,data,b,"frame"); report["warmups"].append(row);print("warmup",row,flush=True)
            assert row["code"]==0 and row.get("approximate") and row["renderedTriangles"]<=1_000_000
        ids=[i for i,_ in items]; before=[cgroup(i) for i in ids]
        row=run_rate(ports,token,data,b,ids,rate,secs);report["result"]=row
        after=[cgroup(i) for i in ids]
        report["cgroups"]=[{"core_s":(y["cpu_usec"]-x["cpu_usec"])/1e6,"memory_peak_mib":y["memory_peak"]/2**20,"rss_hwm_mib":y["rss_hwm_kib"]/1024} for x,y in zip(before,after)]
        print(json.dumps({k:v for k,v in row.items() if k!="responses"}),flush=True)
    finally:
        report["cleanup"]=[]
        for ident,name in items:
            assert docker("inspect",ident,"--format","{{.Name}}")=="/"+name
            state=json.loads(docker("inspect",ident,"--format","{{json .State}}"));docker("rm","-f",ident)
            report["cleanup"].append({"name":name,"state":state,"removed":True})
        out.write_text(json.dumps(report,indent=2),encoding="utf8")
    print(json.dumps(report["cgroups"]),flush=True)

if __name__=="__main__":main()
