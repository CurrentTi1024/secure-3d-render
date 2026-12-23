# V2.3 冷啟動與暖快取長時間混合容量驗證

**Harness smoke and unit checks verified. Interrupted cold 30m recovered; warm 30m timed schedule complete but failed the business/cache audit gate. 4h and target-environment SLA remain unverified.**

這是獨立的本機 Docker Desktop 壓測，不讀取公司資料、不呼叫 AI/企業服務、不部署 K8s。基準源自 `v23_mixed_vendor_soak.py`（相同公開 Nero、夾爪、B1 與 999,698 面合成靜態機台 GLB）；`v23_mixed_shared_cache.py` 已實測暖階段 1 RPS 60/60、P95 1.697s。此工具將測試延伸為可中斷、可追溯的長時間負載及資源採樣。

## 場景和假設

- 4 個 Render Pod 模擬容器，每個 **1 CPU limit、2 GiB memory limit、禁止額外 swap、server in-flight=1**；外部 client 最多 12 筆未完成請求，不在 executor 堆積無限制 backlog。Docker 限額不是 K8s CPU request 或正式節點爭用證明。
- 75 隊為 roster 假設，不是 75 隊全同時操作。任一時刻 4 隊 active，冷模式預設每 600 秒輪換群組，完整 4h 可以輪到所有 75 隊。暖模式固定 4 隊，預先用 12 個「team × case」請求暖共享快取，待 12 個衍生物件實際存在後才開始計時。
- 3 種混合場景（機台+手臂+夾爪／機台+四足／機台+雙臂+夾爪），固定 round-robin pod、隊伍和案例、每 10 筆有一筆六視角，使用可重現 seed 產生 Z 軸旋轉及 B1 FR_hip_joint 的合法連續角度（0–0.4rad）；每筆實際 PNG 及原始/顯示面數均驗證。
- 冷模式使用全新 Pod 和空共享 bucket，不做 warmup；每隊合成機台 GLB 加入不同 JSON extras 故來源 SHA 不同，但**幾何相同**。新隊伍的 scope 與 source hash 都是新的，之後相同隊伍請求可能命中，不是每筆都 cold，也不是 75 台不同實體設備、多種材質/貼圖樣本。
- shared cache on 為本次待驗配置；現行產品仍預設關閉。可用 `--cache off --mode cold` 跑無共享快取對照，保留相同負載規劃與來源政策。暖模式必須開共享快取。
- 每段固定開環到達率，正確計錄伺服器受控 503、timeout、scheduler missed、client backpressure；超過能力的請求不能被靜默排隊或當作成功。整段達到率包含 drain，段間採樣、warmup、全 cache audit 不計入負載時間。

| 設定 | 總排程時間 | 每段 0.5 / 1 / 2 RPS | 排程請求數 |
|---|---:|---:|---:|
| 30m | 1,800s | 各 600s | 300 / 600 / 1,200（2,100） |
| 4h | 14,400s | 各 4,800s | 2,400 / 4,800 / 9,600（16,800） |

## 測試環境、產出

僅使用預先存在的本機映像（程式先 inspect 並使用精確 image ID，不 pull）。對應基準映像 `workshop-render:v23-mixed-opt-local`、`workshop-v2-minio:2025-10-15`。公開 fixtures 目錄沿用先前 v2.3 benchmark 的 `official-batch-20261218/ready`；執行前確認其精確檔名與授權，**不需要內部 CAD**。建議於空閒測試電腦按序完成，勿在其他負載測試/開發編譯並行時執行。先用 Docker Desktop 確認有足夠磁碟空間給一次性 MinIO volume（舊 4 隊×3 cap 壓測 98,226,336 bytes 衍生物件；75 隊粗估約 1.84 GB，不含 MinIO overhead；不代表實際企業模型上限）。

依賴 Python 3.12、numpy、minio、boto3、urllib3（使用已固定的本機 benchmark 環境），Docker Desktop Linux engine。只開放本機隨機 loopback port，專用隨機標籤、網路、MinIO volume；TLS CA 由測試臨時生成，MinIO STS 只允許指定 bucket 的 cache prefix GET/PUT。舊短測 900 秒 STS 不能用於長測；這裡請求總排程時間加 1 小時並查實際 expiration，低於總排程時間加 900 秒拒絕執行。4h 需約 5 小時租期。密鑰/STS 不寫入公開報告。

每次使用全新的 output 目錄：

- `report.json`：image IDs、規劃、樣本 SHA、warmup、分段成功/503/各錯誤/實際到達、成功 HTTP P50/P95/P99、到達至結束 P95/P99、per-Pod cgroup CPU core-seconds/throttling/memory peak/RSS/OOM/restart、cache inventory、artifact SHA256。
- `requests.jsonl`：逐請求 team/source SHA/案例/pose/action、預定時間、啟動落後、HTTP/business code、實際 PNG/面數驗證及 wall latency；超載丟棄另列，不歸入伺服器 503。
- `telemetry.jsonl`：每 15 秒與段前/段後，逐 Pod CPU usage/throttle、cgroup memory.current/peak、memory.events oom/oom_kill、RSS high-water、RestartCount、StartedAt、Running、OOMKilled；這些是容器累積 high water，不是每段清零。分析長穩應比較 current 趨勢，不是把 RSS/cgroup 相加。
- `manifest.json`：run ID 與實際 Docker IDs，沒有憑證。用於 crash recovery。
- `cleanup.json`：精確標籤與名稱核對後，列出已刪除的 containers/network/volume、刪除前 state、查詢剩餘資源、機密臨時目錄移除結果。後續 cleanup-only 會另寫 recovery evidence 保留舊檔及雜湊。

