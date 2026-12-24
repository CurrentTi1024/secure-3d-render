# 歷史 2026-12-23 真實廠商 URDF × 百萬面 GLB 混合 Render 壓測

**僅供原始測量與重現；不作現行版本設計／配置。新基線見 [V2.4 2GiB 容量](render-2g-capacity-20261224.md) 與 [現行設計](../design.md)。**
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

Examples: 2% active × 1 × 0.33 = 0.495 RPS; 5% active × 1 × 0.33 = 1.238 RPS. The measured conservative short mixed-cold baseline is **0.5 offered RPS**, not a production SLA. At 4.898 core-s/success and 60% utilization, four *actually allocated* cores give 4×0.6/4.898 ≈ 0.49 RPS; only 0.4 reserved cores gives ≈0.049 RPS. For 1RPS at 5.322 core-s/request and 60% headroom approximate 8.9 actual cores; need real mixed soak, not a linear promise. Increasing memory alone cannot resolve CPU/cold cache misses. Initial resource request proposal: reserve nearer 1 CPU/Render Pod if available, keep one in-flight, use 2GiB limit with matching tested memory request planning (2GiB was a **proposed** limit at this stage; see subsequent measured 2GiB follow-up below); if 1GiB hard cap, reject workloads conservatively and obtain further pressure/quality evidence. Use horizontal scale or validated scoped shared cache/preprocessing before raising face caps. Actual resource application, load mix, and final SLA are deployment gates.

Keep 32MiB/source, 1.5M static display source, 3M original visible display ceiling and 1M display output; exact 1M per source/1.5M scene unchanged. Native URDF per-link proxy remains study-only; B1+G1 protected floor cannot yet fit. Do not silently lower native fidelity or raise limits from this test.

## Reproduce and evidence

Baseline image `workshop-render:v23-shared-proxy-local` sha256:2d080c858b4fae27ccab14d8ac103ac6a0d8aac7f4253bfd9c99d62252b8d3ad. Optimized `workshop-render:v23-mixed-opt-local` sha256:48247a7b1a3cead371de2a82bb6fc1c9c92480925978297af156ee95ea7357cb (UID 10001; offline source overlay on verified baseline dependency runtime; not a new clean registry image).

```powershell
python benchmarks/v23_mixed_vendor_soak.py <public-fixtures-ready-dir> baseline-1team.json --memory-mib 1024 --rates 1 2 --teams 1
python benchmarks/v23_mixed_vendor_soak.py <public-fixtures-ready-dir> baseline-4team.json --memory-mib 1536 --rates 0.5 1 --teams 4
python benchmarks/v23_mixed_vendor_soak.py <public-fixtures-ready-dir> optimized-4team.json --image workshop-render:v23-mixed-opt-local --memory-mib 1536 --rates 0.5 1 --teams 4
```

Evidence JSON (all per-request status, face counts, latency and cgroup measurements; no source file contents or credentials): `../performance/v23-mixed-baseline-1team.json`, `../performance/v23-mixed-baseline-4team.json`, `../performance/v23-mixed-optimized-4team.json`. The first report was produced before CLI memory/team options were added (hardcoded 1024 MiB/one scope); normalized metadata is explicitly noted.


## 資源占用與動態降面設計（2026-12-23 補充）

### 建議初始配置（Render Pod，不是 AI Worker）

| 項目 | 建議 | 實測依據／限制 |
|---|---|---|
| 副本數 | 起步 4 | 四隊混合實測 0.5 offered RPS 30/30，1 RPS 32/60（28 HTTP503）；不是正式 SLA |
| CPU request / limit | 1000m / 1000m | 每個 Pod 1 CPU 是測試上限；100m 只保留 0.1 核調度資源，節點爭用期間不等同 1 核可用 |
| Memory request / limit | 1.5 GiB / 2 GiB（建議） | 1 GiB 測試 cgroup 峰值 1025.5 MiB；四隊未優化峰值 1373.7 MiB、優化後 1015.7 MiB。2 GiB 為穩定性建議，已完成同條件補測（見後節），非速度保證 |
| Pod 內並發 | 1 in-flight | 同時多筆渲染可能複製幾何、材質及 VTK 中間緩衝；勿僅因增加 RAM 而直接改為 2 |

