# Robotic Workshop V2.4 · 驗證證據索引

目前基線 Render main 4370415、API 5c4644e、Frontend 31570cc；對應 remote CI 均成功。正式公司 provider、K8s/SSO 與實際 Fab 仍需驗收，[放行門檻](release-todo.md)。不要把不同來源、不同時點或重疊套件的測試數加總。

| 實測範圍 | 現行證據 |
|---|---|
| Render 完整回歸/安全 | [整合驗收 259/259 Windows、0 skip](verification/v24-integrated-render-20261224.md)、[獨立原生輸入安全審查](v24-render-independent-audit-20261224.md)、[健康與私有契約](verification/v24-render-contract.md) |
| 真實三倉入口 | [API V2.4 最終整合證據、四階段設計](https://github.com/CurrentTi1024/secure-3d-render-api/tree/main/docs/v2.4)。實際本機 PG16/MinIO/VTK CPU：API290/290；前端54 unit、12 Chromium suites、18步示範。Text Check 使用可控 synthetic provider，不宣稱正式服務通過。 |
| 真實七 PNG | 既有六 PNG byte identical、新等角真實 raster、關節變化；Linux1CPU/2GiB 實際 Uvicorn，舊階段結果見[歷史證據](verification/baseline-acceptance-20261216-23.md) |
| CPU 容量 | [最新 2GiB 四 Pod dense + mixed](verification/render-2g-capacity-20261224.md)；1GiB 歷史 [G5 dense](verification/v24-g5-capacity.md)、[四 Pod](verification/baseline-four-pod-capacity-20261223.md)、[混合 vendor](verification/baseline-mixed-vendor-capacity-20261223.md)。各資料保留原始 JSON 和 source hash，1GiB 舊結果不當作最新建議或 SLA |
| GLB 裁切 | [現行規格與獨立測量](surface-cut.md)，密集源結果 [JSON](verification/surface-cut-dense-results-20261224.json)，歷史研究 [surface](glb-edit-study-20261223.md)／[solid](glb-manifold-study-20261223.md)、[原始低面數 HTTP 測量](surface-cut-private-http-results-20261223.json)。預設 off |
| URDF | [實際載入面數](robot-library-public-triangle-inventory.md)、[原生獨立 LOD feasibility](urdf-display-lod-study.md)。後者為研究，不啟用於正式 Renderer |
| 傳輸韌性 | [來源 byte 完整性診斷與驗收](verification/ingress-integrity-20261223.md)，僅證據支持防護有效，不聲稱原始 Windows/Linux 間資料損壞根因已查明 |
| 早期量測與產品 UI | [原始日期/commit 紀錄](verification/baseline-acceptance-20261216-23.md)、[初期容量](capacity.md)、[動畫](verification/baseline-animation-review-20261218.md)、[首輪發布](verification/baseline-release-review-20261218.md)、[編輯器](verification/baseline-editor-gate-20261221.md)及 [20 項復審](verification/baseline-release-review-20261221.md)。這些只保留可追溯證據，不是第二套設計。 |

重跑：root 安裝 requirements-prod.txt、pytest==9.2.0、httpx==0.29.0、ruff==0.17.8，設定真 CPU backend，`PYTHONPATH=src python -m pytest -q -rs -p no:cacheprovider`，`python -m ruff check src tests`；CI [render-checks.yml](../.github/workflows/render-checks.yml) 另外實際 build/smoke 容器、隔離密集裁切。GPU 與生產負載未認證。

## 文件整理分支回歸（2026-12-24）

chore/workshop-v24-cleanup 基於 main 4370415；正式 src、Dockerfile、依賴未變。Windows Python 3.12.14、VTK9.7.3、實際 CPU backend；pytest 9.2.0 全部 **259 passed in 14.71s，0 skip**，Ruff src/tests 通過。私有 transport 測試中立命名而非移除。舊格式相容、歷史量測與研究證據保留；主線由公司端合併。

## V2.4 Compose 候選回歸（2026-12-24）

`feat/workshop-v24-compose` 基於已驗收清理 48898f5；Windows Python3.12.14、VTK9.7.3、Mesa CPU：**259/259，0 skip，11.43s**，Ruff PASS。實際重新 build Linux Docker 1CPU/2GiB 且不發布任何 Render port，5 個 synthetic indexed vertex case 全部真 HTTP/PNG 與 exact budget 檢查通過，無 OOM、來源 SHA 不變：[25 萬／50 萬頂點資料](verification/vertex-budget-sweep-20261224.md)。這是本機隔離短測，不是 formal Image2CAD 產物或公司容量驗收。整站 Compose E2E 於 API repo 統一記錄。

## 2026-12-25：GLB 視覺裁切 V2 驗收（功能分支）

Runtime d0718e3：Windows Python3.12 + VTK/MinIO/7z 完整回歸 310/310，0 skip、Ruff PASS；Linux CPU 私有 source/preview/derive 12/12，含 100萬面三形狀 preview 3.97–4.10s，derive 2.17–2.57s，1CPU/2GiB cgroup peak 960.67MiB、OOM/restart=0。6 無效輸入可控拒絕，外邊裁切非零 anchor 供 API 拒絕；source/derived SHA、圖片/材質一致。跨倉 API 407/407 及會員 Web 36 POST 全四形狀與儲存/重開七視角通過。隔離資源已清理；正式公司環境尚未驗證。[技術文件](surface-prism-v2.md)／[機器結果](verification/surface-prism-v2-http-20261225.json)。

### 2026-12-25 Catalog 七向品質

見 [24 組實際 URDF／168 圖驗證](verification/catalog-seven-view-quality-20261225.md)，Windows 27 項相關回歸全通過；公司異常原檔及 Linux 生產資源驗收待補。

## 2026-12-26：私有 Render API Key

fix/workshop-company-regressions：實際 Linux CPU image（原有 VTK runtime）掛載候選程式，安裝與 CI 相同測試依賴；python -m pytest -q -rs -p no:cacheprovider 為 **334 passed in 11.04s，0 skip**；python -m ruff check --no-cache src tests 通過。從候選 Dockerfile 實際建置，兩組隔離 --network none --read-only --cpus=1 --memory=2g 容器內真實 Uvicorn HTTP，各驗證 missing/wrong/duplicate/comma-joined/legacy Bearer 五種 401，合法 X-API-Key 各回七張解碼可用 512×360 PNG；健康探針 ready，OOM=false、restart=0；實際 production + test 啟動失敗。清理本次容器；無公開埠、未推 image。公司 Vault、K8s 及外部 AI provider 尚需實際切換。

同日最終兩 key 契約將配置收斂為 WORKSHOP_INTERNAL_API_KEY；開發只支援 test-internal（或強金鑰），公開 test-browser 與舊短 key 均拒絕。重跑 Linux CPU 全集 346 passed in 11.38s，0 skip，Ruff PASS。重新 build 隔離容器正式/開發模式各測 10 個缺少/錯誤/重複/合併/舊標頭及兄弟服務/瀏覽器 key 回 401，正確 key 回 7 張有效 PNG、health ready；兩容器 OOM=false/restart=0；正式拒絕四種弱 key 啟動 4/4。

## 2026-12-27：AP 前綴候選分支驗收

第一次同基準 `132a921` 的候選改動於隔離 Linux Dot Cloud 開發機、CPU 渲染、Python 3.12、VTK 9.7.3、Mesa OSMesa/llvmpipe LLVM 19.1.7、NumPy 2.5.5、Pillow 13.0.0、FastAPI 0.168.4 實測，固定依賴及核對 SHA256 的 Debian libOSMesa 套件，全部 347 passed in 17.24s、0 skip，Ruff PASS。

獨立 loopback-only Uvicorn 真實 HTTP，production 設定、臨時強 X-API-Key、`RENDER_REQUIRE_ASSET_INTEGRITY=1`、合成 block GLB：GET /health ready=true/backend=llvmpipe、POST /health 405；舊前綴有正確 key 仍 404，新前綴缺 key 401、GET 405、未知 action 404、production demo 404；正確新 POST preview-views + 實際 per-file SHA256/bytes 取得 front/back/left/right/top/bottom/iso 全部七張 PNG（逐一 Pillow 解碼 512×360），Cache-Control: private, no-store。臨時 worker 已停止。

雲端重啟後自相同基準重建候選前綴變更：git diff --check 與 Ruff 再次通過；核對相同 Debian OSMesa SHA256，重新實際執行全部 347 passed in 14.28s、0 skip。遠端 CI 待驗收，未執行新 Docker image build、公司 K8s/SSO、跨倉正式 upstream 或 GPU。

## 2026-12-27：Kubernetes 私有健康探針

GET /health/live 程序存活與 GET /health/ready native readiness 分開，舊 GET /health 保留 readiness 相容入口。測試覆蓋啟動未完成、正常、忙碌、卡住超過 stall timeout、drain；正常 native 工作持續中兩個新探針與相容入口仍各於 0.7s 內回應，未占用 native slot。POST 探針 405、業務缺 key 401、公開業務前綴探針 404。隔離 Linux CPU 依賴同上，Ruff PASS，全部 348 passed in 13.35s、0 skip；git diff --check PASS。最初新增測試的 Starlette State 清理錯誤已修正且全量重跑通過。獨立實際 production Uvicorn warm render 取得 llvmpipe（LLVM 19.1.7），GET /health/live=200 alive=true、GET /health/ready=200 ready=true/backend=llvmpipe、GET /health=200；Cache-Control private,no-store，POST 均 405，缺 key 業務 401，非實際探針路徑 404。隔離程序已停止。Docker readiness healthcheck 與 CI smoke 已更新；公司 K8s 真實 deployment 尚待現場驗證。

## 2026-12-28：GLB 匯入候選修正

隔離 Linux Python 3.12.16、trimesh 5.2.6、VTK 9.7.3、EGL/llvmpipe CPU（非公司部署、非 GPU）：
- 基準：標準 GLB 可 inspect、混合 URDF 可 rig；僅加入 optional KHR_materials_specular 後二者皆回業務 422，確認原先 blanket extension rejection 可造成同類故障。
- 修正：獨立回歸 6/6。嚴格 multipart SHA256/byte count、正確 X-API-Key；standalone GLB 與 ZIP 內 URDF 同時引用有材質 GLB、STL，成功取得原生 VTK 七向 512×360 RGBA PNG。含 optional extension 與無 extension 的 core fallback 原始面數、尺寸相同，所有十四張對照圖像素逐一相等；另比對原始 GLB 的 vertex color、UV、embedded baseColorTexture、頂點、三角形、bounds 與原始 bytes SHA256。required、未知／壓縮、primitive 上材質 extension、外部 URI 邊界拒絕；實際 standalone 及 URDF API required extension 錯誤 422 含可操作的固定訊息。這不是完整 extension PBR 渲染。
- 既有八個廠商 fixture ZIP 實際 native URDF articulate 8/8：Go2 398632/42/12，KUKA 8942/8/7，model 14758/8/7，OMX-F 113976/10/6，OMY-3M 367708/9/6，OpenManipulatorX 81656/9/5，Panda 102759/13/8，xArm6 100890/15/7（triangle/link/control）。公司原檔未提供，不能宣稱 UR5.zip 已驗證。

- 完整 Linux EGL/llvmpipe 回歸 354 passed in 22.77s、0 skip；Ruff 全 src/tests 及 git diff --check PASS。未重建正式 Docker image，也未接觸公司環境。

## 2026-12-28 · 互動畫布 viewport 協商

- 隔離 Linux Dot Cloud，Python 3.12、VTK 9.6.0 EGL/llvmpipe CPU：`pytest -q tests/test_frame_viewport.py tests/test_render.py tests/test_v24_contract.py` **23 passed**。真實原生 Render multipart ASGI 端點，1200×500、400×1000、700×700、預設1000×700，逐張解碼 composite/bg/layer；透明邊界無裁切、同一相機重放 PNG 一致、pick 命中、mm 量測與實際 raster 高度吻合；拒絕超限、非整數及布林尺寸。
- 獨立 loopback-only 真實 Uvicorn HTTP → 既有 API `PostRenderClient(strict=True)`，強 X-API-Key + per-file SHA256/bytes 完整性，health ready/backend=llvmpipe；三種比例 6 次實際 frame/pick 全成功，原生相機精確可重放。服務已結束。
- API 輸入/嚴格輸出回歸 **43 passed**；前端 `npm run check`（Prettier/TS/78 unit）與 build 及真 Chromium editor synthetic-contract E2E 通過（量測、切換 desktop/mobile raster、gallery、保存）。瀏覽器 synthetic 資產與 real Render HTTP 是獨立測試，不宣稱 PG/MinIO/公司全鏈驗證；正式公司環境及其他分支整合待驗。

### 2026-12-28 GLB 相容性實測
- Cloud Linux VTK 9.7.3 EGL CPU：新 codec + 原生七視角 + 原本 optional materials + viewport 13/13 通過（真實 Draco/Meshopt/WebP/UV transform 解碼與 URDF 包內 Draco visual；無 mock 渲染）。
- Khronos glTF-Sample-Assets 官方 7 model，實際本機 HTTP Uvicorn + multipart integrity，7/7 成功，49/49 七視角非空 PNG；每款 0.279–1.127 秒，非硬體或大場景 SLA。樣本僅驗證，不入產品庫。見 `docs/verification/glb-public-preview-20261228.json`。
- 公司原始失敗模型與生產 K8s 尚未驗證。完整 VTK/容器 CI 結果獨立回報，不能用此短測替代生產壓測。
- 完整 Render native pytest 回歸（VTK 9.7.3 EGL CPU）361/361 passed；原有兩項 aggregate preflight fixture 由無效 bytes 改為合法 core GLB（仍使用 mocked budget，確認 read 不被呼叫）。ruff 全 src/tests 通過；Docker CI 依遠端結果。


### 2026-12-29 · GLB 匯入／保存、材質、URDF 連桿驗收

隔離 Dot Cloud Linux、固定 Python requirements-prod（VTK 9.7.3 software EGL/llvmpipe，非公司 GPU/部署），Node 固定套件；完整 `PYTHONPATH=src VTK_DEFAULT_OPENGL_WINDOW=vtkEGLRenderWindow LIBGL_ALWAYS_SOFTWARE=1 GALLIUM_DRIVER=llvmpipe LP_NUM_THREADS=1 VTK_SMP_MAX_THREADS=1 RENDER_DEVICE=auto python -m pytest -q -rs -p no:cacheprovider` **379 passed in 65.71s，0 skip**；`ruff check --no-cache src tests`、`git diff --check` 通過。

- [21 組實際 GLB lifecycle](verification/glb-lifecycle-20261229.json)：Khronos 官方公開模型、Three coffeemat、實際 Assimp 5.4 FB_ngon exporter（自製 cube），**21/21 七視角（147 PNG，ISO 第一）**；standard exact inspect 20/21（匯入實際採 display preview-views，不以 exact inspect 判定）（ABeautifulGame repeated instances 為 1,499,072 faces，屬 display budget），core exact export **19/21** 且 19/19 重新開啟七視角（133 PNG），另外兩款 KTX2 超 exact texture capacity；單模型 resize **13/21 exact**，6 款 richer source metadata 與 2 款容量需 API 原檔＋logical scale，非檔案損壞。核心 `MultiUVTest` 保留 emissive texCoord、TEXCOORD_1 與 TANGENT。合成實際 Draco/Meshopt/WebP/Basis ETC1S/UASTC 及 combined-codec CI 測試經匯入、畫面、尺寸、組裝匯出及重開；損壞、外部 URI、未知 required negative cases 仍拒絕。
- 原先 save/resize 不走 preview compatibility，實測 FB_ngon 等舊路徑可拒絕；統一後精確 core 衍生不走 LOD，也不透過 Trimesh 重新序列化靜態材質 UV。若 exact 校準可能丟掉原始作者 metadata，回專用診斷，不覆蓋來源；由 API 保留原檔。八項實際 VTK core PBR/alpha/normal/ORM/emissive 測試通過；非 base UV、切線、完整專有延伸等仍是近似預覽。原始公司 SAM3D GLB 未提供，測得 COLOR_0 等代表性輸出格式，未宣稱已跑 SAM3D model。
- [10 個公開 URDF/連桿](verification/urdf-link-coverage-20261229.json)：實際 FANUC M710iC70、UR5 與既有 8 個 fixture，所有 authored visual links 均有面資料，70/70 七視角逐張檢查；相對 cee5978 昨日基準所有 link geometry counts/world bounds 相同。重現並修正 collision-mesh-only physical link、GLB camera 兼任幾何或 parent 的可漏畫情況；已確認原始 visual 遺失仍拒絕、不任意替換成碰撞盒。公司 M710iD/UR16e/其他指定原檔並未取得，不能稱已確認其精確異常根因。既有 MinIO 預覽 PNG 不會自動重建。
- Basis/geometry 解碼分兩個短存活子程序；實測四張 2048² KTX2 transcode peak RSS 約 235 MiB，Coffeemat/ABeautifulGame geometry decode 各約 170/190 MiB（測試子程序峰值，並非整 Render Pod RSS），為避免 WASM 位址保留失敗採 2304/2560 MiB virtual address limit；Node heap/WASM/pixel/file/CPU budget 不取消。Coffeemat (50,855,936 original texture pixels) 和 ABeautifulGame (138,412,032) 可由較低 mip 顯示，exact 容量明確拒絕。正式 1CPU/2GiB cgroup 與 Docker release CI 尚待遠端驗證。
- 裁切 native worker source/preview/apply replay（實際 VTK PNG、真 GLB）包含於全量回歸；雲端未掛有限 cgroup memory 檔及 Docker，因此不能把 synthetic ASGI gate 當正式啟用驗收。API/Frontend 同日分支協作，實際 deployment 仍須適用 2GiB gate 與真實素材。

附加：display-capable inspect 的 source 面數上限與匯入保持 1.5M（exact 單體 1M 不變），900 個共用 geometry 實例累計 1,152,000 triangles 的原生回歸通過；不回超過 exact 上限的 optional proxy bytes。

#### 2026-12-29 · 指定廠商原始公開 URDF 再驗證

[13 款原廠／公開描述與逐連桿 baseline](verification/urdf-exact-vendor-20261229.json)：Universal Robots 官方 UR10、UR10e、UR12e、UR16e、UR15、UR18、UR17g-1300、UR18g-950；FANUC 官方 M-710iD/50M、P-350iA/45 左／右手；Kassow KR810、KR1018 為 b-robotized 公開 ROS2 描述（其 authored visual 為 collision STL）。以原始 Xacro 2.2.0 展開預設姿態，依原廠 package 路徑封裝原始 mesh，未重新建模。實際 HTTP ASGI Render multipart、完整性 header、VTK CPU catalog 七視角：**13/13、91/91 非空 PNG、101/101 authored visual links**，ISO 第一。UR16e 官方 `upperarm.dae` 存在一個空 geometry placeholder（position / normal accessor count=0，沒有 surface primitive），舊版把整個檔案判為錯誤；修正允許空 placeholder，不放寬非空 primitive 的索引驗證，整個無表面的模型仍拒絕。UR16e 修正後 7/7 links、129,620 triangles；其餘 12 款舊版與新版的逐連桿面數及 bounds 一致。公司曾上傳的 GLB-visual URDF 原檔未提供，不能由上述 DAE/STL 檔案推斷公司缺件均已根治；舊預覽不會自動重建。UR15／UR18 等 DAE 外部材質紋理非此 GLB core PBR 改動的範圍，此處驗證幾何完整而非所有 DAE 材質精確一致。原始廠商 mesh 與圖片未提交至 repository。

完整 native pytest 重跑：380 passed in 70.33s，Ruff 全 src/tests 與 git diff --check 通過。

### 2026-12-29 · 編輯與 Catalog 邊緣反鋸齒

[實際三款廠商、三次 API 取樣、輸出尺寸、透明度分布、回應量及記憶體](verification/render-aa-20261229.json)：同一官方 UR16e、FANUC M-710iD/50M 和公開 Kassow KR810 URDF（之前的來源 revision），實際 CPU VTK EGL/llvmpipe、ASGI frame/preview-views multipart，before a313ce… 與 after。Editor 1000×700 透明 PNG+選取層 / 背景，面數 129,620 /72,589 /363,316 全保留，camera span/center 不變，邊緣非全透明／非全不透明像素由 0 變為有覆蓋樣本，無邊界裁切。前兩款 catalog 採樣 2→2.5×，密集 Kassow 仍 2×。兩點量測不分配放大 raster，native 點選及 camera replay、layer 對齊、重複實例採樣預算有真實回歸測試。相同高取樣原圖的 Lanczos 測試產生 1,402–1,579 個 BOX silhouette 外非零 alpha 像素，故保留 BOX coverage 避免 ringing。截圖 5× 最近鄰放大供對照（不是輸出本身的顯示比例）。

CPU 1 執行緒取樣，兩次 warm frame 平均 UR16e 425→570ms、FANUC 286→523ms；密集 Kassow 約 2.10→2.29s（candidate 與其他測試並行，不能推定效能精確差值）。Peak Python RSS UR16e 489→550MiB、FANUC 443→507MiB、Kassow 1,070→1,150MiB。Catalog 768×540 未增加 wire raster；兩個中小模型 warm 約 908→954ms /624→852ms；密集模型維持 2× 採樣，時間波動不視作 SLA。雲端非 2GiB finite cgroup，數據不能代表 2GiB 正式壓測；保留 native admission=1、既有 scene face/object/texture budget 及 raster 2.8M cap。既存 MinIO PNG 不會自動重產。

最終 adaptive 版全量 native 383 passed in 53.98s，0 skip，Ruff 與 git diff --check PASS。

#### 2026-12-29 · 高頻 frame 成本優先（取代上一節 editor 2×）

[原始實測與 policy matrix](verification/render-frame-cost-20261229.json)：原廠 UR16e、FANUC M-710iD/50M、公開 Kassow KR810 真實 selected editor frame 1000×700，native/1.25×/1.5× 各五次，PNG level2，相同幾何、camera、尺寸，首筆 cold；800×500 UR16e/FANUC native/1.25× 再比較。1000×700 的 1.25× UR16e 約 +34% warm median（同時雲端其他工作造成時間波動）及 +33MiB，FANUC 約 +39% 及 +37MiB。1.5× RSS 更高。因此依使用者並發優先原則，editor 不增加既有 700k raster budget，只有小 viewport、可精確 5:4 取樣、≤300k faces 時允許 1.25×；1000×700 或密集模型皆 native。800×500 兩組 modest AA warm median 約 +12%/+8%，覆蓋邊緣 282/276 pixels，低於原最大 framebuffer。Catalog 與一般七視角 AA 保留上一版。

單 selected owner 即便有多個 link，可以重用已渲染 composite 作 layer 並用同尺寸全透明背景，native capture 3→1；多 owner 仍獨立三張圖。實際 opaque/BLEND PBR、native/1.25×、pick 回歸逐像素比對舊三 capture，三個公開原廠模型同 camera/raster 獨立交錯六次 draw 比對全部 RGBA 像素相等。只衡量 render 部分（不含 API 解碼等）：UR16e median 339→210ms，FANUC 225→176.5ms，Kassow 461→388ms。實際 API whole-process 峰值 RSS 在 final 1000×700 約 431/389/966MiB（前版 2× 實測為 550/507/1,150MiB，不把獨立環境時間直接相加或稱為正式 SLA）；800×500 約 434/388/927MiB。前端 Canvas2D 動畫與 response schema 保持不變，無新 mesh transfer。Native admission=1、幾何與材質預算仍維持；正式有限 2GiB/1CPU 及 30/75 使用者負載仍待驗收。

最終成本優先版完整 native pytest：386 passed in 65.59s、0 skip；Ruff 與 git diff --check PASS。

#### 2026-12-29 · 最終 Render 生產 review：native 卡住恢復

既有 HTTP compute timeout 90s 不可安全中止 VTK C++ thread，stall deadline 120s 到時 readiness 原本為 503，而 liveness 仍 200，K8s 既有 livenessProbe 因此不能自動收回持續卡住的 Pod。修改 `PinnedWorker.stalled` 為既有受 lock 保護之 cached 執行狀態，不讀依賴或執行 native。liveness 僅對 sustained native stall（包含等於 deadline）HTTP 503，正常工作、啟動、drain 保持 200；readiness 語意不變。真 ASGI probe + pinned worker blocked event 回歸：deadline 前 200，deadline 503，未釋放 permit／不接新 work，原 task 真完成後 live/ready 200 且可領取下一個 slot。25 項 private transport/worker focused tests 通過。既有 K8s livenessProbe 路徑及 payload 無新增欄位，健康狀態 200 契約未變；Docker/Compose 健康狀態不會自動重啟 standalone 容器，仍須營運監督。上版 27a27d… 遠端 CI run 52356040947 已成功（native no skip、release image smoke、2GiB/1CPU surface-cut 密度驗收）。本版需重新完成 CI，隔離 cloud 無本機 Docker。

全量 native 387 passed in 54.20s，0 skip；額外 intentional drain + stall 邊界兩個 focused probes 2/2 pass；Ruff / git diff --check PASS。

### 2026-12-30 · Render 限制決議及相容性回歸

[十輪決議與 R01–R23 個別風險收益](verification/restriction-review-20261230.md)：隔離 Linux 真實 VTK 9.7.3 / Python 3.12，native tests `PYTHONPATH="$PWD/src:$PWD" OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 VTK_SMP_MAX_THREADS=1 .venv/bin/python -m pytest -q` **393 passed / 0 skipped**（123.10s）。pytest 啟動若只把 src 放在測試進程 sys.path，7z 隔離子進程無法載入本地 package；正確設置 PYTHONPATH 后 7z regression 通過。Ruff 全 src/tests、git diff --check 通過。

新增真實 ZIP/7z 解碼驗證：額外 JSON/README/PDF/script/nested ZIP bytes 保留、不遞迴解析內層 malicious relative path，直接引用不支援 mesh 仍失敗。非對稱 STL 三組 negative scale 驗證 world bounds、positive volume、winding、GLB re-import、cache 不被修改，zero scale 仍拒。真實私有 HTTP rig / preview-views 七張 PNG / frame / exact export 後 GLB re-import：255 字元 link/joint + mirrored textured GLB visual + 實際 joint control 與 attachment；4 個顯示 mesh、48 個三角面保留，65 字元 scene alias 與 256 字元 joint 仍拒。Compose 4097、8192 accessor/view table 原檔 exact roundtrip 通過；跨 source aggregate 超既有 8192 仍在複製前拒。未新增 provider Verify 的 native dependency 或任何新 route；Render native 容量不放寬。公司實際失敗原檔及有限 2GiB/1CPU 正式並發壓測尚需公司環境驗收。

實際供應商原始包的附件容忍回歸：[三款來源與逐張 RGBA hash 證據](verification/restriction-vendor-render-20261230.json)。UR16e、FANUC M-710iD/50M、Kassow KR810 三款公開來源原始包，在隔離雲端 private ASGI rig/catalog preview-views 渲染；加入安全外層 JSON/README/script 和包含路徑穿越字串的 opaque nested ZIP 後，21/21 張七視角 RGBA pixel hash 逐張完全相等，rig links/control 與 129,620/72,589/363,316 三角面數不變。未執行或遞迴解壓附件；只在內存建立比較副本，沒有上傳原廠 mesh 到 repository。

GLB 作者 opaque metadata 補充複審後 focused regression：`tests/test_compat_resource_boundaries.py tests/test_glb_save_compat.py tests/test_glb_preview_compat.py tests/test_glb_surface_edit_study.py` **40 passed / 0 skipped（65.95s）**；plain core／FB_ngon extensions 的 extras URI 等 opaque keys 不再誤拒，真實外部 URI 仍拒；未知合法 chunk transient normalize、原件 logical resize fallback、重複 JSON/BIN、不對齊及截斷拒絕；原生 codec/save/cut 既有回歸通過。前述 393 全量屬 opaque metadata 補充前基線；最終含全部修改的本機全量 native regression **396 passed / 0 skipped（85.84s）**，Ruff 全 src/tests 與 git diff --check PASS。仍須遠端 release CI 及公司實際環境驗收。

## 2026-12-31：Fab 場景 48 實例候選

[可重跑的私有 Render 48 邊界及近 100 萬顯示面數據](verification/fab-capacity-48-candidate-20261231.md)，包含現有 24 基準與 48/49 數量邊界、真實 PNG、KUKA 原生關節、低模不能繞過原始保護、busy 後恢復。未執行正式公司 K8s/PG/MinIO/SSO/Provider 驗收，不能使用短測宣稱正式 48 支援。

## 2027-01-01：場景品質優先的更新（取代 48 候選）
本版有效上限24，保留資產、持久 LOD、來源去重與權限；48 歷史測試結論不作正式放行。初次 editor frame 使用對應 viewport aspect 的投影包圍盒 fit，留 12% 邊距；顯式 center/span、canonical cut、固定七視圖相機不變。輕場景≤300k 可 1.5×（≤1.6M 採樣像素），中場景≤600k 可 1.25×（≤1.1M），其他 native。顯式 `detailPreview:true` 僅不選中且無 points 的 display-only frame 允許≤1.8M 輸出像素，單張 PNG；輕／中場景額外採樣仍受2.8M總採樣上限。普通編輯 viewport ≤700k 不變，不增加拖曳請求。見 [同源場景畫質／負載測試](verification/fab-quality-20270101.md)。

## 2027-01-01：末端工具安裝

Render 78e9174 本機完整 native regression 428 passed，約 61 秒。新增選中實例的世界位姿真實 HTTP 測試，精確和 interaction proxy frame 皆驗證位姿，含嵌套父子圖及拆卸矩陣一致；無選擇的 frame 不輸出位姿。11 份既有公開 UR、Techman、FANUC URDF 的真實 links 經 API 推薦策略逐一確認 canonical flange，非最後 leaf。此處不宣稱公司生產驗收；端到端結果待 API/Frontend 協作回歸。見 [設計與複合驗收矩陣](verification/mount-design-review-20270101.md)。
