# Robotic Workshop V2.4 · Render 技術設計

跨倉唯一正式設計：API 倉庫 [V2.4 契約、PG/ERD 與七 AP 圖](https://github.com/CurrentTi1024/secure-3d-render-api/tree/main/docs/v2.4)，其中 Render_Service_API_v2.4.md 定義私有 HTTP 與公開 editor API。本頁不複製 PG、MinIO 物件路徑、SSO、生成 callback schema；避免多份契約漂移。Render 無 PG、AI job、生成 quota。

## 資料鏈與責任

```mermaid
flowchart LR
  UI["React：工作副本、PNG、量測"] <-->|"公開 POST /api/workbench/v1/{feature}/{function}"| API["Workshop API：授權、原子保存"]
  API <--> PG[("PG 中繼資料")]
  API <--> MinIO[("私有來源／PNG")]
  API <-->|"私有 POST：來源 bytes、options / PNG 或私有 binary"| Render["FastAPI：邊界、admission"]
  Render --> G["GLB／URDF 檢核、FK、場景組裝"]
  G --> V["VTK + Mesa llvmpipe：原生算圖"]
  V --> Render
```

生成服務自行提供七張真實視角，不呼叫此 Render。平台先驗證資料再轉交私有 Render；所有正式瀏覽器只接收 PNG 與批准的 scalar metadata。可接合法公開示範素材的離線原型不是正式幾何路徑。庫件尺寸鎖定、範圍/來源授權由 API 強制。權威來源和組裝固定依賴不因代理網格變更；邏輯保存覆蓋同一 asset ID，舊候選僅保留原子更新/依賴/回收需要，不提供可見歷史版本。

## 私有 API 與幾何

- 權威 schema 參閱上述 API 文件。POST /api/render/v1/{action}（舊 /api/v1/render/{action} 回 404）；GET /health/live、/health/ready、/health 是私有運維例外，所有其他 GET 不提供業務。私有 POST 使用單一 `X-API-Key`，API 與 Render 的 `WORKSHOP_INTERNAL_API_KEY` 必須一致。預設 `WORKSHOP_ENV=production`，僅接受 32–512 字元 URL-safe ASCII（A–Z/a–z/0–9/_/-）強金鑰；明確 development 可用 `test-internal`，不得使用瀏覽器端 API key。正式由 Vault 經 K8s Secret 注入，不寫入程式或瀏覽器；缺少、錯誤、重複 header 回 401，Bearer 不相容。GET /health/live、/health/ready 及舊 /health 不回任何憑證，只供私有探針。LOCAL_DEMO 只供隔離本機示範。
- actions：inspect、resize、urdf、rig、frame、preview-views、export；preview-six 暫為原生舊客戶和六張歷史資產的相容路徑，非新設計。JSON code/message/data，成功 binary 只在 private resize/export/urdf/demo/surface-cut-derive；HTTP transport errors 保留。嚴格 multipart、JSON、有限數值、Content-Length 及資產 size/SHA；RENDER_REQUIRE_ASSET_INTEGRITY=1 在內部 caller 對齊後啟用。摘要不符先拒絕再執行 native，明確 precompute HTTP503 + X-Render-Reject-Reason: asset-integrity，只有 caller 按其現行有限次重試規則重送。
- GLB 為靜態自包含，不取外部 URL。URDF 可獨立內置幾何，或包含唯一已展開 URDF 與依賴的 ZIP/未加密 7z；相依路徑必須唯一合法。GLB/DAE/STL/OBJ/PLY 視覺網格支援範圍、材質與座標見 [技術鏈路](technical-pipeline.md)、[URDF 示例](urdf-worked-example.md) 及 [封裝規則](urdf-archives.md)。
- 場景 API 座標 mm、Euler 角度 deg；內部 GLB m、Y-up、+Z-front；URDF source m/rad，ROS Z-up 轉 Y-up。FK Tchild=Tparent×Torigin×Tjoint，支援 fixed/revolute/continuous/prismatic 與有效 mimic，工具依指定父連桿跟隨。量測為同一 scene/revision、同相機的兩個可見表面點間 Euclidean distance，無命中不回 0mm。不做 IK、物理碰撞或實機控制。
- 新 preview-views 渲染 front、back、left、right、top、bottom、iso 共七張 PNG；標準輸出 512×360，Robot Library 單節點匯入以私有 catalogQuality=true 產生 768×540 RGBA（2× supersampling，超 7 MiB base64 集合時整組降為 512×360，不改視角數）；舊資產不自動重建。前六方向保留精確相機及原畫面，top/bottom up=-Z；iso 自正 XYZ 等軸正交視角。互動 frame 採實際 CSS viewport 比例（每軸 64..1600，最大 700000 像素，省略維持 1000×700）；縱向 span 為 mm，auto fit 同時包含橫向界限，精確 pick/measure 使用同一 viewport 與相機。舊 editor iso preset 與獨立裁切/七視角固定投影不變。可選背景/選中層及有限相機 metadata 實現 2D 拖曳，解碼後原子換幀。

## 資源預算與動態 LOD

| 範圍 | 目前保護上限 |
|---|---|
| 單檔 / 私有請求 | 32 MiB；scene aggregate 64 MiB；multipart body 68 MiB；24 場景實例 |
| Static GLB exact | 1M faces/source；exact scene 1.5M；exact merged GLB optional ≤32 MiB |
| Static GLB display-only | 1.5M original faces/source；3M per-occurrence original scene、1M rendered scene；原始 >1M 的 cap ≤750k |
| 解碼 | 7M accessor 元素、4.5M decoded vertices、aggregate 2048 scene visuals；embedded texture 最大邊長4096，generic unique 和 expanded pixel budgets 各32M；更多細則見 glb.py 與 assembly.py |
| Native URDF | FK/links/visual 原樣使用；protected floor 超過 display budget 直接拒絕，不偷偷降低 native geometry |
| 私有 surface cut | [獨立限制及安全 gate](surface-cut.md)，預設關閉 |

Display `frame` / `preview-views`（舊 `preview-six`）透過 `interactionProxy:true` 選用。傳回 approximate/originalTriangles/renderedTriangles；原始 AABB envelope dimensionsMm 保守、非精確表面量測。Exact pick/measure/export 不用 proxy，超 exact ceiling 時拒絕，可隔離較小模型操作。

分配：令 n_i 為 source faces，r_i 為可見實例數，d_i² 為已縮放 bounds diagonal²，B=1M。先保護 URDF、小模型（≤4096 faces），大型 static source floor=max(4096, ceil(0.1×source ceiling))；以 sqrt(n_i)×sqrt(clamp(d_i²/median(d²),1/16,16)) water-fill，按 r_i 扣預算。為穩定 cache 可降至安全的 32,768 面分桶。VTK DecimatePro 保持 topology/boundary，sample surface drift 和 AABB drift ≤0.5% diagonal，逾界拒絕；不保證 Hausdorff 完整誤差。原始 bytes 不變。
進程內只保存 scoped serialized proxy（24 MiB/6 entries）及 32 個 stats entries；選用 [私有共享 derivative cache](shared-proxy-cache.md) 預設關閉，無 scope 不重用。Native per-link LOD 未進入 production，為 [離線研究](urdf-display-lod-study.md)。

## CPU、健康與故障

啟動由 native thread warm render 判定真實 backend（llvmpipe/software/gpu/unknown）；CPU/GPU mode 不符合即 fail closed。單 native executor，WORKER_MAX_INFLIGHT 預設 1；503 + Retry-After 1 保持有限背壓，取消或 API 90s timeout 不提前釋放 native permit，native stall watchdog 120s。Egress 另限 2 slots／30s；禁止直接 kill native thread。Docker native shutdown 10s bounded drain + explicit uvicorn 15s shutdown deadline；K8s startupProbe 5s×12、readiness 5s×2、liveness 10s×3、terminationGracePeriodSeconds=30，外部 process supervisor 必須接管 restart。所有 probe 私有，Docker healthcheck 本身不會 restart。

K8s Render 容器探針（僅 Pod 網路，不經公開 gateway），startup 和 readiness 查既有 cached warm-render 結果與 native worker 狀態；正常忙碌不影響 readiness，drain 或超過 stall timeout 才回 HTTP 503。liveness 僅檢查 HTTP event loop 程序可回應，無 PG、MinIO、渲染、排隊等待；native 長時間卡住仍可能 liveness 200，但 readiness 503，應由營運告警與程序監督處理。

```yaml
startupProbe:
  httpGet: {path: /health/ready, port: 8921}
  periodSeconds: 5
  timeoutSeconds: 3
  failureThreshold: 12
readinessProbe:
  httpGet: {path: /health/ready, port: 8921}
  periodSeconds: 5
  timeoutSeconds: 3
  failureThreshold: 2
livenessProbe:
  httpGet: {path: /health/live, port: 8921}
  periodSeconds: 10
  timeoutSeconds: 3
  failureThreshold: 3
```
四 Pod 建議每個 request/limit 1 CPU、RAM limit2GiB，request 1.5–2GiB。依 [容量實測與 RPS 公式](verification/render-2g-capacity-20261224.md)；1GiB/舊 baseline 是歷史比較，不是現行建議。私有傳輸偶發同長不同 SHA 的底層根因未確認，已具 per-part integrity 防護，詳 [測試證據](verification/ingress-integrity-20261223.md)。

## 整站 Compose 邊界

API 倉庫提供唯一整站 Compose；Render 以容器 `0.0.0.0:8921` 監聽、只在 private Docker network 供 `RENDER_URL=http://render:8921` 使用。無主機 publish，Web 不直接呼叫 Render；容器內 health loopback 不影響使用者 LAN/公司網址，公開 host 由編排配置。私有 token 與 API 一致且只在 runtime 注入。啟用每個 multipart asset SHA/bytes 驗證；CPU 1/2GiB 建議值、native admission = 1、OpenBLAS/OMP/VTK 單執行緒。主資產 PG/MinIO 屬 API，外網/公司儲存切換不改 Render。Compose 止程 grace ≥30s；health 狀態不等於自動重啟，正式 orchestrator 必須管理 liveness。

## 代碼入口

src/workshop_render/main.py 統一 HTTP 邊界；protocol.py/strict_json.py/ingress_integrity.py 驗證；geometry/ 解析、FK、LOD、組裝；scene.py 組合 compute；renderer.py VTK；runtime.py/scheduling.py native 生命週期。surface_edit.py/surface_edit_worker.py 為隔離子進程、feature gate，沒有公開 solid cavity 路由。非必要研究工具與正式 runtime 分離。

## GLB 真實正交影像裁切（2026-12-25 功能分支）

surface-prism-v2 以 canonical source PNG + projectionId 將瀏覽器 2D 框選映射至模型 authored frame，使用有深度的矩形、圓／橢圓或簡單凹多邊形 prism，僅移除表面。共用 GLB writer，保留材質、UV、SHA/revision fence、anchor 守衛、native 資源限制。完整 [私有契約與流程](surface-prism-v2.md)，正式服務預設關閉，V1 留作相容，不提供 solid cavity。

### 2026-12-28 GLB preview compatibility
原始 GLB → framing/URI/graph/decoded budget preflight → 已知壓縮/UV/instancing 由離線固定版本 Node/WASM 子進程解碼（每檔最多 28s，場景轉換累計 35s 減少服務卡死風險）→ Python/WebP PNG conversion → 既有核心 geometry/texture 檢查 → VTK preview/inspect/frame。原檔不被改寫。未知 optional extension 僅當 core fallback 驗證通過才忽略；物理材質預覽採 base-color 近似，非完整 glTF PBR。未知 required codec（如無 fallback 的 BasisU/KTX2）、動畫、skin、morph 不假裝支援；對應診斷區分資料、資源及暫時不可用。
