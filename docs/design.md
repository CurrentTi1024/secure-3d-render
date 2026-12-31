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

生成服務自行提供七張真實視角，不呼叫此 Render。平台驗證 provider 交付檔案時不要求 Render 自產固定尺寸，也不增加強制 native 解碼或重畫依賴；使用者實際匯入、檢視、操作時，沿用私有 Render 能力與可理解的錯誤診斷。所有正式瀏覽器只接收 PNG 與批准的 scalar metadata。可接合法公開示範素材的離線原型不是正式幾何路徑。庫件尺寸鎖定、範圍/來源授權由 API 強制。權威來源和組裝固定依賴不因代理網格變更；邏輯保存覆蓋同一 asset ID，舊候選僅保留原子更新/依賴/回收需要，不提供可見歷史版本。

## 私有 API 與幾何

- 權威 schema 參閱上述 API 文件。POST /api/render/v1/{action}（舊 /api/v1/render/{action} 回 404）；GET /health/live、/health/ready、/health 是私有運維例外，所有其他 GET 不提供業務。私有 POST 使用單一 `X-API-Key`，API 與 Render 的 `WORKSHOP_INTERNAL_API_KEY` 必須一致。預設 `WORKSHOP_ENV=production`，僅接受 32–512 字元 URL-safe ASCII（A–Z/a–z/0–9/_/-）強金鑰；明確 development 可用 `test-internal`，不得使用瀏覽器端 API key。正式由 Vault 經 K8s Secret 注入，不寫入程式或瀏覽器；缺少、錯誤、重複 header 回 401，Bearer 不相容。GET /health/live、/health/ready 及舊 /health 不回任何憑證，只供私有探針。LOCAL_DEMO 只供隔離本機示範。
- actions：inspect、resize、urdf、rig、frame、preview-views、export；preview-six 暫為原生舊客戶和六張歷史資產的相容路徑，非新設計。JSON code/message/data，成功 binary 只在 private resize/export/urdf/demo/surface-cut-derive；HTTP transport errors 保留。嚴格 multipart、JSON、有限數值、Content-Length 及資產 size/SHA；RENDER_REQUIRE_ASSET_INTEGRITY=1 在內部 caller 對齊後啟用。摘要不符先拒絕再執行 native，明確 precompute HTTP503 + X-Render-Reject-Reason: asset-integrity，只有 caller 按其現行有限次重試規則重送。
- GLB 為靜態自包含，不取外部 URL。URDF 可獨立內置幾何，或包含唯一已展開 URDF 與依賴的 ZIP/未加密 7z；相依路徑必須唯一合法。非引用附件可為任意安全檔名／類型（含內嵌壓縮檔 bytes），不執行、不遞迴解壓；原始包不改寫。Native link / joint name 與 API catalog 同為 1–255 個可列印字元；scene instance ID／multipart alias 仍為 1–64 個 ASCII 安全字元。GLB/DAE/STL/OBJ/PLY 視覺網格支援範圍、材質與座標見 [技術鏈路](technical-pipeline.md)、[URDF 示例](urdf-worked-example.md) 及 [封裝規則](urdf-archives.md)。
- 場景 API 座標 mm、Euler 角度 deg；內部 GLB m、Y-up、+Z-front；URDF source m/rad，ROS Z-up 轉 Y-up。FK Tchild=Tparent×Torigin×Tjoint，支援 fixed/revolute/continuous/prismatic 與有效 mimic，工具依指定父連桿跟隨。量測為同一 scene/revision、同相機的兩個可見表面點間 Euclidean distance，無命中不回 0mm。不做 IK、物理碰撞或實機控制。
- 新 preview-views 依 iso、front、back、left、right、top、bottom 共七張 PNG；標準輸出 512×360，Robot Library 單節點匯入以私有 catalogQuality=true 產生 768×540 RGBA（2× supersampling，超 7 MiB base64 集合時整組降為 512×360，不改視角數）；舊資產不自動重建。前六方向保留精確相機及原畫面，top/bottom up=-Z；iso 自正 XYZ 等軸正交視角。互動 frame 採實際 CSS viewport 比例（每軸 64..1600，最大 700000 像素，省略維持 1000×700）；縱向 span 為 mm，auto fit 同時包含橫向界限，精確 pick/measure 使用同一 viewport 與相機。舊 editor iso preset 與獨立裁切/七視角固定投影不變。可選背景/選中層及有限相機 metadata 實現 2D 拖曳，解碼後原子換幀。