四副本起步合計 CPU request 4 核、memory request 6 GiB、memory limit 8 GiB（不含 API、PG、MinIO、AI）。如資源充足且容量管理需更保守，可將 memory request 同步設 2 GiB。K8s request 為調度保留，limit 為上限，需驗證實際節點資源及 throttling。0.5 RPS 的實測每成功請求含 busy 開銷為 4.898 core-s；1 RPS 為 5.322 core-s。四個實際可用核心 × 60% / 4.898 ≈ 0.49 RPS；1 RPS × 5.322 / 60% ≈ 8.9 核。這是 CPU sizing 估算而非線性擴容保證。若希望 1 RPS 無拒絕，先改善跨 Pod cache 命中與預處理，再用正式混合負載測定所需 replica（CPU 型工作現有單 in-flight），不能宣稱增加記憶體必然提高吞吐。

### CPU 和記憶體用在哪裡？

| Pipeline | CPU 工作 | 記憶體壓力 |
|---|---|---|
| 讀取與解析 | multipart、ZIP/7z、GLB accessor、URDF XML 與 Mesh 解碼、SHA256 | 壓縮輸入 bytes、解壓及解碼後 vertex/index/normal/UV/texture、Python/VTK runtime |
| 動態預檢/降面 | 原始面數/texture checks、面額分配、VTK mesh simplification、偏差驗證、序列化/解碼 proxy | 原始 geometry、縮減 geometry、鄰接與 decimator 暫存、cache 的 serialized derivative；皆非原檔大小的固定倍數 |
| 關節與組裝 | FK、link transform、scene transform、bounding envelope | 按原始 native pose 展開的 mesh、每個 occurrence 的場景/渲染表示、mapper / OpenGL buffer |
| VTK 軟體算圖 | Mesa llvmpipe CPU rasterization、光照、影像 readback、PNG 壓縮（六視角為多次渲染） | depth、color、software framebuffer 與 PNG buffer；1000×700 RGBA 約 2.8 MB（僅一層） |

注意：上述為實作與資料結構對應的**定性拆解**，尚未逐階段量測 CPU 百分比與 heap 分配比例。cgroup memory.peak 和 process RSS HWM 口徑不同，不得相加。原始 20 MB GLB 壓縮/序列化檔並不代表 live memory 20 MB。1 GiB 的風險在解碼、降面與渲染同時保留中間資料時出現；2 GiB 只留餘裕，同條件補測見後節。

### 目前是按場景動態降面，不是生成後一律先降面

```mermaid
flowchart LR
  AI[AI 生成 GLB/URDF] --> STORE[(MinIO 私有原始資產)]
  STORE --> LOAD[互動請求：實際可見模型及 occurrence]
  LOAD --> STATS[SHA256 / 團隊 scope / 面數與尺寸預檢]
  STATS --> B{總顯示面額 ≤ 1M?}
  B -->|原始可用| EXACT[保留原始顯示幾何]
  B -->|需降面| ALLOC[保護 native URDF；剩餘面額依靜態模型分配]
  ALLOC --> CACHE{scope + source hash + cap 命中?}
  CACHE -->|是| PROXY[驗證並使用既有衍生 GLB]
  CACHE -->|否| DEC[計算靜態 GLB proxy、品質驗證，寫入快取]
  DEC --> PROXY
  EXACT --> POSE[FK / 組裝 / VTK 影格]
  PROXY --> POSE
  POSE --> PNG[僅回 PNG 與白名單 metadata]
```

