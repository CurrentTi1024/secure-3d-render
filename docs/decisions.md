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
| D24 | GLB surface-window 裁切只對已授權 Image/Video 生成的 GLB，preview/apply 配對PNG+SHA/revision fence；Linux 2GiB/1CPU/單 native admission、預設關閉。Solid cavity 不提供 production API。 |
| D25 | 以最小必要機制維持正確邊界、保護資料、可維護及異常恢復，不加重複設計。變更從最新 main 開新分支，通過 review/test 後推送分支，由公司端合併，不直接推 main。 |

現行技術限制及外部驗收缺口見 [放行清單](release-todo.md)。修改決策時更新本頁和對應唯一契約，不維護另一版平行草案。

## D26（2026-12-25，功能分支）

GLB 視覺裁切採用 surface-prism-v2 canonical 投影 ID + 簡單閉合 2D 輪廓 + 深度，所有派生結果由同一份 recipe、revision 與 SHA 驗收。新輪廓工具共享原 writer，無新增 PG schema；保留 anchor 拒絕及子程序預算，正式服務預設 off，solid cavity 不開放。[技術驗證](surface-prism-v2.md)。

## 2026-12-28：GLB 可選材質相容性

只允許經明確 allowlist 的 optional material-only extensions，且須宣告在 extensionsUsed，僅附於 materials。保留原始檔，暫時解碼副本採標準 glTF core fallback；不執行 extension handler，以防未計入貼圖／解碼預算。原始 extension 外觀非 VTK 承諾，required/未知/幾何/UV/外部 URI 仍拒絕。禁止以 relax validation 或改檔名替代驗證。

- 2026-12-28：取消預覽路徑 blanket extension rejection，已知 geometry codec 解碼後再嚴格驗證。原始資產不重寫，精確編輯與輸出不以近似 preview 代替；實際資源限額不取消。