每段 cache inventory 記錄持久衍生物件數、bytes；結束後用受限 STS 經 TLS 串流讀取每個物件，以 source SHA、scope、版本及 face cap 算出全部合法 keys 並逐個驗證 GLB/HMAC/尺寸。不允許 list、讀或覆寫非 cache 的 sentinel source。沒有 per-request 命中率 instrumentation，**不能把物件數直接換算命中率**。長測如觸發冷場景而 cache 寫入缺少，會以 missing expected keys 報告；全無應有衍生物件才判 harness 失敗，不能宣稱全部已快取。

## 指令（PowerShell，逐次執行）

先切至此分支 worktree，設定 Python 與 fixtures 路徑。output 不能已存在；每次不同時間戳目錄且輸入保持一致。

~~~powershell
# 規劃，不執行 Docker 或讀模型
python benchmarks/v23_long_soak.py --plan-only --duration 30m --mode cold
python benchmarks/v23_long_soak.py --plan-only --duration 4h --mode warm

# 極短 pipeline smoke，只 1 pod / 1 team / tiny GLB / two requests
python benchmarks/v23_long_soak.py --fixtures $fixtures --output "$out\smoke" --smoke --sample-interval 5

# 真正 30 分鐘：四 Pod 冷啟動、群組輪換、0.5/1/2 固定到達率
python benchmarks/v23_long_soak.py --fixtures $fixtures --output "$out\cold-30m" --duration 30m --mode cold --cache on

# 同工況對照：無共享快取
python benchmarks/v23_long_soak.py --fixtures $fixtures --output "$out\cold-off-30m" --duration 30m --mode cold --cache off

# 暖快取 30 分鐘（先做 12 次 warmup，不列入時間）
python benchmarks/v23_long_soak.py --fixtures $fixtures --output "$out\warm-30m" --duration 30m --mode warm --cache on

# 4 小時長穩只在 30m 過基本品質、可控過載與記憶體檢查後執行
python benchmarks/v23_long_soak.py --fixtures $fixtures --output "$out\warm-4h" --duration 4h --mode warm --cache on
python benchmarks/v23_long_soak.py --fixtures $fixtures --output "$out\cold-4h" --duration 4h --mode cold --cache on
~~~

可在第二個 terminal 建立 **該次 output 目錄** 中的 `STOP` 檔；主程式停止新增請求、等待已送出請求完成（HTTP timeout 90 秒、最多 12 筆），保留 partial evidence 並清理。Ctrl+C 同樣請求安全停止。只有程序 **已終止**、曾崩潰而未完成自動清理時，從相同執行環境對該次 manifest 執行：

~~~powershell
New-Item -ItemType File -Path "$out\cold-30m\STOP"
# 程序已終止後才允許手動恢復清理；不可對活躍 run 執行。
python benchmarks/v23_long_soak.py --cleanup-only --output "$out\cold-30m"
~~~

cleanup-only 只篩選 manifest 的 run label，使用實際 ID、run-specific name 和 label 三重核對，不使用 `docker prune`，不刪除其他任務或公司容器。臨時憑證目錄需在同一 temp root、名稱 prefix 與 run marker 均匹配才移除。

## 驗收判讀

- OOM／OOM kill／restart／runtime 非 Running、timeout、invalid geometry/PNG、telemetry missing、client drop、清理殘留，皆是 harness failure。受控 overload 503 保留為容量證據（不等於目標吞吐通過）。要宣稱某檔 RPS 無拒絕，必須該段 100% 完成、0 client drop/503、且到達延遲合理。
- 觀察各段成功請求 P95/P99 與 warmup 之外 cold-tail，CPU core-s/成功、throttled time、memory.current 是否持續上升、cgroup memory.peak 距 2GiB 安全餘量；同樣資源與負載比較 cold on/off、warm on。若 1 RPS 仍有拒絕或 tail 不達標，再評估多 Pod、預先降面與配額；2 RPS 是壓力探索，不預設達標。
- 本機 Docker 無法驗證公司 K8s QoS/request、節點競爭、Ingress、正式 MinIO TLS/IAM/quota/cache lifecycle、滾動升級或網路故障；正式環境須另驗。這個 harness 不自動將配置開到正式環境。

## 2026-12-23 已實際執行的驗證

