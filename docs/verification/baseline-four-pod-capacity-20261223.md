# Historical four-replica dense scene capacity evidence (Windows Docker, 2026-12-23)

**僅供原始測量與重現；不作現行版本設計／配置。新基線見 [V2.4 2GiB 容量](render-2g-capacity-20261224.md) 與 [現行設計](../design.md)。**
**Failed production gate at 4 RPS. Do not infer an SLA.** Run date 2026-12-23, host Intel i5-12400F 6 physical cores/12 logical; Docker Linux engine, CPU renderer llvmpipe, image workshop-render:v2.3-local sha256:3fe2d9dd09d0b64701c10991c9dc08de526b04f89f83a0ee17bbc32d47625981. Four isolated containers, hard 1 CPU, 1 GiB RAM, 1 GiB memory+swap total, default WORKER_MAX_INFLIGHT=3; only loopback-published random ports, independent synthetic token. Synthetic wavy mesh: 999,698 triangles, 18,012,172 bytes (~17.18 MiB); repeated cold parse/HTTP multipart POST /api/v1/render/frame, validate code=0 and PNG signature. Each rate phase 12 seconds fixed arrival, round robin, completion drain included. Memory/CPU sampled by docker stats, not exact high-watermark; p50/p95 of **successful responses only**. No enterprise storage, AI, PG, browser, ingress, K8s scheduling/throttling or sustained soak included.

| Replicas | Offered RPS | OK / attempts | Completed success RPS | p50 ms | p95 ms | max sampled CPU %/replica | max sampled memory MiB/replica |
|---:|---:|---:|---:|---:|---:|---:|---:|
|1|1|12/12|0.994|844|1,068|82.1|511.0|
|4|1|12/12|1.013|899|1,347|77.0|515.5|
|4|2|24/24|1.931|950|1,275|82.8|514.0|
|4|3|36/36|2.680|1,291|2,432|98.4|866.0|
|4|4|36/48|2.502|2,408|4,644|102.6|1,007.0|

4 RPS errors: 5 HTTP503, 6 remote disconnect, 1 connection reset. Three of four containers reported Docker OOMKilled=true and exit 137, the fourth remained healthy/running at inspection. All four isolated test containers were removed using verified ID/name. Existing PG/MinIO containers unaffected. This is a visible resource-exhaustion failure, not controlled backpressure.

For a first conservative capacity budget, let N=4 and C be mean CPU-seconds per request (not directly measured here). RPS at utilization U is N*CPU_limit*U/C. Earlier single logical CPU Linux measurements ~0.768 core-s/request imply 4*1*0.6/0.768=3.125 RPS CPU-only, but this Windows measurement shows memory/queue tail invalidates that as an admission target. At 0.4 aggregate actually guaranteed cores and 60% headroom the same estimate is 0.313 RPS, not 3.125. CPU requests are reservations, limits ceilings; availability depends on actual cluster. Use at most 2 RPS short-test starting hypothesis until retested; 3 RPS already saturated with 866 MiB sampled. Recommend one inflight request per 1 GiB worker, deterministic admission HTTP503/Retry-After, frontend stale-frame coalescing, and repeat fixed arrival, burst, and long soak across actual target Pods including distinct 1.5M and mixed assets. No blanket mesh or concurrency SLA.

Reproduce from Render repo with local NumPy and Docker image:
python benchmarks/v23_four_pod_capacity.py capacity-result.json

The script starts four synthetic isolated containers, verifies PNG, records full outcomes and removes only its own container ids. No remote pushes or private assets.
## Mitigation repeat: explicit WORKER_MAX_INFLIGHT=1

Same original image, synthetic mesh, hard CPU/memory limits and workload; changed only the admission setting.

| Replicas | Offered RPS | OK / attempts | HTTP503 | Success RPS | p50 ms | p95 ms | max sampled CPU % | max sampled memory MiB |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|
|1|1|12/12|0|0.979|806|1,259|81.7|509.9|
|4|1|12/12|0|1.008|881|1,330|53.5|566.0|
|4|2|24/24|0|1.934|906|1,108|83.5|588.4|
|4|3|34/36|2|2.663|1,088|1,370|98.6|603.8|
|4|4|25/48|23|1.934|1,204|1,550|96.0|620.8|

