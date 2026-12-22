# V2.3 真實廠商 URDF × 百萬面 GLB 混合 Render 壓測

2026-12-23 Windows Docker Desktop/Linux, Intel i5-12400F (6C/12T), VTK + Mesa llvmpipe **CPU**。四個隔離 replica，每個 hard limit 1 CPU、單一 in-flight、memory/swap same cap；loopback only。測試不使用公司資料或 GPU，無正式 K8s/Ingress/S3 transport；optional shared MinIO proxy cache 未啟用。測試的機台採合成曲面 GLB（999,698 facets, 18,012,172 bytes），**真實官方** URDF ZIP: AgileX Nero、AgileX gripper、Unitree B1/G1。

| 場景 | 原始可見三角面 | 實際顯示面 (上限 1M) |
|---|---:|---:|
| 機台 + Nero + 夾爪 | 1,297,111 | 999,999 |
| 機台 + B1 | 1,787,105 | 999,999 |
| 機台 + 2× Nero + 夾爪 | 1,553,596 | 1,000,000 |
| B1 + G1（native protected） | 1,217,466 | business 422，不能降面至 1M；未忽略物件 |

每一成功 frame / six-view 皆驗證實際 PNG；姿勢與場景分派輪替，B1 joint 0–0.4 rad，約 10% six-view，warmup 每 replica 一次。每輪 fixed arrival 60s，多隊 scope 獨立、跨 replica round-robin，1-RPS phase 包含上一階段的 local cache。排除 warmup，成功 p50/p95；wall throughput 含 drain。memory.peak (cgroup) 為累積高水位，RSS HWM 是不同口徑，不可相加。前兩組 baseline 資源/隊數不同，不能直接當 A/B；最後兩組相同設定但只有一次 repeat。

| Version / teams | RAM/Pod | Offered RPS | OK/total | HTTP503 | success RPS | success P50/P95 (s) | Peak cgroup/RSS MiB | CPU core-s/success (incl busy) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Original / 1 | 1024 | 1 | 52/60 | 8 | 0.849 | 1.762 / 7.445 | 1025.5 / 999.8 | 2.352 |
| Original / 1 | 1024 | 2 | 97/120 | 23 | 1.564 | 1.917 / 2.577 | 1025.5 / 1059.4 | 1.841 |
| Original / 4 | 1536 | 0.5 | 30/30 | 0 | 0.481 | 5.150 / 7.154 | 1370.1 / 1087.2 | 4.962 |
| Original / 4 | 1536 | 1 | 31/60 | 29 | 0.472 | 5.681 / 7.555 | 1373.7 / 1089.5 | 5.750 |
| Optimized / 4 | 1536 | 0.5 | 30/30 | 0 | 0.482 | 4.903 / 7.480 | 846.7 / 1041.1 | 4.898 |
| Optimized / 4 | 1536 | 1 | 32/60 | 28 | 0.491 | 5.363 / 7.227 | 1015.7 / 1209.8 | 5.322 |

All 12 test containers: OOMKilled=false, running at inspection, removed after exact name/ID match. No network reset or invalid success PNG. Baseline 1GiB cgroup accounting reached slightly beyond its nominal limit transiently; not adequate margin. Original four-team test reached 1373.7 MiB. Optimized four-team peak lower in this run, CPU per success at 1RPS about 7.4% lower, but tail at 0.5 RPS slightly higher; **not proof of a general memory or latency improvement**. Cold proxy simplification and repeated full source transport remain dominant; no stable 1-RPS no-rejection result across four teams.

## 修正內容

- Render `native_stats()`: source SHA256 / scope / type-keyed aggregate LRU (existing 32 entries), caches only native original triangle count/rest-pose bounding metadata/texture pixels. No pose/mesh/VTK retained by this cache. Every request still uses exact URDF assembly/kinematics at requested joint values; invalid pose and face/texture limits still enforced. Cache disabled with missing/invalid scope; scope is trusted API-generated, not browser passthrough. 125/125 pytest, includes scope separation, changed raw bytes, eviction, pose-dependent bounds and invalid joints. No changes to exact geometry, original archive, protected minimum, display LOD quality or remote cache protocol.
- Frontend separately implements single in-flight frame and one replaceable latest pending, rather than aborting old XHR but potentially leaving CPU work active. 38/38 unit, production build and actual Chromium slow-response test. This reduces wasted requests, but was not part of the fixed arrival Render benchmark.
- API separately prunes historical admission count queries with original partial indexes; no schema migrations. Full 54/54 real local PG/MinIO/optimized Render.

## 建議資源與容量

`R_offered = 75 × active_team_fraction × active_editors_per_team × effective_commits_per_editor_per_second`

Examples: 2% active × 1 × 0.33 = 0.495 RPS; 5% active × 1 × 0.33 = 1.238 RPS. The measured conservative short mixed-cold baseline is **0.5 offered RPS**, not a production SLA. At 4.898 core-s/success and 60% utilization, four *actually allocated* cores give 4×0.6/4.898 ≈ 0.49 RPS; only 0.4 reserved cores gives ≈0.049 RPS. For 1RPS at 5.322 core-s/request and 60% headroom approximate 8.9 actual cores; need real mixed soak, not a linear promise. Increasing memory alone cannot resolve CPU/cold cache misses. Initial resource request proposal: reserve nearer 1 CPU/Render Pod if available, keep one in-flight, use 2GiB limit with matching tested memory request planning (2GiB is a **proposed**, not tested, limit); if 1GiB hard cap, reject workloads conservatively and obtain further pressure/quality evidence. Use horizontal scale or validated scoped shared cache/preprocessing before raising face caps. Actual resource application, load mix, and final SLA are deployment gates.

Keep 32MiB/source, 1.5M static display source, 3M original visible display ceiling and 1M display output; exact 1M per source/1.5M scene unchanged. Native URDF per-link proxy remains study-only; B1+G1 protected floor cannot yet fit. Do not silently lower native fidelity or raise limits from this test.

## Reproduce and evidence

Baseline image `workshop-render:v23-shared-proxy-local` sha256:2d080c858b4fae27ccab14d8ac103ac6a0d8aac7f4253bfd9c99d62252b8d3ad. Optimized `workshop-render:v23-mixed-opt-local` sha256:48247a7b1a3cead371de2a82bb6fc1c9c92480925978297af156ee95ea7357cb (UID 10001; offline source overlay on verified baseline dependency runtime; not a new clean registry image).

```powershell
python benchmarks/v23_mixed_vendor_soak.py <public-fixtures-ready-dir> baseline-1team.json --memory-mib 1024 --rates 1 2 --teams 1
python benchmarks/v23_mixed_vendor_soak.py <public-fixtures-ready-dir> baseline-4team.json --memory-mib 1536 --rates 0.5 1 --teams 4
python benchmarks/v23_mixed_vendor_soak.py <public-fixtures-ready-dir> optimized-4team.json --image workshop-render:v23-mixed-opt-local --memory-mib 1536 --rates 0.5 1 --teams 4
```

Evidence JSON (all per-request status, face counts, latency and cgroup measurements; no source file contents or credentials): `performance/v23-mixed-baseline-1team.json`, `performance/v23-mixed-baseline-4team.json`, `performance/v23-mixed-optimized-4team.json`. The first report was produced before CLI memory/team options were added (hardcoded 1024 MiB/one scope); normalized metadata is explicitly noted.
