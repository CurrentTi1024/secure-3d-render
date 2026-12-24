# Render 2 GiB 容量實測（2026-12-24）

## 結論

**2 GiB/Pod 是較安全的記憶體預算，不是 CPU 加速方案。** 同一 V2.4 runtime 的兩個百萬面 GLB 壓力：1 RPS 的 60 張有效 PNG 全數成功；2 RPS 時 167/180 成功，13 個 503。相較前一輪 1 GiB 的 177/180，未證明加速。2 GiB 容器觀察的最大 cgroup memory.peak 1167.3 MiB，確實超過 1 GiB 名義上限，亦未 OOM；因此有記憶體餘裕。但混合 URDF / GLB 的 4 隊情境，0.5 RPS 即有 2/20 busy，CPU 計算成本和 cold scope 仍為瓶頸。不應放寬現行面數上限或將 0.5 RPS 認定為零拒絕 SLA。

## 環境與方法

- Windows 本機 i5-12400F（6C/12T），32 GiB 實體 RAM；Docker Desktop Linux engine 29.6.2/amd64，VM 12 vCPU / 15.53 GiB。RTX 4070 12,282 MiB（driver 610.88）存在於主機但**未用於測試**；實際 Render 為 VTK / Mesa llvmpipe CPU。
- 精確 Render runtime `0de9be9a8244cedc310a18b0d3792e920a786b5c`，已驗證 main `1255c56a2345984a050f7ba7539eedf015aa86db` 的 diff 僅文件/benchmark。離線本機映像 `workshop-render:v24-g5-0de9be9-local`，SHA256 `d9e941cbac90891936358ca0eb85bb3d1792e384c752545f7faf715f8f24d2dc`（實際來源複製到既有依賴映像，非新 release registry build）。
- 每輪四個專用 Linux container，1 CPU hard limit，RAM/swap 同為 2 GiB，1 in-flight，嚴格 `X-Render-Asset-Bytes` + SHA256，回應業務碼及 PNG 完整 decode/CRC/尺寸驗證。固定到達率（非使用者思考時間），round robin replica，不含 PG/MinIO、Backend API、瀏覽器、公司網路、K8s。每個 replica 各冷暖一次；未設定跨 pod shared proxy cache。混合情境每 10 個請求有一個 `preview-views`（7 張 512×360 PNG），其他皆 `frame`（1000×700 PNG）。
- 模型來源皆為合成 GLB（非實際 fab 機台）+ 已有公開廠商官方 URDF ZIP。未找到真實 Image/Video2CAD fab GLB，不能把 demo 或 synthetic 當真實生成模型。未測同時生成任務、AI API 配額/GPU、公司正式網路與長 soak。
- p50/p95 只統計成功請求；實際 success RPS 包含最後 drain；CPU core-s 為期間 cgroup usage delta，包含 busy overhead。`memory.peak` 和 PID1 `VmHWM` 為不同記憶體 accounting scope 及累計峰值（包括冷啟動、前一階段），不可相加或當作同一時間點。WSL/Docker cgroup peak 在部分 replica 小於 process HWM，保留原始數據，不從差值推斷精確的 native allocation。

## A. 相同密集兩個 GLB：1 GiB 舊資料 vs 2 GiB 新資料

原始 999,698 + 996,872 = 1,996,570 三角面；顯示 983,040 面；總來源 35,973,452 bytes，multipart 35,974,339 bytes。冷啟動完成第一張圖：1 GiB 6.66–7.32 秒、2 GiB 6.87–7.36 秒。