Zero OOM kills, zero network resets or disconnects; all four containers remained running when inspected after overload, then removed by verified ID. All failures were controlled busy HTTP503. This demonstrates memory isolation/backpressure works for the tested input and limited interval, not generalized capacity for arbitrary meshes. 4 RPS is **not** sustainable with this dense input and four replicas; 2 RPS is the no-rejection observed starting point. Need adaptive model proxies, higher-fidelity bounded rendering and target Pod/soak validation before declaring production readiness.

Repeat benchmark with last CLI argument 1 (default) or 3 (original failure; isolated test only):
python benchmarks/v23_four_pod_capacity.py capacity-result.json 1
## Adaptive LOD: final source + existing dependency image

A clean Dockerfile rebuild failed partway through Debian mirror apt downloads (network outage). Actual benchmark-only image derived from original dependency image with byte-identical requirements-prod.txt, overlaying the latest current /app/src and setting inflight=1 / OPENBLAS_NUM_THREADS=1. Tag workshop-render:v23-lod-final-20261223, manifest digest sha256:311ccb81ea983da384630d440bf79e5f800da166394e59eda5ea7fb501ac793f; direct import confirms visible original scene cap=3M, display=1M. This is not a clean release-image build.

Each case has dedicated 1CPU/1GiB/no extra swap container, one cold plus three warm requests. Full multipart upload, real llvmpipe, PNGs validated. p95 is nearest-rank/max of three warm samples, **not a robust percentile estimate**. CPU is cgroup usage delta; memory.peak and process VmHWM are different accounting scopes; report both. Source cap 1.5M display only; for >1M per source target <=750k. Three distinct/repeated objects must obey total cap and texture constraints. Exact scene/pick/measure/export cannot invoke approximated geometry.

| Model mix/action | Original -> rendered faces | Cold ms / core-s | Warm p50 / p95 ms | Mean warm core-s | Cgroup peak / process HWM MiB |
|---|---:|---:|---:|---:|---:|
|1 large / frame|1,499,912 -> 750,000|6308 / 6.314|871 / 933|0.878|607 / 803|
|1 large / six|1,499,912 -> 750,000|6543 / 6.544|1261 / 1305|1.220|608 / 792|
|2 distinct / frame|1,996,570 -> 999,998|7414 / 7.354|1076 / 1097|1.013|521 / 721|
|2 distinct / six|1,996,570 -> 999,998|8660 / 8.626|1561 / 1791|1.540|543 / 735|
|3 shared / frame|2,999,094 -> 999,996|4568 / 4.587|544 / 585|0.523|423 / 613|
|3 shared / six|2,999,094 -> 999,996|5134 / 5.105|1093 / 1319|1.037|423 / 614|

24/24 successful display calls, all six exact requests above current exact cap returned controlled business422; six isolated workers all alive, no OOM and removed after verified ID/name check. Preview dimensions remain original-authoritative: [1000,1000,239.9998], [2100,1000,239.9999], [3200,1000,239.9999] mm comparable to analytic synthetic dimensions (axis error <0.001mm). Quality gate bounds local AABB and sampled surface displacement at 0.5% original diagonal, **not a global Hausdorff guarantee**, actual numerical sampled deviation not exposed in HTTP. Complex thin topology or textures may reject. This test did not certify vendor model geometry fidelity.

CPU-only warm 60%-utilization theoretical budget: four cores x0.6 /1.013 ~=2.37 RPS two distinct, /0.523 ~=4.59 RPS three shared; cold 2-distinct ~0.33 RPS, warm six previews two distinct ~1.56 RPS. Actual guaranteed aggregate 0.4 cores gives one-tenth those figures. Cache miss upon pose/cap/salience changes, source mutation or different replicas invalidates warm expectations. One inflight per worker, independent backpressure and front-end latest-frame coalescing required. Recommend 2 RPS dense steady baseline, 3M original visible only as display policy under 1M proxy, 1.5M/source display only, exact scene 1.5M total and exact source 1M until safe validation. Consider cold preprocessing/admission control and higher memory limit after measuring target Pods.

### Textured size diagnostic (not production cap authorization)