- 純單元 7/7，Ruff 檢查通過；30m cold 及 4h warm plan-only 的排程數正確。
- 最終短 smoke（run `49024529533c`）使用一 Pod tiny synthetic GLB+公開 URDF，2/2 code0；4.016s 視窗，0.498 完成 RPS、P50 0.852s／P95=P99 1.112s（n=2，不作容量推估）；CPU 1.786 core-s total、cgroup peak 337.10MiB、RSS HWM 534.21MiB；0 OOM、restart、timeout、client drops、503。
- 實際 STS 要求 18,000s（4h+1h），回傳剩餘 17,999s；三項 prefix 限制均 AccessDenied。tiny GLB 不觸發降面，故 0 cache objects 是預期；實際 12 個衍生物件的 HMAC 與隔離證據請看既有 4 隊短壓測，長測仍需執行。
- 第一個 smoke 發現 Windows Docker 輸出 GBK decoding 導致完整 inspect 無法清理；已修成 UTF-8 與只查名稱/label（不讀整體環境變數），cleanup-only 實際回收該次殘留。最終 smoke 自動刪除兩個 exact containers、網路、owned volume 和機密 temp；另行依 run label 查詢全部為空，exit 0。
- 最終 smoke 原始 report.json SHA256 `0a3aca1aae85f4a6921c49615a4aa1f1cacc367469f56425e53d6b34775d8371`，requests.jsonl `34391640552bef56ea9c3acaa638f8dc158773827e6fb0b9a2ef2cb03d4cb275`，telemetry.jsonl `ca0ba6e573844ab1461bf18652f3551083eb1b659e73ec587876c9ec79092dd9`。原始檔保存在本機獨立 output，不含憑證，未隨本次 harness commit 公開。

## Recovered cold 30m evidence (2026-12-23)

**Interrupted; not a complete 30-minute run or production SLA.** Two 600-second
segments finished normally. A third segment began, but the Windows executor
connection interrupted; after reconnecting, the original report had no segment-3
summary, no final cache audit, and no original cleanup entry. Do not infer a cause
from the disconnect or treat missing rows as zero failures. The source logs stay
private; only the [sanitized recovered aggregate](performance/v23-cold30-recovered-partial.json)
is committed. Its artifact digests identify the exact recovered snapshots.

Environment: local Windows 11 (12 logical CPUs), Docker Linux engine; 4 Render
containers, 1 CPU and 2 GiB each, one server in-flight per pod, maximum 12 client
in-flight. Shared cache enabled for this experiment, no prewarm, fresh rotating
four-team cohorts within the 75-team roster assumption. Three mixed public/synthetic
cases (machine/arm/gripper, machine/dog, dual-arm). Each tenth request is
six-view preview; other requests are frames. This is not a real corporate K8s
cluster or 75 simultaneous teams.

| Offered load | Duration / evidence | Arrivals logged / planned | Success | Controlled 503 | Success HTTP P50 / P95 / P99 | Success E2E P95 / P99 | Success throughput |
|---|---|---:|---:|---:|---|---|---|
| 0.5 RPS | complete 600.016 s incl. drain | 300/300 | 300 (100%) | 0 | 1.243 / 1.981 / 6.024 s | 2.000 / 6.047 s | 0.49999 RPS |
| 1 RPS | complete 601.110 s incl. drain | 600/600 | 589 (98.17%) | 11 | 1.323 / 1.887 / 5.619 s | 1.907 / 5.657 s | 0.97985 RPS |
| 2 RPS | partial; last scheduled 92.0 s, latest logged completion 93.157 s | 185/1,200 | 141 (76.22% of logged) | 44 | 1.521 / 5.337 / 7.306 s | 5.375 / 7.329 s | Not determined |

The counts independently reconcile with 1,085 raw request rows (1,030 successes,
55 controlled HTTP/business 503s); the raw sequence is contiguous in each
observed prefix, but 1,015 scheduled arrivals in the third segment are not
observed. There were no logged timeouts or client drops in the observed rows.
Latency percentiles use the runner's nearest-rank P95/P99 and median P50;
successful request latency excludes fast overload rejections. The partial
third segment is a limited sample, not a complete denominator or capacity result.

| Segment | CPU core-s (4 pods summed) | Throttled s (summed) | Throttled periods (summed) | Largest cumulative cgroup peak / RSS HWM | Persisted cache inventory |
|---|---:|---:|---:|---|---|
| 0.5 RPS | 427.574 | 16.988 | 1,049 | 1,151.81 / 1,350.95 MiB | 12 objects, 98,226,336 bytes |
| 1 RPS | 805.769 | 43.790 | 2,186 | 1,457.48 / 1,653.27 MiB | 24 objects, 196,452,672 bytes |
| 2 RPS partial | 245.316 | 20.136 | 797 | 1,457.48 / 1,653.27 MiB | Not captured |

The third row's CPU and throttling cover only the last sampled interval
(~85 s after segment-3 baseline), not the entire 93.157 s request-log
prefix; no CPU per-request ratio is inferred for that row. For the two
complete phases sampled CPU per success is approximately 1.425 and
1.368 core-s respectively. The 344 telemetry rows end at run elapsed
1,298.407 s (including setup). Cgroup/RSS peaks are **cumulative maximum per
pod** across preceding work, not isolated phase peaks or additive memory.
No OOM, OOM kill or restart was observed through the last available telemetry;
the 1,457.48 MiB cgroup high-water mark is about 71% of the 2 GiB limit.

