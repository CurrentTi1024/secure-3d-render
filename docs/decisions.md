# V2.4 現行技術決策

本頁維持決策的有效狀態，歷史替代透過 Git 紀錄回溯，不並列已失效設計。需求/架構由 [requirements](requirements.md)、[design](design.md) 與 [API V2.4](https://github.com/CurrentTi1024/secure-3d-render-api/tree/main/docs/v2.4) 定義。

| ID | 現行規則 |
|---|---|
| D01 | 三倉各一份當前設計；跨服務 API、PG、資料流程以 API V2.4 為準。Render 補充幾何與容量，不另定業務 API。 |
| D02–D08 | 原生 FK 與附件連桿保真；庫件鎖尺寸、可動模型等比校準、靜態可獨立 XYZ；只提供手動姿態與目視/表面量測，不做碰撞/實機控制。正式 Web 只由服務端算圖，離線原型例外。display LOD 不改原始 Source，不用於精確 pick/measure/export。 |
| D09–D15 | 結果先驗收再保存；重試同 job；頁面分頁 9/18/36，組裝工作副本只在保存時更新。拖曳暫時 2D layer、鬆手提交、PNG 原子換幀；新 Text 固定 URDF ZIP，Prompt Check 過關自動建立 job；Image/Video GLB。公共 JSON code/message/data、業務 HTTP200 非0 warning，真正 HTTP error error；成功 PNG 為 binary。 |
| D16–D20 | 四步指引非順序限制，可反覆新增模型；六張舊圖片相容可讀；軟刪除隱藏新選擇；資產覆蓋同一ID，組裝保留 pins；穩定路由與離開保護。 |
| D21 | 私有 POST /api/render/v1/{action}，GET /health/live（程序存活）、/health/ready（native readiness）、/health（readiness 相容）僅內部探針。X-API-Key/asset integrity/strict body/admission 分離；production 由 Vault 注入 WORKSHOP_INTERNAL_API_KEY，development 可設 test-internal，無 Bearer fallback，Render 不持有生成 quota、PG 或公開身分。 |
| D22 | 顯示 3M original／1M render、exact source1M scene1.5M；依場景分配，保護 native，scoped 小型 cache；2GiB 是記憶體餘裕，非 CPU 加速，禁止未驗收提限。 |
| D23 | 新模型七真 PNG，舊六圖不重建；等角只新增 preview-views，interactive camera 保持。生成服務自己生成七張；Render 處理匯入與編輯。 |
| D24 | GLB surface-window 裁切對已授權、可編輯 workspace 單體 GLB（匯入／成功 AI 結果，排除庫件、組裝、鎖定、非單檔、未實體化的 logical scale 等），preview/apply 配對PNG+SHA/revision fence；Linux 2GiB/1CPU/單 native admission、預設關閉。Solid cavity 不提供 production API。 |
| D25 | 以最小必要機制維持正確邊界、保護資料、可維護及異常恢復，不加重複設計。變更從最新 main 開新分支，通過 review/test 後推送分支，由公司端合併，不直接推 main。 |

現行技術限制及外部驗收缺口見 [放行清單](release-todo.md)。修改決策時更新本頁和對應唯一契約，不維護另一版平行草案。

## D26（2026-12-25，功能分支）

GLB 視覺裁切採用 surface-prism-v2 canonical 投影 ID + 簡單閉合 2D 輪廓 + 深度，所有派生結果由同一份 recipe、revision 與 SHA 驗收。新輪廓工具共享原 writer，無新增 PG schema；保留 anchor 拒絕及子程序預算，正式服務預設 off，solid cavity 不開放。[技術驗證](surface-prism-v2.md)。

## D27：一致的靜態 GLB 讀取、精確衍生及原始資料保留（2026-12-29）

禁止匯入先放行合法 FB_ngon／Draco／Meshopt／BasisU 等 GLB，保存卻以未解碼 extension 白名單拒絕。顯示及精確儲存共用 compatibility preflight；精確衍生保留 core GLB UV、tangent、材質貼圖及原 graph，顯示資源調節不覆蓋來源。單檔校準有作者材質／n-gon 提示會丟失時使用 API logical scale 保持原檔；組裝 core 衍生為交換表示，非任意專屬擴充保真。明確拒絕未知 required extension、外部 URI、壞檔及實際超額。七視角排序 ISO 第一，舊六視角不虛構。URDF 缺 visual 表面才使用 collision mesh 近似，不掩蓋壞 visual，不做碰撞模擬。詳 [設計](design.md#glb-匯入編輯儲存相容性)。

### 2026-12-30 · 限制以必要性和風險收益排序
- 取消非引用附件因副檔名或 nested archive magic 被拒絕；外層仍具傳輸、完整性、合法路徑和解壓資源防護，內層從不解壓或執行。
- 取消正 scale-only 的業務限制：合法非零負 scale 可鏡射，正確保留 world geometry 和 winding。native link/joint identifier 對齊既有 catalog 255，scene alias 64 不變。
- Exact compose 的 view/accessor 表數對齊既有 input 8192；byte、面、vertex、texture 等物理安全預算不增。保留原始資料，輸出無默默丟 geometry。
- Provider Verify 不硬卡 Render 自產七視角尺寸，不強制額外調用 Render，避免搶占使用者 native slot 或造成生成成功後因 Render 故障被判失敗。實際模型操作仍以同一 Render 相容解碼和資源診斷為準。
- DB 動態調整是 API 的營運責任；Render 不新增 PG、保留硬體及 Native 保護。逐項取捨見 [十輪審查與決議](verification/restriction-review-20261230.md)。所有新增或變更限制都必須事前列出值、理由、代價、替代及對功能影響，交由 Owner 決策。

## 2026-12-31：Fab 場景數量候選（未放行）

24/25 之間未觀察到底層 native 效能斷崖；48 真實私有 ASGI 獨立源及 KUKA 混合場景在既有顯示／資源限制內通過。feature Render 可設定統一 48 count contract；不提高原始/顯示/精確面數、模型/請求 bytes、texture/vertex/visual、cache 或 worker admission 限制。所有已知上限不得由普通 Web 使用者任意調高。只有配套 API 有效容量、Frontend 提示、三倉端到端、多 Pod 與回退驗收通過，才決定是否啟用。詳細見[候選證據](verification/fab-capacity-48-candidate-20261231.md)。

## 2027-01-01：場景品質優先的更新（取代 48 候選）
本版有效上限24，保留資產、持久 LOD、來源去重與權限；48 歷史測試結論不作正式放行。初次 editor frame 使用對應 viewport aspect 的投影包圍盒 fit，留 12% 邊距；顯式 center/span、canonical cut、固定七視圖相機不變。輕場景≤300k 可 1.5×（≤1.6M 採樣像素），中場景≤600k 可 1.25×（≤1.1M），其他 native。顯式 `detailPreview:true` 僅不選中且無 points 的 display-only frame 允許≤1.8M 輸出像素，單張 PNG；輕／中場景額外採樣仍受2.8M總採樣上限。普通編輯 viewport ≤700k 不變，不增加拖曳請求。見 [同源場景畫質／負載測試](verification/fab-quality-20270101.md)。

- 2027-01-01 — 安裝 UI 改為右側屬性面板、推薦法蘭及可展開一般連杆；不新增硬性安裝白名單，不因 GLB/URDF child 格式拒絕。真實 frame 預覽確認後才編輯工作副本，拆卸使用同一 frame 的世界位姿。採用既有組裝關係與 API 資料，保留同一 feature 分支，待使用者截圖驗收。見 [三階段評審](verification/mount-design-review-20270101.md)。