Synthetic legitimate GLB with 1,280,000 faces, UV mapping and random RGB 2048x2048 PNG, total 40,792,916 bytes (38.9 MiB; no padding). Standard 32MiB production cap refused business422 in 430ms, cgroup peak186MiB, RSS345MiB; no OOM. Separate throwaway container temporarily sets GLB MAX_BYTES=48MiB in Python before app import solely for diagnostic. Same actual source and 1CPU/1GiB. Returned valid PNG, 1.28M -> 750k faces: cold 5427ms/core5.404, warm 1397ms/core1.073, cgroup peak552MiB/RSS752MiB; no OOM. Two samples do not justify a raised cap: keep current production 32MiB, test diverse large/decoded textures and align all API, upload, storage and Render limits before revising.

Use benchmark overlay image noted above:
python benchmarks/v23_lod_capacity.py capacity-result-lod-final.json
python benchmarks/v23_textured_capacity_diagnostic.py capacity-result-textured.json

All test-only containers removed. No production code was monkeypatched persistently; no remote pushes. Lower proxy target comparisons were not run; sustained four-replica measurements follow.
## Sustained four-replica load: 2 distinct dense sources (final LOD image)

Each worker independently warmed once (cold about 7–9s), then fixed arrival rate round-robin, same multipart approximately 34.31 MiB / 1,996,570 original faces -> 999,998 display faces. Success validates actual PNG. Dedicated 1CPU/1GiB/inflight=1 containers; drain time included in achieved rate. P50/P95 include only successful requests. The new 90s test supersedes the short-run 2 RPS starting hypothesis for this harder sustained workload.

| Offered RPS / period | OK / requests | Busy HTTP503 | Success RPS | P50/P95 ms | Aggregate CPU core-s | Peak cgroup/RSS MiB |
|---|---:|---:|---:|---:|---:|---:|
|1 / 60s|60/60|0|0.996|1165 / 1509|71.160|556 / 726|
|2 / 90s|152/180|28|1.670|1634 / 2664|239.218|580 / 745|

No connection reset/disconnect or OOM; all eight workers stayed running before verified removal. One-RPS per-Pod CPU-seconds 18.24,17.71,17.80,17.42; two-RPS 62.18,59.55,62.96,54.53. CPU sampled peaks 100.08% and 102.27%, respectively; sampled peak % isn't sustained mean. **1 RPS zero-reject is the demonstrated conservative dense LOD baseline; 2 RPS fails the no-rejection objective (15.6% controlled busy)**. Do not report a production SLA on this short test.

Capacity planning: offered RPS = 75 teams * active-team fraction * active editors/team * render requests/editor/s (after coalescing/debouncing). Examples: 2% teams active * 1 editor * 0.5 req/s = 0.75 RPS; 5% * 1 * 0.5 = 1.875 RPS; 10% * 2 * 0.5 = 7.5 RPS. Actual demand needs telemetry. Average cgroup CPU cost including rejected overhead = 71.160/60=1.186 core-s per success at one RPS and 239.218/152=1.574 at two RPS. Nominal capacity at 60% utilization = actual allocated cores*0.6 / cost. With four actual CPU cores, 2.024 RPS (low-load cost) or 1.525 RPS (higher load cost); with only 0.4 aggregate reserved core the estimates are 0.202 and 0.152 RPS. The observed contention/backpressure means arithmetic is a sizing estimate, NOT a replacement for actual measured 1 RPS no-reject. Kubernetes request 0.1 vs limit 1 CPU per Pod: request is reservation while limit caps; four cores might not be available under contention. Request resource proportional to observed 1.186+ core-s per dense frame; raise guaranteed CPU and add replicas to meet larger load. Maintain one inflight per 1GiB Pod or request more memory and validate, especially larger source-byte/face or texture limits. Cold simplification ~7–9 core-s per worker, so mixed new models lower throughput. Faster warm 3-shared results cannot be generalized to all scenes.

Reproduce:
python benchmarks/v23_lod_soak.py capacity-result-lod-soak.json 90 2
python benchmarks/v23_lod_soak.py capacity-result-lod-soak-1rps.json 60 1

All capacity scripts are synthetic and local-only, no CAD source disclosure or remote side effects.
2026-12-23 follow-up: real vendor URDF + synthetic million-face GLB four-replica mixed load (four independent workspaces) no longer supports 1 RPS as a no-rejection baseline. See [mixed vendor capacity and raw evidence](baseline-mixed-vendor-capacity-20261223.md). Do not overwrite the synthetic historical results above; the mixed workload is a materially different and harder case.