TLS and prefix-limited STS setup were recorded: requested 5,400 seconds,
5,399 seconds remaining at setup; listing the bucket, reading the original,
and overwriting the original were all denied. The first two cache inventories
are recorded; the full final key/HMAC/GLB verification was not captured and
must not be claimed. Prior short-run cache validation is separate evidence.

**Recovery cleanup, verified separately after reconnecting:** exactly five
containers (four Render, one MinIO), one network, and one volume removed;
zero errors, zero remaining run-owned resources, and the run-private temp
directory removed. All five exited 255, with no Docker OOM flag or restart.
Exit 255 does not establish why the executor/daemon stopped. The recovery
cleanup artifact is hashed in the aggregate and contains only sanitized
counts/status there; original IDs, paths, and credentials are not committed.

**Decision:** the complete 0.5 RPS segment accepted every observed request;
1 RPS already produced 11 controlled 503s during cold-team turnover and is not
an all-success capacity gate despite low success-only P95. The partial 2 RPS
segment demonstrates overload, not a sustained 2 RPS verdict. A warm 1 RPS
short run remains a separate comparison, not a cold SLA. Keep 4-pod, 1 CPU /
2 GiB as an initial candidate (not approved production sizing); re-run cold
and warm under controlled environment/monitoring with full audit then decide
whether 4h is warranted. Do not raise the admitted rate simply because
there were no observed OOMs.

### Reproduce the sanitized aggregate without Docker

Use a stable copy of the original report.json, requests.jsonl, telemetry.jsonl
and optional recovery cleanup.json. No manifest or credentials are needed.
The parser checks sequence uniqueness/range, reconciles completed summaries and
pod resource deltas against raw rows, applies the same percentiles, and does
not overwrite an existing output.

~~~powershell
python benchmarks/v23_long_soak_recover.py $existingRunOutput --output $newAggregate
python -m unittest discover -s benchmarks -p "test_v23_long_soak*.py"
~~~

Recovery verification: 12/12 combined benchmark unit tests (7 harness, 5 recovery);
the actual recovered aggregate regenerated from the private raw logs and
cross-checked against both saved completed phase summaries.


## Warm 30m local evidence (2026-12-23): complete schedule, failed gate

All three 600s phases completed against the same local image, public vendor
fixtures and synthetic high-density machine geometry as the cold experiment.
Four Render containers (1 CPU/2 GiB each, one in-flight per pod), isolated TLS
MinIO, fixed four active teams and 12 prewarmed derivatives; 12/12 warmup
requests succeeded in 63.453s and are excluded from the timed denominator.
The 30-minute schedule is complete; **the experiment failed its validation gate**
(exit 1), not a production SLA or proof of safe 1 RPS. Raw artifacts remain
private. [Sanitized aggregate](performance/v23-warm30-local.json) reconciles the
written report against all 2,112 request rows (2,100 timed) and 496 telemetry
rows, confirms the final report's request/telemetry/cleanup SHA256 values, and
preserves exact image/sample fingerprints and per-pod resource deltas.

| Load | Timed successes / arrivals | Controlled HTTP 503 | HTTP200/business422 | Success HTTP P50 / P95 / P99 | Success E2E P95 / P99 | Success RPS |
|---|---:|---:|---:|---|---|---:|
| 0.5 RPS | 300/300 (100%) | 0 | 0 | 1.313 / 1.809 / 2.350 s | 1.829 / 2.375 s | 0.500 |
| 1 RPS | 597/600 (99.50%) | 0 | 3 | 1.356 / 1.902 / 2.225 s | 1.922 / 2.250 s | 0.994 |
| 2 RPS | 1,085/1,200 (90.42%) | 114 | 1 | 1.525 / 2.249 / 2.672 s | 2.281 / 2.703 s | 1.804 |

Each phase includes its final drain (600.016 / 600.844 / 601.453 s). Total
1,982 successful timed requests, 114 controlled overload rejections and four
unexpected business errors; no client drops or timeouts. The success-only
latency excludes rejected/invalid responses. Periodic telemetry recorded no
OOM, container restart or missing samples; peak measurements are cumulative
per-pod high-water marks, not sums across replicas.

| Load | CPU core-s, 4 pods summed | CPU throttled s, summed | Max pod cgroup peak / RSS HWM | Cache objects / bytes |
|---|---:|---:|---|---|
| 0.5 RPS | 399.779 | 17.908 | 1,041.22 / 1,237.45 MiB | 12 / 98,226,336 |
| 1 RPS | 792.015 | 42.883 | 1,317.66 / 1,517.16 MiB | 12 / 98,226,336 |
| 2 RPS | 1,634.515 | 112.276 | 1,458.27 / 1,657.79 MiB | 14 / 123,555,128 |

Approximate CPU core-s per success: 1.333 / 1.327 / 1.506 (includes CPU
used by failed requests as part of the phase total). Cgroup peak reached
71.2% of a 2 GiB limit, without observed OOM; this supports retaining 2 GiB
for this workload, not lowering it or extrapolating to larger textures/scenes.
At 2 RPS, aggregate CPU load and throttling rise substantially; capacity
admission avoids unbounded queues but 9.5% controlled HTTP503 is not acceptable
as a normal operating target.

### Gate failures and security evidence