- 原始資產一次存入 MinIO，不因畫面降面而覆蓋原 GLB/URDF。顯示時以每模型原始面數、場景出現次數與幾何尺度（投影面積上界）動態分配靜態 GLB cap；若面額充足且來源本身未超過 exact ceiling，就不必降面。大於 1M 面的純靜態來源僅 display 允許至 1.5M 原面，衍生 cap 至多 750k；原始可見全場景≤3M、顯示≤1M。exact pick/measure 仍是原始幾何且嚴守 1M/source、1.5M/scene，不能把近似代理的結果當精確量測。
- Native URDF 目前保護原始 link geometry 與 joint graph，未啟用 per-link reduction。若 protected minimum 超過顯示面額（如 B1+G1=1,217,466 面），明確回 422，不能省略 link。其 metadata LRU 只保存原始面數／bounds／texture 數量，不保存已調姿 Mesh。
- 同一 scope、source SHA256、演算法版本、face-cap 命中則重用衍生 GLB；姿態本身不必重新降面，模型增減/面額改變、來源修改、scope 變化或 eviction 才可能 miss。local LRU 是現有預設機制；可選共享 MinIO cache 已於本機驗證但預設關閉，正式 IAM/TLS/quota/lifecycle 待驗。之前合成 1,996,570 面場景，同 scope 跨 Pod cold 7.802s、shared hit 1.613s，並非真實多隊場景 SLA。即使命中，原始來源傳輸與預檢成本仍存在。
- 下一階段可評估 AI 生成完成後／模型匯入後非同步預先產生常用 cap 的衍生 GLB（例如 250k、500k、750k），以減少首次打開的 cold cost；保留原始檔並在組裝時計算實際面額，適配既有 cap-keyed cache。這是**提案，未實作**；要測儲存額外成本、品質、命中率、預處理資源和失敗回退。不要在生成成功前阻塞 AI Worker，也不應直接永久降面原檔。

來源：本倉庫 `src/workshop_render/geometry/scene_budget.py`、`docs/shared-proxy-cache.md`、`docs/verification/baseline-mixed-vendor-capacity-20261223.md` 及同目錄原始 JSON。


### 2 GiB 同條件補測（2026-12-23 08:18 local）

同一 optimized image、四個團隊 cache scope、同模型、4×1 CPU、one-inflight、optional shared cache disabled、每 rate 60s，只有 memory/swap hard cap 改為 2048 MiB。仍是單次 repeat；不可把差異視為因果證明或正式 SLA。

| RAM/Pod | Offered RPS | OK/total | 503 | P95 successful s | Peak cgroup/RSS MiB | CPU core-s / success (incl busy) |
|---:|---:|---:|---:|---:|---:|---:|
| 1.5 GiB | 0.5 | 30/30 | 0 | 7.480 | 846.7 / 1041.1 | 4.898 |
| 2 GiB | 0.5 | 30/30 | 0 | 6.954 | 1362.4 / 1017.3 | 4.651 |
| 1.5 GiB | 1 | 32/60 | 28 | 7.227 | 1015.7 / 1209.8 | 5.322 |
| 2 GiB | 1 | 32/60 | 28 | 7.083 | 1456.5 / 1103.5 | 5.289 |

**結論：**在測試 1 RPS 中，提升 1.5→2 GiB 沒有改善成功件數及 503；成功 P95 只差約 2%，屬單次觀測，不能保證性能改善。0.5 RPS P95 低約 7%；2 GiB peak cgroup 1456.5 MiB，顯示 1.5 GiB 可能只剩約 80 MiB 餘量（不同 run，不直接相等），2 GiB 約有 591 MiB 相對實際最高水位餘裕。保持 1 CPU/Pod、建議 1.5 GiB request／2 GiB memory limit、單 in-flight；2 GiB 本機已驗，正式 K8s 仍待測。不要把較高的 cgroup peak 誤解為 2 GiB 一定多耗記憶體；allocator、page cache、實際請求/完成時序等都影響 high-water mark。四個隔離容器均 OOMKilled=false，正常移除。

Raw evidence: `../performance/v23-mixed-optimized-4team-2048mib.json`。與 1.5 GiB 對照設定一致。

實際觸發時點補充：AI upstream 的交付驗證不呼叫 Render 算圖；AI 提供模型＋六張預覽。使用者匯入／首次進入編輯或儲存 preview-six 時可能已觸發 display LOD（尤其資產缺少完整 geometry metadata 時），但不是每次生成完成就固定降到某面數。API `v23_platform/editor.py` 的 `source_meta` 在 user editor operation 做 `preview-six(..., interactionProxy=True, cacheScope=workspace)`；`preview_display` 也以同一方向產生顯示代理，原始檔不變。真正進入組裝，依實際 visible occurrences 重新配置 cap。