## 資源預算與動態 LOD

| 範圍 | 目前保護上限 |
|---|---|
| 單檔 / 私有請求 | 32 MiB；scene aggregate 64 MiB；multipart body 68 MiB；24 場景實例／rigs／獨立 parts／display LOD descriptors（品質優先） |
| Static GLB exact | 1M faces/source；exact scene 1.5M；exact merged GLB optional ≤32 MiB |
| Static GLB display-only | 1.5M original faces/source；3M per-occurrence original scene、1M rendered scene；原始 >1M 的 cap ≤750k |
| 解碼 | 7M accessor 元素、4.5M decoded vertices、aggregate 2048 scene visuals；embedded texture 最大邊長4096，generic unique 和 expanded pixel budgets 各32M；更多細則見 glb.py 與 assembly.py |
| Native URDF | FK/links/visual 原樣使用；protected floor 超過 display budget 直接拒絕，不偷偷降低 native geometry |
| 私有 surface cut | [獨立限制及安全 gate](surface-cut.md)，預設關閉 |

候選分支以私有協議的 `MAX_SCENE_INSTANCES` 統一上方四個數量校驗。這不是面數、模型 bytes、texture、vertex、archive expansion 或 worker 並行上限的放寬；48 候選歷史壓測仍保留；2027-01-01 因畫質與近百萬面負載回落至24，API與Web必須使用相同有效容量。見 [48 候選實測](verification/fab-capacity-48-candidate-20261231.md)。

Display `frame` / `preview-views`（舊 `preview-six`）透過 `interactionProxy:true` 選用。傳回 approximate/originalTriangles/renderedTriangles；原始 AABB envelope dimensionsMm 保守、非精確表面量測。Exact pick/measure/export 不用 proxy，超 exact ceiling 時拒絕，可隔離較小模型操作。

分配：令 n_i 為 source faces，r_i 為可見實例數，d_i² 為已縮放 bounds diagonal²，B=1M。先保護 URDF、小模型（≤4096 faces），大型 static source floor=max(4096, ceil(0.1×source ceiling))；以 sqrt(n_i)×sqrt(clamp(d_i²/median(d²),1/16,16)) water-fill，按 r_i 扣預算。為穩定 cache 可降至安全的 32,768 面分桶。VTK DecimatePro 保持 topology/boundary，sample surface drift 和 AABB drift ≤0.5% diagonal，逾界拒絕；不保證 Hausdorff 完整誤差。原始 bytes 不變。
進程內只保存 scoped serialized proxy（24 MiB/6 entries）及 32 個 stats entries；選用 [私有共享 derivative cache](shared-proxy-cache.md) 預設關閉，無 scope 不重用。Native per-link LOD 未進入 production，為 [離線研究](urdf-display-lod-study.md)。

## CPU、健康與故障

啟動由 native thread warm render 判定真實 backend（llvmpipe/software/gpu/unknown）；CPU/GPU mode 不符合即 fail closed。單 native executor，WORKER_MAX_INFLIGHT 預設 1；503 + Retry-After 1 保持有限背壓，取消或 API 90s timeout 不提前釋放 native permit，native stall watchdog 120s。Egress 另限 2 slots／30s；禁止直接 kill native thread。Docker native shutdown 10s bounded drain + explicit uvicorn 15s shutdown deadline；K8s startupProbe 5s×12、readiness 5s×2、liveness 10s×3、terminationGracePeriodSeconds=30，外部 process supervisor 必須接管 restart。所有 probe 私有，Docker healthcheck 本身不會 restart。

K8s Render 容器探針（僅 Pod 網路，不經公開 gateway），startup 和 readiness 查既有 cached warm-render 結果與 native worker 狀態；正常忙碌不影響 readiness，drain 或超過 stall timeout 才回 HTTP 503。liveness 檢查 HTTP event loop 以及既有 native worker cached stall 時戳，無 PG、MinIO、實際渲染或排隊等待；僅確認執行中 native 超過 stall timeout（預設 120s）才回 503，正常忙碌、啟動及 intentional drain 仍為 200。K8s 原 livenessProbe 因持續 stall 失敗即可自動重啟，readiness 先移除卡住 Pod；未真正完成的 native 工作不提前釋放 permit。Docker healthcheck 本身不會 restart，Compose-only 部署仍需監督／告警機制。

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

