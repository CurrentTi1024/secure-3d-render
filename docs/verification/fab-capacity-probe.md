# Fab environment capacity diagnostic (R03 / R09 / R10)

## What this diagnostic proves, and what it does not

The historical main 24-instance ceiling is an admission/transport boundary, not a measured
performance cliff. This independent tool measures the native work of 8, 24, 25,
48 and 96 instances without changing that ceiling in any product source. In the
native lower-layer cases, an instance count above the deployed limit demonstrates
only the cost of the underlying algorithm/raster path. The separate private-ASGI
case exercises production route validation unchanged, so a low-layer success
cannot accidentally be promoted to route acceptance.

The goal is comparing measured costs at the **same approximately 300k original
triangle workload**, not putting triangle counts in the ordinary UI. Actual
display budget remains the existing 1M limit. Source size, object count, texture
and decoded vertex/material/visual budgets, native articulation, CPU and memory
are different resource dimensions. The 64MiB private source payload guard is
not a per-instance charge or a triangle-count conversion factor.

## Run on an isolated Linux Render development host

Install the repository's usual render/test requirements (VTK, NumPy, trimesh,
Pillow, httpx). Do not run this diagnostic against a company's persistent data,
network, MinIO credentials or deployed Render endpoint. No listener or network
service is started. The tool uses only generated grids and the already tracked
public KUKA archive/license. It verifies llvmpipe explicitly. It launches one fresh
subprocess per case, pins that subprocess to one available CPU, disables remote
proxy cache, and uses a per-child timeout plus sampled RSS watchdog. This protects
the development host but is not a container memory hard limit: for production
qualification use actual isolated cgroup resource limits too.

From Render root:

```bash
PYTHONPATH=src:. python -B -m benchmarks.fab_capacity_probe \
  /tmp/fab-capacity-unique-report.json --warm-samples 3 --density --expected-cap 48
```

Use a new output filename each time; the tool refuses to overwrite an existing
report. It exits nonzero if an unexpected case fails, preserving the structured
outcomes and diagnostics. The candidate boundary can be checked independently
**after** the API/Render candidate is actually integrated (this parameter is an
assertion, not an override of product validation):

```bash
PYTHONPATH=src:. python -B -m benchmarks.fab_capacity_probe \
  /tmp/fab-candidate-route-unique-report.json --contract-only --expected-cap 48
```

On the original 24-instance version this second command must fail. On the coordinated Render feature candidate it checks 48 (its default) and 49; that remains a private Render check, not an API/MinIO/Frontend integration pass. A quick smoke
run can select fewer cases, e.g. `--nodes 8 48 --modes shared mixed-distinct
--warm-samples 1 --density`. A higher-density sensitivity run may use
`--faces 1000000` or `--faces 3000000`; do not infer support if the unchanged
material/geometry/display limits reject it.

## Matrix and measurements

| Phase | Workload | Assertions |
|---|---|---|
| Fixed-complexity shared | Same GLB reused, 8/24/25/48/96 | Per-instance accounting, genuinely one source, real composite and selected layer/background PNG |
| Fixed-complexity independent | Distinct GLB geometry and SHA-256 for every source, same total complexity | Bytes/unique sources, parse and cache overhead, real three-layer PNG |
| Mixed shared / independent | Two native KUKA instances plus static GLBs; one rig at a different legal joint value | Native (not proxy) URDF pose and visual integrity, same visible-budget accounting and true three-layer PNG |
| Density | 500k-face source repeated 2/6/20 times (1M/3M/10M logical original faces) | Current guard, cold dynamic LOD, verified single derived proxy, real image on low-poly input, source unchanged. No proxy generated for a case that fits the display budget |
| Private ASGI contract | Small GLB at count boundaries, invalid GLB, wrong per-part SHA, simultaneous six-request burst, recovery | Actual private route, actual unchanged validation, controlled 503 and Retry-After, subsequent PNG, health live/ready |

Each native case reports its own process high-water RSS, sampled watchdog RSS,
actual CPU renderer, Git revision, cold and warm wall/CPU timings, source bytes,
unique source count, preflight/assembly and raster/encoding wall time, verified
PNG sizes/hashes, camera and bounds, original/rendered counts and local cache
sizes. PNG validation (Pillow verify + complete decode/size check) is outside the
timed render, so no timing pretends to be browser end-to-end. Three warm samples
are not a statistically robust p95. Output records available cgroup limits,
not assumed allocation. ASGI reuses the pinned native worker and includes
multipart and response bytes; that is not actual network transport.

The offline-proxy experiment serializes the existing validated
`proxy_model` derivative from a source, measures its one-time preparation cost
and size, and then renders only that private derived GLB. It does not change
the original, does not publish a MinIO object, and does not implement the future
original-geometry manifest/authority. Therefore its native report naturally
counts proxy triangles; it does **not** approve precise measurement, original
geometry export, permanent LOD API, or 10M original-face production support.
Real MinIO cache/object I/O and source versus proxy downloads remain an
integration measurement, not fabricated local filesystem timings.

## Phase 2 release gate (not passed by phase 1)

After candidate revisions exist in all three repositories, fix their exact SHAs.
Use actual production images in isolated Linux pods with 1 CPU request/limit,
2GiB memory limit, one native in-flight slot, private test credentials, dedicated
test PostgreSQL and MinIO. Start with the original 24 and candidate 48 scenes
from the above matrix. Then load real public/material-rich GLB, articulated URDF,
and approved Fab fixtures with independent and shared sources and actual saved
scene manifests. Check source/LOD identity on import, new generation, revision,
save/reopen, exact pick/measure/cut, proxy failure and original retention.
Verify the frontend Canvas2D transitions and stale frame protection; users
should see only clear operation/recovery prompts, not performance counters.

