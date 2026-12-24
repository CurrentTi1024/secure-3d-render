# Surface-prism-v2：受保護的 GLB 視覺裁切（功能分支）

本地 candidate `d0718e3b1b7cdd03a90bab2205955af81e64bb3c`，未合併 main。此版本僅做表面裁切；不新增孔壁、底面或實體布林差集。現有 surface-window-v1 仍供原有回歸。私有 Render `GLB_SURFACE_EDIT=1`、Linux 2GiB 有限 cgroup、單 native admission 方可進入，預設關閉。

## 契約及技術鏈路

```mermaid
flowchart LR
 A["API 驗證隊伍、模型 revision、SHA"] --> B["source：六向正交 PNG + 投影識別"]
 B --> C["前端裁切框／橢圓／多邊形 + 深度"]
 C --> D["preview：驗證投影及相同原檔"]
 D --> E["AABB + 向量半空間分類"]
 E --> F["精確裁切邊界；重心權重內插 UV/法向"]
 F --> G["GLB 寫入與重讀驗證；相同相機兩張 PNG"]
 G --> H["API 綁 revision/recipe/原始及結果 SHA"]
 H --> I["derive：重新計算並驗證相同 SHA"]
 I --> J["API CAS 覆蓋資產；Render 不持久化"]
```

- `surface-cut-source` V2 請求包含 algorithm/sourceSha256/view；六個正交方向，回傳 1000×700 imagePng、canonical projectionId、authored boundsMinM/boundsMaxM、centerM/right/up/spanM、depthMaxMm、sourceFaces。投影 ID 是按固定欄位、排序 canonical JSON 的 SHA-256，綁定原始檔、相機、圖幅及版本，preview/derive 以原始 bytes 重新推導，不信任客戶端的相機矩陣。源模型依既有 Render ground anchor 重定位，PNG 使用相同投影；源 bounds 與實際 Render loader 再比對。
- `surface-cut-preview` V2 使用 projectionId/selectionView/selection/depthMm/through/view；selection 是矩形或橢圓 bbox（left/top/right/bottom）或簡單多邊形 points；正規化影像座標限 0~1。矩形與橢圓要有正面積，polygon 3~64 點並通過簡單多邊形驗證。depthMm ≥0.1，最大為來源於視線方向厚度；through=true 須用完整厚度。從模型朝相機之外側邊界開始裁切，近端容差包含原表面，貫穿時遠端同理。普通淺切不自動切到背板。
- `surface-cut-derive` 同一 recipe（無 review 視角）+ expectedDerivedSha256；重算及驗證結果，成功才回傳私有 GLB binary。所有權與 revision CAS、持久化 TTL、軟刪除由 API 控制。Render 私有回傳 anchorCompensationM，公開 API 仍依 V1 規則拒絕改變模型 anchor >1e-8m 的裁切。
- 凸形用半空間交集，凹多邊形 ear clipping 為非重疊凸三角柱；內部對角線 inclusive，外邊界僅接觸不移除。每批 65,536 三角面做候選篩選，完全外保留、完全內移除，只重新切割交界。共用原有 GLB writer、node transforms、材質/圖片 bytes、UV/color/normal 重心內插、重讀與面積/面數/SHA 驗證，不複製 writer。
- 橢圓是適應式 16–64 邊內接多邊形（4 的倍數）；允許最大弦高誤差 max(0.1mm, 0.5 個來源 raster 像素)。若所需多邊形超出 64 邊就拒絕，不默默降低精度。前端 Shift 圓形鎖定要使用顯示像素的等半徑，而非相等的正規化比例。
- 安全預算：10M 候選平面測試、2M fragment-plane 工作、25k 邊界三角面、每原始面 256 fragment、來源/結果各 100 萬三角面，32MiB GLB、既有貼圖限制。子程序限制 CPU 16s/17s、wall 25s、位址空間 2GiB；單一 native admission，不因取消提前釋放。來源/結果不得以超預算成功。

## 2026-12-25 真實驗證（非 PROD SLA）

本機 Windows Python3.12、完整 MinIO/py7zr/VTK 依賴：`pytest -q -rs -p no:cacheprovider` **310/310**。Ruff src/tests/benchmark 檢查通過。包含六向×三種形狀×兩種深度 36 案、嚴格 wire/projection/depth rejection、材質/共享實例/UV/結果 SHA 重算、內對角線及工作預算、V1 回歸。

真實 Linux HTTP：既有 workshop-render:v2.4-compose 映像（ID 324ce460d8b5），只讀覆蓋本分支 src，隔離 network=none、1CPU、2GiB、asset integrity required，CPU llvmpipe。使用 `benchmarks/surface_prism_http.py` 合成 6 面彩色箱體及兩層波紋 512×512 RGB 材質模型，不含公司私有資料。
12 次 source→preview（實際雙 PNG）→derive，6 個無效輸入控管及 1 個外邊裁切回傳非零 anchor 供 API 拒絕；全部符合預期。source SHA 不變、preview/derive SHA 一致、圖片 bytes/material list 不變。每案正面或等角 raster 確有像素差異。

|來源三角面|形狀|結果三角面|source（s）|preview（s）|derive（s）|
|---:|---|---:|---:|---:|---:|
|498436|矩形|479098|1.614|2.639|1.233|
|498436|橢圓|481762|1.614|2.817|1.468|
|498436|凹多邊形|482113|1.614|2.676|1.471|
|1000000|矩形|960940|2.351|3.967|2.173|
|1000000|橢圓|965644|2.351|4.090|2.569|
|1000000|凹多邊形|966923|2.351|4.096|2.383|

1,007,333,376 bytes / 960.67 MiB cgroup 整體峰值（含容器內 HTTP 測試 client 與 server），memory.max/oom/oom_kill event 皆 0，Docker Inspect OOM=false、Exit=0、RestartCount=0；唯一測試容器已清理。另一次測試的單一同色箱體正面淺切不產生像素差異（後方同色表面顯示），幾何不是錯誤；修正合成 fixture 六面不同材質後驗收通過。沒有將第一次失敗隱去。單次 1CPU 測試不代表更複雜輪廓、多模型、高階貼圖或實際 Image2CAD 資產容量。

- 橢圓 64 點上限是研究證明與資源控管條件，較大的畫面超出弦高容差會失敗。不是任意高精度 CAD 布林。
- 跨倉獨立 QA 已實際驗收：固定此 Render runtime，API 全套 407/407 通過；會員網頁真實 36 個 POST，四種形狀（矩形、圓形、橢圓、凹多邊形）、儲存及重開七視角均通過。已清理 QA 隔離資源。此分支仍未合併 main；正式環境及任意實體挖孔不在本次驗收範圍。
- 機器輸出：[`surface-prism-v2-http-20261225.json`](verification/surface-prism-v2-http-20261225.json)。