### GLB 匯入編輯儲存相容性

原始 GLB → 結構/URI/graph/展開預算檢查 → 離線固定版本 KTX2 Basis 紋理解碼子程式（ETC1S/UASTC；必要時採檔案已有較低 mip） → 獨立 Draco/Meshopt/quantization/sparse/strip/fan/instancing/UV 解碼子程式 → core GLB 驗證 → VTK CPU。預覽及 exact 幾何操作從同一份完整三角表面出發；不以減面的 display proxy 作精確量測／匯出。來源相機不控制 Workbench 相機，不可吞掉同一 node 的 mesh/children；驗證 active scene 原始 primitive/triangle 計數等於載入後計數。已知材質擴充在合法 core fallback 下提供近似；`FB_ngon_encoding` 是多邊形重建提示，不是材質；可使用已存在三角面，不宣稱重建原始 n-gon。未知 required geometry/texture extension 保持明確不支援；不對外取得 URI。

不將作者自訂 GLB `extras` 內碰巧同名的 URI、extensions、sparse、targets 當作真實資源或幾何宣告；實際 resource URI 檢查不變。原始包帶未知 chunk 時，compat 驗證每個 chunk 長度、對齊、唯一 JSON/BIN，再只將 JSON/BIN 傳入核心 decoder。Opaque chunk 不解析、不執行；原始 bytes 永不改寫。含 opaque chunk 的尺寸校準以既有原始物件＋經驗證 logical scale 保存，避免 metadata 丟失。精確 surface-cut 仍受既有 core capability 與資源邊界限制。Exact compose 的 bufferViews/accessors 8192 與 import envelope 對齊，其他 native 預算不變。

- 顯示：每 GLB 32 MiB、靜態 display source 150 萬三角、scene 原始 300 萬/顯示 100 萬，實際 native 貼圖 32M 像素，單邊 4096；高解析 PNG/JPEG 在原始 metadata 超額前受驗證（最大 8192 px、128M unique pixels）後僅製造 bounded display texture。KTX2 使用已有 mip 降低顯示紋理負載，未提供安全 mip 或仍超額則回明確資源錯誤。所有 core map reference 均計入每 primitive、instance 展開預算。原始物件不被 Render 更新；真實來源仍是 MinIO。
- 匯出/尺寸：exact GLB 未減面。以已驗證 core GLB 原始 binary accessor 與索引重定位組裝，保留所有 core PBR 參數／貼圖、TEXCOORD_n、TANGENT、node transform；重複 source 共用資料，實例各自 world transform。exact UV transform 可烘成新的 UV channel，不覆寫既有通道。來源超出 exact 貼圖/面數/檔案容量回明確 budget；API 以原始內容與已驗證 logical scale/組裝 manifest 為權威，不默默降低原檔。若單模型尺寸校準會去掉原始 FB_ngon 或豐富/未知 optional 材質 metadata，專用診斷 `GLB exact resize would discard original material data.` 交由 API 保存原始物件與尺寸 scale。組裝的可選衍生 GLB 為 core 靜態交換用途，原始來源仍保留。URDF articulated exporter 經 native mesh/rig 轉換，不保證保留所有 authoring GLB 擴充 metadata。
- VTK 核心材質：baseColor factor × sRGB 貼圖 × COLOR_0，OPAQUE/MASK/BLEND alpha，金屬／粗糙度、normal、occlusion、emissive，CPU 中性 studio IBL、雙面檢視。非 baseColor UV channel、非 base map UV transform、原始 tangent、normal scale／occlusion strength、transmission/volume 等專屬材質視覺效果不承諾與作者工具相同；幾何拾取不把透明紋理當真實裁切。
- Native 安全：每子程式 wall timeout 28s、場景累計 35s；Node heap 192 MB、WASM 256 MB、32 MiB output、CPU 限制與 cgroup memory envelope 不變。Basis 與 geometry codec 拆開，virtual address cap 分別 2304/2560 MiB（是虛擬位址空間、非容器實際 RSS），仍須正式 2GiB/1CPU 容器壓測。材質/geometry/外部 URI、資源、decoder 暫時不可用診斷分離。
- URDF 連桿：優先 authored visual。完全沒有可顯示三角 visual 的實際 collision mesh 才做近似 fallback，在 log 記錄數量；不畫碰撞 primitive、不吞掉缺失或壞 visual。既有已儲存預覽不自動更新；需要以原始包重新取圖。