- HTTP200/business422, all on valid planned cases: segment 2 sequence 24
  (fab_arm frame), 309 (dual_arm six-view), and 419 (fab_dog six-view); segment 3
  sequence 117 (dual_arm frame). Three reported `Unsupported model or scene`;
  sequence 419 reported `Topology-preserving display reduction could not reach
  its safe budget`. These are not controlled overload responses. Preserve the
  original request evidence and investigate, rather than hiding failures in
  a success-only percentile.
- TLS and scoped STS setup succeeded; original-object read/overwrite and bucket
  list were denied. STS requested 5,400s and had 5,399s remaining at setup.
  The final cache audit aborted with recorded `RuntimeError` in `cache-audit`
  and did not emit a completed audited-key inventory. Phase-3 inventory had 14
  objects vs 12 prewarmed; this is diagnostic evidence, **not proof of the cause
  or a complete HMAC/scope verification**. Cache hit ratio is not measured.
- Final report records `stopped=false`, `periodic_telemetry_fault=false`; runner
  exited 1. Automatic cleanup removed exactly five containers, one network and
  one volume, left no resources under the run label, errors zero, owned private
  temporary resources removed; all five containers exit0, no OOM/restarts.
  Exact independent label queries confirmed this cleanup. Host free RAM remained
  above ~13 GiB in sampled checks; a short desktop transport reconnect did not
  terminate the benchmark (same process and advancing logs were verified).
- This is a local four-container test, not actual K8s QoS/Ingress/MinIO/IAM
  acceptance. Recommend 0.5 RPS only as an observed all-success timed phase,
  while investigating the four business errors and failed final cache audit.
  Do not approve 1 or 2 RPS or start a 4h release-validation run until the
  causes are resolved and 30m is repeated on the corrected image. No production
  capacity/SLA claim; the older short warm run 60/60 at 1 RPS does not override
  these longer-run failures.


### Follow-up: fail-closed diagnostic cache audit

The original warm run aborted before persisting classified cache results, so its
`RuntimeError` cause cannot be established from that report. For subsequent
runs the harness now records sanitized per-object classifications, expected,
allowed, observed, verified and missing counts by synthetic team/triangle cap,
reason counts, and enumeration status atomically **before** propagating a failed
audit. It never reads unknown keys and never exports raw storage keys, signed
URLs, exception text, credentials or model contents. Validated entries carry
only the prior benchmark metadata and verification flags. Known entries are
streamed within the existing 24 MiB cap with separate GLB magic, reported size,
and HMAC checks. Unknown/duplicate keys, oversized or unreadable derivatives,
magic/size/HMAC failures, missing expected keys, inventory mutation, and listing
or snapshot failures all fail the audit; remaining known objects are still
classified when safe. A second inventory compares identities, sizes and ETags
in memory (only counts leave the audit), including same-size key replacement.
These are benchmark instrumentation changes, not a production cache change or
an explanation of the already-completed warm failure. Offline tests cover all
classes, partial-list evidence retention, valid gate, and same-size inventory
replacement. The existing cold and warm aggregate files remain unchanged.


## Corrected source warm 30m retest (2026-12-23): full schedule, gate still failed

[Sanitized retest aggregate](performance/v23-warm30-retest-local.json). Same
local image digest, same source fixture hashes, four Pod 1 CPU/2 GiB each,
one in-flight, fixed four teams, 0.5/1/2 RPS each scheduled for 600s. Unlike
first warm run, each Pod used the exact committed Render source `de8d96a`
exported from its Git tree, independent of the old image's bundled source.
All 21 files' path/content digest matched inside all four read-only mounts;
only production `workshop_render.http` INFO logging enabled, no compute
wrapper or monkeypatch. Logging overhead is present; these are separate local
experiments, not identical timing environments. 12/12 warmup in 58.921s
excluded from 2,100 timed arrivals.

| Load | Success / arrivals | HTTP503 | HTTP200/business422 | Success P50 / P95 / P99 | CPU core-s (sum) | Throttled s (sum) | Max pod cgroup / RSS HWM |
|---|---:|---:|---:|---|---:|---:|---|
| 0.5 RPS | 300/300 (100%) | 0 | 0 | 1.286 / 1.707 / 2.498 s | 391.536 | 17.536 | 1,167.18 / 1,365.30 MiB |
| 1 RPS | 598/600 (99.67%) | 1 | 1 | 1.350 / 1.883 / 2.783 s | 791.620 | 43.644 | 1,347.62 / 1,545.86 MiB |
| 2 RPS | 1,093/1,200 (91.08%) | 107 | 0 | 1.500 / 2.249 / 2.657 s | 1,625.349 | 112.091 | 1,410.44 / 1,608.86 MiB |

Full schedule, 1,991 successes, 108 controlled HTTP503, one non-overload
business422; no timeout, client drop, OOM or restart. 496 telemetry records,
2,112 request records (including warmup), final elapsed 1,877.016s including
setup, warmup, drain and audit. Per-Pod cgroup peak 68.9% of 2 GiB; resource
measurements are cumulative peaks per Pod, not summed peaks. Phase durations
with drain 600.000 / 600.906 / 601.406s; CPU per success 1.305 / 1.324 /
1.487 core-s. End-to-end P95 1.718 / 1.906 / 2.281s. Prior warm run and cold
results remain unchanged in earlier sections.