## 共享快取四隊混合實測（2026-12-23，追加）

在相同 optimized image、四個隊伍 scope、4×1 CPU/2 GiB、one-inflight、相同真實 URDF + 合成 999,698 面 GLB、同 60 秒 × 0.5 / 1 RPS 順序下，只增設隔離的私有 TLS MinIO shared proxy cache。以動態生成的 STS credential 只允許 cache prefix GetObject/PutObject，HMAC 簽章與 key 含 scope。此組第 2 階段 1 RPS 從前一階段暖 cache 繼續，**不是冷 1 RPS**。

| Offered RPS / cache | OK/total | 503 | Achieved RPS | p50 / p95 success (s) | CPU core-s/success | Peak cgroup MiB |
|---|---:|---:|---:|---:|---:|---:|
| 0.5 / off (2 GiB) | 30/30 | 0 | 0.483 | 4.716 / 6.954 | 4.651 | 1362.4 |
| 0.5 / on (2 GiB) | 30/30 | 0 | 0.501 | 1.658 / 6.782 | 2.548 | 844.3 |
| 1 / off (2 GiB) | 32/60 | 28 | 0.529 | 5.257 / 7.083 | 5.289 | 1456.5 |
| 1 / on (2 GiB, warmed) | 60/60 | 0 | 0.988 | 1.361 / 1.697 | 1.319 | 986.5 |

- 1 RPS 暖快取：成功 32/60 → 60/60，成功影格 P95 7.083 → 1.697 秒，約 -76%；含 busy 開銷 CPU 核秒/成功 5.289 → 1.319，約 -75%。0.5 階段仍有 cold tail；這是本機單次 repeat，不代表真正的冷啟動 1 RPS 或正式 1 RPS SLA。
- 12 個預期衍生 objects（4 scope × 3 cap）在 0.5 階段建完，1 RPS 未新增；共 98,226,336 bytes（93.68 MiB），全部以 restricted STS 經 TLS 讀回驗證 HMAC 與 GLB signature。ListBucket、read original、overwrite original 全部 AccessDenied；無可見跨 scope 高速複用。物件數不是逐請求命中率。
- 4 Render + 1 MinIO 測試容器皆 running、OOMKilled=false，已精確核對 ID/name 移除、隔離網路移除。正式 MinIO IAM/TLS/CA/HMAC/quota/lifecycle 與 K8s 冷/暖負載、30min/4h soak 仍待驗。Shared cache 預設關閉，正式啟用需按部署權限、驗收放行；不因本機通過而自動開啟。
- 依 1.319 core-s/success 暖期成本，4 × 0.6 / 1.319 ≈ 1.82 RPS 為 CPU sizing 理論值，**只實測至 1 RPS warm**，不可寫成 2 RPS 保證。若要提高多隊冷起載，優先評估生成/匯入後的常用 cap 預處理、以每隊 storage quota/TTL 受控分配；任務仍完成後才可檢視，不把衍生製作堵住 AI worker。

可重現：

```powershell
python benchmarks/v23_mixed_shared_cache.py <public-fixtures-ready-dir> cache-4team-2048.json --image workshop-render:v23-mixed-opt-local
```

Raw evidence: `../performance/v23-mixed-shared-cache-4team-2048mib.json`（保存逐請求供交叉理解、cache audit 與清理結果，排除隨機容器/網路 ID 與名字；原始報告 SHA256 77ed89ce94aef12dd73b0674a26d0754aca87307fe02826efc29cd39827d62cb）。

Benchmark code was executed with SHA256 `90cf55b5e8a84fea671ed0593888442dc58618c272cd15b0d8c13e8e88a5579e`; subsequent committed version only sorts imports, formats code and replaces an equivalent zero-argument lambda with a function. Ruff and Python compilation passed; no production render implementation changed in this benchmark commit.