| RAM/Pod | Offered RPS × 時間 | 成功 / attempts | HTTP503/code503 | success RPS | 成功 p50/p95 (ms) | CPU core-s | 最大 cgroup/RSS HWM MiB |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 GiB (舊) | 1 × 60s | 60/60 | 0 | 0.998 | 1067/1444 | 63.088 | 1024.0/740.7 |
| 2 GiB (新) | 1 × 60s | 60/60 | 0 | 0.997 | 1142/1460 | 65.282 | 1108.3/787.5 |
| 1 GiB (舊) | 2 × 90s | 177/180 | 3 | 1.954 | 1223/1856 | 209.262 | 1024.0/837.4 |
| 2 GiB (新) | 2 × 90s | 167/180 | 13 | 1.838 | 1356/2256 | 225.205 | 1167.3/787.5 |

此單次 repeat 非同步隨機 A/B 實驗，不應將延遲與 503 差異歸因於 memory cap。2 GiB 新資料 2 RPS 時 7.2% 503，前輪 1 GiB 為 1.7%；未記錄 dense 503 subtype，故不能斷言全部為 worker busy。無 PNG、解碼、傳輸等其他錯誤，四個 container OOM=false，均已清理。

## B. 真實廠商 URDF + 合成百萬面機台 GLB，4 隊混合壓力

模型（bytes/來源 hash 請見 raw JSON）：機台 synthetic GLB 999,698 triangles；AgileX Nero 256,485；AgileX gripper 40,928；Unitree B1 787,407；Unitree G1 430,059。模擬輪替 pose、同一 GLB/URDF 在不同 team scope 與 pod 混合；B1 joint 0–0.4 rad。

| 場景 | 原始三角面 | 顯示面（實際） | 原生 URDF 保障面 | GLB 剩餘預算（上限） |
|---|---:|---:|---:|---:|
| 機台+Nero+夾爪 | 1,297,111 | 999,999 | 297,413 | 702,587 |
| 機台+B1 | 1,787,105 | 999,999 | 787,407 | 212,593 |
| 機台+雙 Nero+夾爪 | 1,553,596 | 1,000,000 | 553,898 | 446,102 |
| B1+G1 原生保護 | 1,217,466 | code 422 拒絕 | 1,217,466 | 不適用 |

四個冷請求 4.05–6.01 秒；每個成功結果完整驗證 PNG、原始與顯示三角面計數及 `approximate=true`。

| Offered RPS × 時間 | 成功/attempts | 明確 busy 503 | success RPS | 成功 p50/p95 (ms) | CPU core-s | max cgroup/RSS MiB | CPU core-s/success |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 0.5 × 40s | 18/20 | 2 (10%) | 0.420 | 4990/8878 | 88.093 | 858.4/1057.1 | 4.894 |
| 1 × 40s | 23/40 | 17 (42.5%) | 0.511 | 5180/8082 | 119.164 | 931.1/1127.6 | 5.181 |
| 2 × 40s | 26/80 | 54 (67.5%) | 0.602 | 5528/8728 | 142.072 | 963.6/1161.9 | 5.464 |

0.5/1/2 RPS 中成功七視角請求分別 2/4/2（每個七張有效圖片）。所有 73 個 503 均 `Render worker busy`（Retry-After 見 raw）；無其他 HTTP/code/PNG/error。B1+G1 為刻意越界測試，code422 正確拒絕不混入效能統計。四個 container OOM=false。兩組全部 8 個測試容器已以 ID/name 核實清理；未影響其他使用者容器。

## C. 面數策略與 CPU 估算

維持 V2.4 的既有且分層限制，不把 runtime display LOD 當作原始幾何修改：