### Reproduced anomaly and strict diagnostic outcome

- Segment 2 sequence 541: synthetic team 1, machine+quadruped (`fab_dog`),
  Pod2 frame, Z rotation 17.286 degrees, hip 0.3259rad; HTTP200/business422,
  `Unsupported model or scene`. Built-in safe validation logger captured
  `BadZipFile` from `scene_budget.py:native_stats:102`, `_cached_stats:77`,
  `load:97`, `urdf.py:articulate:383`, `errors.py:decode_input:34`. All four
  pod log retrievals completed, one validation entry; no exception message,
  raw request bytes or credentials exported. This establishes an archive
  decode failure, not the origin of a corrupted archive or proof of a
  particular ZIP failure subtype.
- Derivative inventory 12 / 13 / 14 objects (98,226,336 / 106,274,020 /
  110,118,524 bytes). Final strict audit enumerated 14: **12 expected allowed
  derivatives successfully verified via scoped STS + HMAC and 2 unexpected
  keys rejected without reading; zero expected missing**, no other reasons.
  Key classification is unknown scope/source/cap tuple; not evidence that a
  particular source or cap changed. Exact original-key identities were never
  exported. Runner failed `cache-audit` RuntimeError, exit1 as intended.
- Actual full schedule completed, not interrupted. All five containers,
  one network, one volume and owned temporary source were removed, errors
  zero, independent run-label checks found no leftover resources. Raw logs
  remain private; aggregate reconciles report/log hashes. Root-cause diagnosis
  must now compare expected asset and whole multipart body length/hash at
  sender/receiver, and actual proxy cap. Do not repeat long load or claim
  production readiness until corrected integrity path and deterministic
  fault injection have been verified. Maintain 0.5 RPS as observed
  all-success phase only; 1/2 RPS neither pass, and no 4h acceptance yet.


### Opt-in ingress and proxy diagnosis (not capacity acceptance)

For an approved bounded diagnostic using the separately committed Render
integrity candidate, supply exact `--source-checkout` and full
`--source-revision` plus `--ingress-integrity`; optionally add `--trace-proxy`
for a **warm synthetic-only** run. Do not use the proxy wrapper in a normal
performance comparison or production. These modes are not enabled by default.
No real load was run to verify this harness change yet.

- Sender asserts immutable file part byte length/SHA256 before multipart
  encoding, and whole immutable encoded body SHA256, with distinct canonical
  numeric diagnostic sequence per warmup/phase/arrival. Hashes are transmitted
  only in the authorized request headers; logs and aggregate preserve expected
  byte counts and match flags rather than raw digests. Expected parts are the
  unique uploaded assets (shared arm instances do not double-count parts).
- The Render candidate's required-integrity and diagnostic flags are enabled.
  Correlation requires one complete body record and exactly the expected
  indexed part records for each admitted request, matching request sequence,
  Pod, action, byte sizes and hash/length/spool flags. Admission `Render worker
  busy` 503 correctly has no ingress logs; integrity or unexpected 503 remains
  a failed request, not normal overload. The first observed mismatch stops
  further offered work, preserves diagnostic evidence and audits already-written
  objects; diagnostic log mismatches at phase boundaries likewise fail closed.
- Optional read-only synthetic probe observes `proxy_model` and `put` without
  changing return values or production source. It emits numeric sequence/team,
  actual selected cap, source-face count and known synthetic source-match bool;
  never emits source hash, key or contents. A successful over-budget synthetic
  request must have its proxy record. Any changed cap/source, missing trace,
  or compute after an integrity rejection fails diagnostic correlation. For a
  put with known source-match, the harness can independently reconstruct its
  key in memory and identify an unexpected object as a specific observed
  synthetic cap/sequence. Unknown keys remain rejected and unread; a source
  mismatch cannot be attributed to an exact key solely from a boolean. The
  wrapper, extra hashing and logging have overhead; even a clean diagnostic
  cannot certify capacity or override prior 30m failed gates.
- Pure tests deterministically mutate a same-length multipart asset byte after
  signing, verify body and part digests differ, cover duplicate/missing and
  mismatched ingress records and busy admission, and verify an unmatched cache
  key can be linked to a synthetic observed cap without being read or exported.
  Real Linux and controlled I/O fault injection remain separate gated steps.


## Third warm diagnostic (2026-12-23): stopped on confirmed raw-body integrity failure

[Sanitized diagnostic aggregate](performance/v23-warm30-ingress-diagnostic-local.json).
Same image and public/synthetic fixture fingerprints, four Pod 1 CPU/2 GiB
limits, fixed four teams, planned 0.5/1/2 RPS x600s. Exact Render source
`7f58c5f` (runtime `ea9ca2c`), 22 tracked files and diagnostic wrapper were
independently read-only mount/fingerprint verified in all four Pods. Required
per-file and whole-body checks enabled, synthetic-only proxy trace enabled;
extra hashes/logging/wrapper change timing, so this **is not capacity
acceptance or an apples-to-apples performance comparison**.

