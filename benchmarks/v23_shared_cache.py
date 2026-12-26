"""Actual isolated MinIO + fresh 1CPU/1GiB Render containers, synthetic only."""
import io
import json
import secrets
import ssl
import sys
import tempfile
from pathlib import Path
import time

from minio import Minio
from urllib3 import PoolManager
from v23_four_pod_capacity import docker, fixture, health
from v23_lod_capacity import body, cgroup, req

IMAGE = "workshop-render:v23-shared-proxy-local"
MINIO_IMAGE = "workshop-v2-minio:2025-10-15"


def main():
    tls = "--tls" in sys.argv
    scoped = "--scoped" in sys.argv
    suffix=secrets.token_hex(6)
    network="wk-shared-proxy-"+suffix
    bucket="workshop-render-proxy-"+suffix
    store_name="wk-proxy-minio-"+suffix
    access="localcache"+suffix
    password=secrets.token_hex(24)
    cache_access=access
    cache_password=password
    session_token=None
    signing=secrets.token_hex(32)
    containers=[]
    assets={"a":fixture(707),"b":fixture(706)}
    token=secrets.token_hex(24)
    payload,boundary=body(assets,["a","b"],True,"frame")
    report={"input_bytes":sum(map(len, assets.values())),"transport_bytes":len(payload),"samples":[]}
    temp=tempfile.TemporaryDirectory(prefix="workshop-cache-tls-")
    cert_dir=Path(temp.name)
    ca_file=cert_dir/"public.crt"
    alias="wk-proxy-alias-"+suffix
    if tls:
        docker("run","--rm","--user","0:0","-v",str(cert_dir)+":/certs",
               "--entrypoint","openssl",IMAGE,"req","-x509","-newkey","rsa:2048","-nodes",
               "-keyout","/certs/private.key","-out","/certs/public.crt","-days","1",
               "-subj","/CN="+store_name,"-addext",f"subjectAltName=DNS:{store_name},IP:127.0.0.1")
    docker("network","create",network)
    try:
        store=docker("run","-d","--name",store_name,"--network",network,"--network-alias",alias,
                     *(["-v",str(cert_dir)+":/certs:ro"] if tls else []),
                     "-p","127.0.0.1::9000","-e","MINIO_ROOT_USER="+access,
                     "-e","MINIO_ROOT_PASSWORD="+password,MINIO_IMAGE,
                     *(["--certs-dir","/certs"] if tls else []),"server","/data")
        containers.append(store)
        port=int(docker("port",store,"9000/tcp").rsplit(":",1)[-1])
        client=Minio(f"127.0.0.1:{port}",access_key=access,secret_key=password,secure=tls,
                     http_client=PoolManager(ssl_context=ssl.create_default_context(cafile=str(ca_file))) if tls else None)
        deadline=time.monotonic()+35
        while time.monotonic()<deadline:
            try:
                client.make_bucket(bucket)
                break
            except Exception:
                time.sleep(.5)
        else: raise RuntimeError("Disposable MinIO not ready")

        if scoped:
            import boto3
            from minio.error import S3Error
            client.put_object(bucket,"original-only.glb",io.BytesIO(b"synthetic sentinel"),18)
            policy={"Version":"2012-10-17","Statement":[{"Effect":"Allow",
                "Action":["s3:GetObject","s3:PutObject"],
                "Resource":[f"arn:aws:s3:::{bucket}/display-proxy/v1/*"]}]}
            scheme="https" if tls else "http"
            sts=boto3.client("sts", endpoint_url=f"{scheme}://127.0.0.1:{port}",
                             region_name="us-east-1", aws_access_key_id=access,
                             aws_secret_access_key=password, verify=str(ca_file) if tls else True)
            credentials=sts.assume_role(RoleArn="arn:aws:iam::123456789012:role/test",
                RoleSessionName="proxy-cache-test",DurationSeconds=900,Policy=json.dumps(policy))["Credentials"]
            cache_access=credentials["AccessKeyId"]
            cache_password=credentials["SecretAccessKey"]
            session_token=credentials["SessionToken"]
            bounded=Minio(f"127.0.0.1:{port}",access_key=cache_access,secret_key=cache_password,
                          session_token=session_token,secure=tls,region="us-east-1",
                          http_client=PoolManager(ssl_context=ssl.create_default_context(cafile=str(ca_file))) if tls else None)
            for operation in (
                lambda:list(bounded.list_objects(bucket)),
                lambda:bounded.get_object(bucket,"original-only.glb"),
                lambda:bounded.put_object(bucket,"original-only.glb",io.BytesIO(b"bad"),3),
            ):
                try: operation()
                except S3Error as exc: assert exc.code=="AccessDenied"
                else: raise AssertionError("Unexpected access outside cache prefix")
            report["scoped_policy"]="STS GetObject/PutObject prefix only; list and existing source-key read/write denied"
        def render(name, credential=cache_password, endpoint=store_name+":9000",
                   scope="11111111-1111-4111-8111-111111111111"):
            ident=docker("run","-d","--name","wk-proxy-"+name+"-"+suffix,"--network",network,
                         "--cpus=1","--memory=1g","--memory-swap=1g","--read-only","--tmpfs","/tmp:size=256m",
                         "--cap-drop","ALL","--security-opt","no-new-privileges","-p","127.0.0.1::8921",
                         "-e","WORKSHOP_INTERNAL_API_KEY="+token,"-e","RENDER_PROXY_CACHE_ENABLED=1",
                         "-e","RENDER_PROXY_CACHE_ENDPOINT="+endpoint,
                         "-e","RENDER_PROXY_CACHE_BUCKET="+bucket,
                         "-e","RENDER_PROXY_CACHE_ACCESS_KEY="+cache_access,
                         "-e","RENDER_PROXY_CACHE_SECRET_KEY="+credential,
                         *(["-e","RENDER_PROXY_CACHE_SESSION_TOKEN="+session_token] if session_token else []),
                         "-e","RENDER_PROXY_CACHE_HMAC_HEX="+signing,
                         *(["-v",str(ca_file)+":/cache-ca.pem:ro","-e","RENDER_PROXY_CACHE_CA_FILE=/cache-ca.pem"] if tls else
                           ["-e","RENDER_PROXY_CACHE_DISPOSABLE_TEST=1","-e","RENDER_PROXY_CACHE_INSECURE_LOCAL=1"]),
                         "-e","OPENBLAS_NUM_THREADS=1",IMAGE)
            containers.append(ident)
            port=int(docker("port",ident,"8921/tcp").rsplit(":",1)[-1])
            deadline=time.monotonic()+60
            while time.monotonic()<deadline:
                status=health(port)
                if status and status.get("ready"):break
                time.sleep(.5)
            else:raise RuntimeError("Render not ready")
            frame_payload,frame_boundary=body(assets,["a","b"],True,"frame",scope=scope)
            before=cgroup(ident); row=req(port,token,frame_payload,frame_boundary,"frame"); after=cgroup(ident)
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
            objects=list(client.list_objects(bucket,prefix="display-proxy/v1/",recursive=True))
            if len(objects)==2:break
            time.sleep(.2)
        else:raise RuntimeError("Expected two independently persisted derivatives")
        report["cache_objects"]=[obj.size for obj in objects]
        b=render("shared-hit")
        render("different-scope-cold", scope="22222222-2222-4222-8222-222222222222")
        deadline=time.monotonic()+10
        while time.monotonic()<deadline:
            scoped_objects=list(client.list_objects(bucket,prefix="display-proxy/v1/",recursive=True))
            if len(scoped_objects)==4:break
            time.sleep(.2)
        else:raise RuntimeError("Different workspace must create two independent derivatives")
        report["cross_scope_objects"]=len(scoped_objects)
        # Cache body corruption with missing/wrong HMAC. Fresh Pod must render cold.
        for obj in objects:
            data=b"bad"*16
            client.put_object(bucket,obj.object_name,io.BytesIO(data),len(data),metadata={"proxy-mac":"0"*64})
        c=render("corrupt-fallback")
        d=render("permission-fallback", credential=secrets.token_hex(24))
        e=render("offline-fallback", endpoint="127.0.0.1:9")
        if tls: render("wrong-hostname-fallback", endpoint=alias+":9000")
        print(json.dumps(report),flush=True)
    finally:
        for ident in reversed(containers):
            name=docker("inspect",ident,"--format","{{.Name}}")
            assert name.endswith("-"+suffix)
            docker("rm","-f",ident)
        docker("network","rm",network)
        temp.cleanup()


if __name__=="__main__":
    main()