- Static GLB 每檔 32 MiB；exact 1M faces/source，exact scene 1.5M；每檔只供顯示的 GLB 可至 1.5M 原始面；display 3M 原始面／1M 實際顯示面，24 instances，上限 32M decoded texture pixels。來源 >1M 時顯示 derivative cap 最多 750k；exact pick/measure/export 仍採原始幾何、原始 exact ceiling，不用 display derivative 假裝精確。
- 依實例累計 `originalFaces = Σ(originalFaces_i × occurrenceCount_i)`。原生 URDF（包含 joint/link）與 ≤4096 faces 小模型保留；大型 static GLB 至少 `max(4096, ceil(10% × sourceCeiling))`，以 `sqrt(faceCount) × sqrt(clamp(area/medianArea, 1/16, 16))` water-fill；扣除每個 instance 的預算，必要時以 32,768 面分桶穩定 cache，若 floor > display budget 正確拒絕。模型幾何/貼圖品質及 local AABB 採樣檢查不等於完整 Hausdorff 保證。
- 原始 GLB/URDF 在 MinIO 當權威資產；當場景需降低顯示面時建立受限、私有、source hash + scope + cap 代用幾何，第一次 cold 仍需解析/降面；同 source/合理 cap cache hit 才重用。已完成生成的 GLB 是否預先建立常見 cap 等級（250k/500k/750k）為未實作的下一階段實驗，須驗證品質與資源代價。建議優先測預處理/合法跨 Pod 私有 cache 而非提高 triangle ceiling。

RPS 不能只用隊伍總數估計：

`R_offered = 75 × active_team_fraction × editors_per_active_team × effective_commit_rate`。

例：2% 同時活躍（1.5 隊期望）×1 editor×每 3 秒一個有效 render commit = 0.5 RPS；5% 同樣速率 = 1.25 RPS；若每人高速拖動但 client latest-only/一 in-flight，不應把全部 mousemove 等同 API 請求。真實 active fraction 及 commit_rate 仍需 staging telemetry。

容量近似 `R_CPU = actual_allocated_CPU_cores × target_utilization / measured_CPU_core_seconds_per_success`。在混合情境 4.89–5.46 core-s/success、60% 目標使用率，四個**真正配給**的 CPU 約 0.44–0.49 RPS（不是已通過的零拒絕 SLA）；若每個 CPU request 只 0.1，0.4 個保證 core 則約 0.044–0.049 RPS。1.25 RPS 約需 10.2–11.4 cores 才能有 60% 目標利用率，還須以真實負載測試容量與分流，不保證線性。

初始部署建議：Render 4 replica × request 1 CPU、limit 1 CPU、2GiB memory limit，memory request 至少 1.5GiB（依目標多模型/貼圖長 soak 重新量測，若可申請配等同 2GiB）；保持 single in-flight，利用 latest-only、合理 backpressure/retry 和分流。先以低於 0.5 RPS 的混合負載試行測零拒絕，再驗證 1 RPS；單一 warm synthetic 下 1 RPS 通過不能取代混合負載。若要確保高於 0.5 RPS 的 mixed 服務品質優先爭取 CPU 資源／水平擴展，或驗證受控 prewarm/cache 降低 cold cost。不可從記憶體容量直接推斷速度提升。

## 原始證據與重現

- 前一輪 1 GiB: `docs/performance/v24-g5-dense-two-source.json`、`docs/verification/v24-g5-capacity.md`。
- 新 2 GiB: `docs/performance/v25-dense-2048mib.json`、`docs/performance/v25-mixed-four-team-2048mib.json`。所有逐筆 latency、HTTP code、PNG 驗收、實際 face count、cgroup 和 cleanup 狀態保留。
- 以相同 VTK/NumPy/Pillow 測試依賴，從 Render repo root 執行：

```powershell
python benchmarks/v25_dense_2g.py report-dense.json --image workshop-render:v24-g5-0de9be9-local --render-commit 0de9be9a8244cedc310a18b0d3792e920a786b5c
python benchmarks/v25_mixed_2g.py <official-batch-20261218/ready> report-mixed.json --image workshop-render:v24-g5-0de9be9-local --memory-mib 2048 --seconds 40 --rates 0.5 1 2 --teams 4
```

測後提交 harness 只整理格式、保護既有報告不覆蓋、強化 cleanup/checkpoint，不改送出 workload 或統計。Ruff / Python compile 通過；不把 benchmark branch 宣稱為正式 production binary 驗收。
