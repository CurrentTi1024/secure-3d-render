"""Actual isolated MinIO + fresh 1CPU/1GiB Render containers, synthetic only."""
import io
import json
import secrets
import time

from minio import Minio
from v23_four_pod_capacity import docker, fixture, health
from v23_lod_capacity import body, cgroup, req

IMAGE = "workshop-render:v23-shared-proxy-local"
MINIO_IMAGE = "workshop-v2-minio:2025-10-15"


def main():
    suffix=secrets.token_hex(6)
    network="wk-shared-proxy-"+suffix
    bucket="workshop-render-proxy-"+suffix
    store_name="wk-proxy-minio-"+suffix
    access="localcache"+suffix
    password=secrets.token_hex(24)
    signing=secrets.token_hex(32)
    containers=[]
    assets={"a":fixture(707),"b":fixture(706)}
    token=secrets.token_hex(24)
    payload,boundary=body(assets,["a","b"],True,"frame")
    report={"input_bytes":sum(map(len, assets.values())),"transport_bytes":len(payload),"samples":[]}
    docker("network","create",network)
    try:
        store=docker("run","-d","--name",store_name,"--network",network,
                     "-p","127.0.0.1::9000","-e","MINIO_ROOT_USER="+access,
                     "-e","MINIO_ROOT_PASSWORD="+password,MINIO_IMAGE,"server","/data")
        containers.append(store)
        port=int(docker("port",store,"9000/tcp").rsplit(":",1)[-1])
        client=Minio(f"127.0.0.1:{port}",access_key=access,secret_key=password,secure=False)
        deadline=time.monotonic()+35
        while time.monotonic()<deadline:
            try:
                client.make_bucket(bucket)
                break
            except Exception:
                time.sleep(.5)
        else: raise RuntimeError("Disposable MinIO not ready")

        def render(name, credential=password, endpoint=store_name+":9000"):
            ident=docker("run","-d","--name","wk-proxy-"+name+"-"+suffix,"--network",network,
                         "--cpus=1","--memory=1g","--memory-swap=1g","--read-only","--tmpfs","/tmp:size=256m",
                         "--cap-drop","ALL","--security-opt","no-new-privileges","-p","127.0.0.1::8921",
                         "-e","WORKER_TOKEN="+token,"-e","RENDER_PROXY_CACHE_ENABLED=1",
                         "-e","RENDER_PROXY_CACHE_ENDPOINT="+endpoint,
                         "-e","RENDER_PROXY_CACHE_BUCKET="+bucket,
                         "-e","RENDER_PROXY_CACHE_ACCESS_KEY="+access,
                         "-e","RENDER_PROXY_CACHE_SECRET_KEY="+credential,
                         "-e","RENDER_PROXY_CACHE_HMAC_HEX="+signing,
                         "-e","RENDER_PROXY_CACHE_INSECURE_LOCAL=1","-e","OPENBLAS_NUM_THREADS=1",IMAGE)
            containers.append(ident)
            port=int(docker("port",ident,"8921/tcp").rsplit(":",1)[-1])
            deadline=time.monotonic()+60
            while time.monotonic()<deadline:
                status=health(port)
                if status and status.get("ready"):break
                time.sleep(.5)
            else:raise RuntimeError("Render not ready")
            before=cgroup(ident); row=req(port,token,payload,boundary,"frame"); after=cgroup(ident)
            row.update(label=name,core_s=(after["cpu_usec"]-before["cpu_usec"])/1e6,
                       memory_peak_mib=after["memory_peak"]/2**20,
                       process_rss_peak_mib=after["rss_hwm_kib"]/1024)
            state=json.loads(docker("inspect",ident,"--format","{{json .State}}"))
            assert row["http"]==200 and row["code"]==0 and row["approximate"], row
            assert not state["OOMKilled"]
            print(json.dumps(row),flush=True); report["samples"].append(row)
            return ident

        a=render("cold")
        deadline=time.monotonic()+10
        while time.monotonic()<deadline:
            objects=list(client.list_objects(bucket,recursive=True))
            if len(objects)==2:break
            time.sleep(.2)
        else:raise RuntimeError("Expected two independently persisted derivatives")
        report["cache_objects"]=[obj.size for obj in objects]
        b=render("shared-hit")
        # Cache body corruption with missing/wrong HMAC. Fresh Pod must render cold.
        for obj in objects:
            data=b"bad"*16
            client.put_object(bucket,obj.object_name,io.BytesIO(data),len(data),metadata={"proxy-mac":"0"*64})
        c=render("corrupt-fallback")
        d=render("permission-fallback", credential=secrets.token_hex(24))
        e=render("offline-fallback", endpoint="127.0.0.1:9")
        print(json.dumps(report),flush=True)
    finally:
        for ident in reversed(containers):
            name=docker("inspect",ident,"--format","{{.Name}}")
            assert name.endswith("-"+suffix)
            docker("rm","-f",ident)
        docker("network","rm",network)


if __name__=="__main__":
    main()