| Load | Observed success / arrivals | Admission busy503 | Integrity rejection503 | P95/P99 success HTTP | CPU core-s / throttle s (sum) | Max cgroup/RSS HWM |
|---|---:|---:|---:|---|---|---|
| 0.5 RPS (complete 600s) | 300/300 | 0 | 0 | 1.800/2.317s | 395.797/16.496 | 1,157.23/1,356.77 MiB |
| 1 RPS (partial 559.484s) | 558/560 | 1 | 1 | 1.854/2.312s | 746.144/40.049 | 1,466.92/1,665.94 MiB |
| 2 RPS (not started) | Not observed | — | — | — | — | — |

Observed 872 request rows including 12/12 warmup (57.954s); 860 timed
arrivals, 858 successes. No timeout/drop/OOM/restart. 324 telemetry rows,
last sample at 1,229.875s elapsed. Phase 2 stopped at first explicit integrity
mismatch, not a transport disconnect or completed 30m run. 40 planned phase-2
and all 1,200 phase-3 requests were intentionally not offered. Pod cgroup
peak 1,466.92MiB, 71.6% of 2 GiB, no evidence of OOM.

### Precise failure boundary

At segment 2 sequence 559 / diagnostic sequence 200559 (team 3, dual_arm,
Pod4, preview-six), the declared and actual raw ASGI body lengths both equal
**31,444,666 bytes**, but **body hash match = false**. Sender expected the
same length; expected file lengths 18,012,172 / 11,767,297 / 1,663,860 bytes.
The response was HTTP503 `Asset transfer integrity check failed`; there were
zero part logs and zero compute/proxy records for that request. No file bytes,
raw hashes or storage key were logged or exported. This establishes differing
raw request content relative to the sender assertion **before multipart
file reads, ZIP/GLB decode, or proxy compute** for this observed incident.
It does not establish whether the mismatch originates within the sender's
HTTP stack, loopback transport/host-to-guest forwarding, kernel, ASGI receive
or diagnostic hash path; no hardware attribution or byte offset was measured.

The sender builds immutable file bytes, adds per-file hashes/length, joins
multipart parts once into immutable `bytes`, computes the whole SHA256 of that
exact object, and passes the same object unchanged to Python stdlib
`http.client.HTTPConnection` via fresh `POST` connections to each Pod's
published Windows loopback port. No retry or compression is used. The receiver
hashes bounded raw ASGI body chunks. Next isolate a transport-only deterministic
same-size synthetic echo, comparing Windows published loopback to container
sibling direct paths, raw HTTP and ASGI receive, per-block offsets; no native
Render or user/company content.

### Protected ingress and cache outcomes

- 871 admitted/other failure (one mismatch), one busy admission. The other
  **870/870 admitted whole bodies and 2,320/2,320 file parts matched** all
  size/hash/spool flags; 870 proxy traces, 12 puts, no cap/source-match
  anomalies, no computation for the rejected body. All four log collections
  complete. This is actual evidence the optional required-integrity path
  prevented this corrupt request from creating an invalid derivative.
- Strict audit **verified 12/12 expected scoped cache objects**, zero missing,
  unexpected or rejected objects and no other reasons; same 98,226,336 bytes
  at both phase snapshots. TLS/STS setup and restricted original-object
  operations passed as in prior runs. Audit success is not proof no other
  network corruption occurred; ingress experiment stopped at first mismatch.
- Runner exit 1 is the correct fail-closed decision. Exact cleanup removed
  five containers, one network and one volume, all owned temporary source/trace
  resources, no errors, independent run-label queries empty. Historical cold
  and both warm datasets unchanged. Do not approve 1/2 RPS or 4h capacity
  acceptance until transport root cause/mitigation and end-to-end validation.


### Private Linux sibling sender (same benchmark, alternate data path)

Optional `--linux-sender --ingress-integrity --mode warm` with exact
`--source-checkout` and `--source-revision`; keeps the same deterministic
0.5/1/2 RPS ×600s scheduler, four Render Pods at 1 CPU/2 GiB, four active teams,
public fixture hashes, protected PNG validation, warmup, strict scoped MinIO
audit and exact labelled teardown. Do not enable the optional proxy trace
wrapper for an uninstrumented-capacity comparison. Required byte-integrity
hashes/logging still add CPU overhead; this is a distinct local Linux
container-network experiment, not actual corporate K8s acceptance.

```
Windows orchestration and cgroup telemetry
  -> loopback small JSON control + SHA256 + synthetic sequence
Linux sibling (2 CPU / 2 GiB client budget, separate from Render)
  -> immutable multipart body constructed/signed locally, fresh HTTP connection
  -> direct private Docker DNS wk-long-<run>-render-N:8921
  -> actual Render worker; protected PNG decoded/validated inside sibling
  -> tiny hashed/correlated JSON receipt only back to host
```