### 2026-12-29 · 共用 CPU raster 反鋸齒

Catalog 七視角與 3D 編輯最後一幀使用同一 `scene_renderer / set_camera / capture`；純 Canvas2D 前端保留 PNG、相機資料、圖層供操作動畫，永不為繪圖傳回原始 GLB/URDF。既有 catalog ISO 為真正等角、editor ISO 為既有斜視角，不因 AA 變更相機。Regular preview 512×360 維持 2× 樣本；catalog 768×540 根據實際渲染（含重複實例）面數 ≤300,000 採 2.5×（1920×1350），較密集仍採 2×（1536×1080）。Editor 最終高頻 frame 優先成本與並發：native viewport 直接輸出；僅在實際渲染 ≤300,000 faces、viewport 寬高皆可被 4 整除且 1.25× 採樣後仍 ≤原有 700,000 pixels 時採 1.25×。1000×700 預設 viewport、密集場景及非精確比例一律 native。Catalog 最大 2,800,000 採樣像素限制不變。Editor 採快速 PNG level 2，選取單一 owner（可含多個 URDF links）且場景無其他 owner 時直接重用 composite image 為 selected layer，以同尺寸透明 PNG 為背景，避免兩次重複 native Render；多 owner 保留原本獨立圖層。兩點量測不增加 raster；native pick、camera、viewport、視角與回應欄位保持不變。Pillow premultiplied RGBA BOX 面積採樣保留透明邊緣，不用 Lanczos ring；七視角 response fallback 與現有 8MiB envelope 不變。無新 API 欄位、無瀏覽器 3D engine、無幾何降面變更。有限 2GiB/1CPU cgroup 正式壓測仍須執行；單 native admission 不變，512MiB/1GiB 不應承諾支援密集模型。

### URDF GLB visual 局部座標相容（2026-12-31）

[真實型號七視角復現與決策](verification/glb-urdf-axis-20261231.md)。URDF root 仍是 ROS Z-up → Render glTF Y-up。標準 Y-up GLB 內嵌 visual 的局部輸入如需逆轉換，僅於有多個一致且完整有效 collision STL 證據時套用；舊 raw ROS GLB 或代償 origin、缺乏/衝突證據保留原行為。原始 bytes、joint/FK、模型三角面與 standalone GLB 不變。preview、rig、frame、attachment 和 export 共用同一 articulation，不允許按視角變動 convention。

## 2027-01-01：場景品質優先的更新（取代 48 候選）
本版有效上限24，保留資產、持久 LOD、來源去重與權限；48 歷史測試結論不作正式放行。初次 editor frame 使用對應 viewport aspect 的投影包圍盒 fit，留 12% 邊距；顯式 center/span、canonical cut、固定七視圖相機不變。輕場景≤300k 可 1.5×（≤1.6M 採樣像素），中場景≤600k 可 1.25×（≤1.1M），其他 native。顯式 `detailPreview:true` 僅不選中且無 points 的 display-only frame 允許≤1.8M 輸出像素，單張 PNG；輕／中場景額外採樣仍受2.8M總採樣上限。普通編輯 viewport ≤700k 不變，不增加拖曳請求。見 [同源場景畫質／負載測試](verification/fab-quality-20270101.md)。

### 末端工具安裝

API 從已驗證 URDF rig.links 推薦明確的法蘭名稱（包括可判定的左右法蘭）；不把 tool0、感測器、全部 leaf 或不明廠牌別名直接定義為相同安裝面。推薦是 UI 提示，不是新的合法連杆白名單。普通 GLB 可作為 child，不能當作無明確 link 的父件。已有 parentId/linkId 的組裝與 pin 模型仍可讀。

Scene manifest 維持 parentId/linkId/positionMm/rotationDeg，不增加 PG 表；掛載時局部座標由預覽確認，Render 已有 FK＋世界轉換。選中實例的 frame 附帶由同一實際場景解析的 selectedWorldPose（mm / XYZ Euler degree），供解除安裝時保留世界位姿。前端僅接受與當前 instance/場景/相機請求一致的結果；取消預覽不更改 manifest；正式儲存仍是唯一資產更新入口。不新增高頻 HTTP 或暴露模型 bytes。