Run multiple independent workspaces at 0.25, 0.5, 1 RPS sustained for 15 minutes
per rate, then a brief 2 RPS overload. Run >=1 hour mixed soak, including
occasional seven-view and save operations. Record success-only p50/p95 together
with offered and completed RPS, busy and timeout rates, all failures, CPU core
seconds/success, per-pod cgroup memory peak, OOM/restart/health, cache hit/miss,
source/derivative transfer bytes and camera/visual correctness. Add/remove a
component during rendering, restart a worker, remove/corrupt a disposable proxy;
test controlled recovery and no stale responses, and that failed cache objects
cannot invalidate authoritative originals. Compare 48 versus 24 at controlled
equal geometry and mixed actual geometry. A finite number of successful
synthetic frames cannot prove all 48-instance scenes safe or set a company SLA.

The existing Docker pressure entry points are described in
[Render 2GiB capacity evidence](render-2g-capacity-20261224.md); they are the
previous dense/mixed baseline, not the new 48-instance acceptance gate.

## Measured development evidence, 2026-12-31

Render AA checkout locally at `6099f204bd7c47c739e9de3cd7a6b16e85402f1d`
(tree `d58457eefb5de8d3ff12095513d92719048016ad`; AA renderer blob
`4537671f4b30312e3a8a9d86304b2a177af6ea65` matched remote AA candidate
`b2509849a896ebea3e95330837099d964c7912c8`). Dot Cloud Linux,
one pinned logical CPU, VTK 9.7.3, verified Mesa llvmpipe/EGL; no company data or
network, no measured cgroup quota guarantee. Each group is a fresh diagnostic
process with one native frame warmup unrelated to its sources. For the instance
matrix, every measured frame generated three 800×600 PNGs and all 240 images
passed full decoding. The first report predates the added mixed boundary/burst
route case; the second report includes that extension. Native scenario functions
and inputs did not change.

| ~300k original visible triangles | 8 | 24 | 25 | 48 | 96 |
|---|---:|---:|---:|---:|---:|
| Shared GLB, warm p50 ms | 242 | 182 | 196 | 177 | 184 |
| Independent GLB, warm p50 ms | 348 | 509 | 493 | 430 | 690 |
| Shared GLB + two native KUKA instances, warm p50 ms | 216 | 201 | 203 | 252 | 190 |
| Independent GLB + two native KUKA instances, warm p50 ms | 520 | 501 | 410 | 583 | 759 |

First run 24/24 child cases succeeded, max per-case process RSS HWM 587.07MiB.
The sample does not establish a precise performance knee, but supplies evidence
against treating 24 as an inherent native limit. For 48 near the 1M display
boundary, a separate 5-case run succeeded with the following synthetic/native
workloads and real three-layer PNG validation:

| 48 instances, ~1M total | Original visible | Cold ms | Warm p50 ms | RSS HWM MiB |
|---|---:|---:|---:|---:|
| Shared GLB | 998,784 | 484 | 337 | 397 |
| Independent GLB | 998,784 | 1,453 | 1,197 | 568 |
| Shared GLB + KUKA | 993,912 | 583 | 481 | 410 |
| Independent GLB + KUKA | 993,912 | 1,484 | 1,188 | 573 |

The 3M logical-repeat scene dynamic first display took 3,602ms, warm 338ms.
The existing checked derivative took 2,985ms to prepare off the interaction
path, occupied 3,012,880 bytes (original 9,012,724), and rendered in 299ms cold /
324ms warm. Full PNG SHA-256, camera and dimensions were equal between the
current and precomputed-input diagnostic paths for this particular fixture.
The 10M logical original scene correctly rejected under the unchanged guard;
a single previously verified 50k-face derivative repeated 20 times took
3,863ms to prepare, occupied 912,888 bytes and rendered after that in
296ms cold / 207ms warm. No new accurate original-geometry support is implied.

The private ASGI test observed original contract behavior: 24 instances passed,
25/48/96 returned business422. A 24-instance KUKA+distinct-GLB frame passed via
the actual private route in 775ms (multipart 5,519,801 bytes). Invalid geometry
and wrong SHA produced explicit errors; subsequent valid pictures succeeded.
A six-request true mixed-scene burst gave one successful PNG response and five
controlled HTTP503 with Retry-After, then a new mixed-scene request succeeded;
live/ready returned 200. The client received no model bytes. Neither candidate
48 HTTP/PG/MinIO nor multi-pod SLA is claimed.

Raw local development evidence:
- [30万面矩阵及密度原始报告](../performance/fab-capacity-aa-20261231.json)
- [48例近100万面及混合私有入口原始报告](../performance/fab-capacity-aa-near-1m-20261231.json)

Final formatted tool (`46bbf86c15d3b9b76f530eb884aba70f8c143f96792389c185b3829fbe86dfe5`
SHA-256) also passed a fresh isolated contract-only run at expected 24.
The same baseline deliberately failed the expected-48 gate, and a 1-second
child watchdog terminated only its own process and returned a failing report.
These negative probes establish that the harness cannot silently convert
candidate rejection or an abandoned test into a passing result.

For the newer isolated 48-candidate evidence and exact 49/96 rejection, see [coordinated candidate results](fab-capacity-48-candidate-20261231.md). The earlier 24-baseline evidence above remains historical and has not been re-labelled.