The sibling mounts an owned snapshot containing the same synthetic GLB and
public URDF fixtures plus shared stdlib payload/client code read-only; verifies
all file SHA256/byte counts and code fingerprints, and announces Linux/read-only
readiness to the authenticated host control endpoint. The 31MB request and PNG
response never traverse the Windows published bridge on this path, only small
control receipts and the existing health/storage orchestration. The same
multipart boundary/options/part headers, asset and whole-body assertions,
sequence formula and stdlib request implementation apply in both sender modes.
Host scheduler remains open-loop and bounded at 12; sibling control permits
12 simultaneous requests. Per-request renderer HTTP latency is measured inside
the sibling; host end-to-end includes control and construction overhead. Sender
monotonic dispatch span, body-build and control-round-trip percentiles are
reported, separate client resources recorded at teardown, and do not enter
Render Pod resource denominators. No retries or hidden success reclassification;
unknown control receipt failure is explicitly uncertain, stops the run, and
cannot support successful geometry evidence. Source and sender fixtures are
exact run-owned resources, not production/network settings changes.

Example (only after approved load-slot and exact candidate verification):

```powershell
python benchmarks/v23_long_soak.py --fixtures $fixtures --output "$out\linux-sibling-warm30" --duration 30m --mode warm --cache on --source-checkout $checkout --source-revision $exactCommit --ingress-integrity --linux-sender
```

The shared payload/client extraction and sibling protocol have pure tests for
same immutable body/part hash and internal destination, invalid fixture digest,
bounded control spec, control receipt corruption and timeout without retry.
No actual sibling workload has yet been run as of this change; real execution
requires separately approved Docker slot and target candidate. A complete
local run with busy 503 still cannot claim its offered rate as all-success.


## Linux direct sibling warm test (2026-12-23): integrity failure reproduced

[Sanitized Linux direct aggregate](performance/v23-warm30-linux-direct-local.json).
Actual four Render Pods 1 CPU/2 GiB, normal source `61b3c81`, exact fixture and
image digests equal baseline; 22 tracked source files verified read-only inside
all four. Independent Linux sibling (2 CPU/2 GiB) verified code/fixture hashes
at startup, read-only mounted. Large multipart body constructed/hashed once
inside Linux and sent using fresh stdlib HTTP connections by private Docker DNS;
protected PNG validated in sibling, Windows loopback carries only small
SHA-checked/authenticated JSON command/receipt; no hidden retry. No proxy trace
wrapper. Required ingress hashes and normal logs add validation overhead, so
not an apples-to-apples baseline or official K8s SLA.

| Load | Actual successes/observed | HTTP429 | Busy503 | Integrity503 | Success P50 / P95 / P99 | Render CPU core-s / throttle s | Max cgroup/RSS HWM |
|---|---:|---:|---:|---:|---|---|---|
| 0.5 RPS partial 330.141s | 165/166 | 0 | 0 | 1 | 1.095 / 1.472 / 1.637s | 196.940 / 8.708 | 930.16 / 1,128.52 MiB |
| 1 RPS not offered | — | — | — | — | — | — | — |
| 2 RPS not offered | — | — | — | — | — | — | — |

Warmup 12/12 succeeded (56.360s); total 178 request rows, 166 timed; 104
telemetry rows and final elapsed 397.891s. Stop at first integrity mismatch;
134 phase-1 arrivals and all later phases intentionally not offered. No
observed timeout, drop, OOM/restart or HTTP429. Sender dispatched 166 actual
requests spanning 330.019s, body-build P95 59.530ms, host control round-trip
P95 1.531s, success E2E P95 1.547s. Sender lifetime CPU 10.657 core-s with zero
throttle and max cgroup119.67MiB of 2GiB, running/no OOM/restart; separate
from Render Pod CPU/MEM totals. These are partial measurements only and not an
accepted offered rate even at 0.5 RPS.

### Contradictory boundary reproduction and fail-closed outcome

Segment 1 sequence 165 / diagnostic sequence 100165 (team 3, dual_arm,
Pod2, frame), sender expected 31,444,685 bytes and receiver declared and
actual raw ASGI body lengths both **31,444,685**, body hash match **false**.
Response HTTP503 `Asset transfer integrity check failed`; zero part logs,
no ZIP/GLB parsing/compute after rejection per normal code guard. Proxy
trace was disabled, so no independent proxy trace observation is claimed.
Other **177/177 admitted body hashes and 472/472 parts verified**, no other
correlation failures. Strict cache audit passed **12/12 expected** HMAC/STS
verified keys, zero missing or unexpected objects, unchanged 98,226,336 bytes.

Since actual request generation and data transfer occurred inside the Linux
sibling-to-Render private bridge, Windows published model-byte forwarding
is **not necessary** for this reproduction. It does not establish whether
the corruption originates in the client HTTP stack, Linux bridge/kernel,
receiver ASGI/HTTP implementation, underlying host, or another component.
Raw expected/actual hashes were deliberately not persisted, only match flags
and byte lengths; the same immutable sender object was hashed then sent without
mutation. Do not assert a hardware cause. Next compare pure synthetic
same-container localhost versus Linux sibling bridge and independent Linux
loopback controls, raw HTTP/h11, per-block mismatch offsets; no native models
needed. No production configuration changes or 4h run authorized by this result.

Runner exit 1 correct, partial plan stopped. Exact cleanup removed six
containers, one network, one volume and owned private temp; errors zero,
independent run-label queries empty. All validation and cgroup logs reconciled
with recorded exact artifact hashes. Previous four experiment aggregates remain
unchanged. This is negative evidence for a full production capacity gate,
not an interruption or stalled run.
