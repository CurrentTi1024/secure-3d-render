# V2.4 G5 scoped dense CPU evidence

Date: 2026-12-24 UTC+08. Exact Render implementation candidate
0de9be9a8244cedc310a18b0d3792e920a786b5c. Windows host Intel Core
i5-12400F (6 physical / 12 logical cores), Linux amd64 Docker engine 29.6.2,
actual worker health backend llvmpipe (CPU). Offline image
workshop-render:v24-g5-0de9be9-local manifest
sha256:d9e941cbac90891936358ca0eb85bb3d1792e384c752545f7faf715f8f24d2dc
over cached dependency image
workshop-render:v23-mixed-opt-local sha256:48247a7b1a3cead371de2a82bb6fc1c9c92480925978297af156ee95ea7357cb.
The current source was copied into that image; this is not clean registry/release image validation.

## Fixed-arrival dense baseline

Four dedicated worker containers, each hard limit 1 CPU, 1024 MiB RAM
and equal memory+swap cap, one inflight, strict asset SHA256/size validation
enabled, one artificial cache scope, same two distinct synthetic GLB sources
as the previous V2.3 four-replica dense LOD test. Source counts 999,698 and
996,872 triangles; total 1,996,570. Source bytes 35,973,452; multipart
35,974,339 bytes (~34.31 MiB). Each worker was independently warmed once:
6.66--7.32s cold. Every successful request validated full 1000x700 PNG
decode/CRC via Pillow Image.verify, actual original count and approximation
flag, rendered count 983,040. No user or company model. No shared proxy
cache, browser, upstream API, PG/MinIO, K8s ingress or real GPU in this run.

| Offered | Valid PNG / attempts | HTTP503/code503 | Success RPS | p50/p95 ms | Aggregate CPU core-s | max cgroup peak / RSS HWM MiB |
|---|---:|---:|---:|---:|---:|---:|
| 1 RPS x 60s | 60/60 | 0 | 0.998 | 1067 / 1444 | 63.088 | 1024.0 / 740.7 |
| 2 RPS x 90s | 177/180 | 3 | 1.954 | 1223 / 1856 | 209.262 | 1024.0 / 837.4 |

Percentiles use only successes, achieved rates include final drain. Cgroup
CPU usage is the interval delta; memory.peak and VmHWM are cumulative per
container (include cold warmup and previous phases) and have different
accounting scopes. Raw phase 2 records HTTP503 envelopes but not the
message/headers, so the rejection subtype is not asserted. No other HTTP
or transport failures, invalid PNG, resets, process restart, or OOM kill
observed. All four containers were running at final inspection and removed
by verified name/ID. Phase 1 cgroup peak touched 1GiB on one replica, so
**there is no demonstrated memory headroom**. 1 RPS was zero-reject for
this bounded synthetic warm scope only; 2 RPS had 1.7% 503 and is not a
zero-reject result. A lower baseline for mixed public URDF and synthetic
dense GLB was observed in V2.3 (see baseline-mixed-vendor-capacity-20261223.md); this
synthetic two-GLB experiment does not supersede that workload.

CPU cost including rejected overhead: 63.088/60 = 1.051 core-s/success
at 1 RPS and 209.262/177 = 1.182 core-s/success at 2 RPS.
At 60% utilization, four actually allocated cores give arithmetic
estimates 2.28 and 2.03 RPS respectively, not observed SLA; 0.4 guaranteed
cores give 0.228 and 0.203 RPS. Do not count a 100m request as one
guaranteed core. Retain one inflight and existing face/byte caps.
Recommend testing 2GiB per replica and realistic multi-team mixed
cold/warm inputs, actual target Kubernetes resource reservations,
controlled burst and longer soak. 2GiB was **not measured in this run**.
No claim of 2GiB speedup, production SLA or GPU performance.

## Real native compute timeout / readiness

Separate isolated CPU container at same image; injected 50ms compute
timeout and 200ms native stall deadline (test-only, not recommended production
configuration). Real dense native LOD request returns HTTP503 'Render compute
timed out' at 346ms total, no asset-integrity marker. While CPU native work
continues, health returns 503 'Render worker not ready', a new request
returns 503 'Render worker busy'. Health recovers to llvmpipe after native
completion. OOMKilled=false and verified removal. This validates retained
compute admission, readiness and distinct retry signal on slow native work,
not a permanently hung C++ process restart or physical client disconnect.
The native cancel unit test additionally verifies canceled await does not
release native capacity; target supervisor and long soak still required.

## Reproduce

The cached base image must be present locally. Offline overlay, no push:

    FROM workshop-render:v23-mixed-opt-local
    WORKDIR /app
    COPY src /app/src
    ENV RENDER_DEVICE=cpu WORKER_MAX_INFLIGHT=1 WORKER_HARD_EXIT_ON_STALL=1 RENDER_REQUIRE_ASSET_INTEGRITY=1 OPENBLAS_NUM_THREADS=1
    USER 10001:10001
    CMD ["python", "-m", "uvicorn", "workshop_render.main:app", "--host", "0.0.0.0", "--port", "8921", "--timeout-graceful-shutdown", "15"]

Build only from the exact candidate source using docker build --network none
and a disposable local image tag. With local NumPy/Pillow and Docker:

    python benchmarks/v24_dense_capacity.py new-capacity.json --image workshop-render:v24-g5-0de9be9-local --render-commit 0de9be9a8244cedc310a18b0d3792e920a786b5c
    python benchmarks/v24_native_timeout_probe.py new-timeout.json --image workshop-render:v24-g5-0de9be9-local

Raw records: ../performance/v24-g5-dense-two-source.json and
../performance/v24-g5-native-timeout.json. They contain no assets or tokens.
Benchmark uses the equivalent inline harness that was later persisted as
v24_dense_capacity.py; strict integrity/inflight explicitly set in the
persisted reproduction. The runtime candidate is unchanged by this evidence.
