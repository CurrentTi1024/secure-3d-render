# Robotic Workshop V2.3｜待辦追蹤與正式放行門檻

更新：2026-12-23 20:46（UTC+8）。此處以已驗證的遠端 main、獨立功能分支與測試證據為準，區分程式發布、隔離驗收、正式企業環境驗收。**已推送 main 不等同已部署公司 PROD。** 2026-12-23 08:28 使用者決定先發布程式基線，再推送驗證後的優化。

狀態圖例：✅ 本機已實作並有驗收證據；🟡 本機已驗證但正式環境／容量／外部介面未驗；🔴 尚未完成，列明原因。完成本機項目不等於正式放行。

| # | 任務 | 目前狀態 | 驗收證據 / 下一步 |
|---:|---|---|---|
| 01 | 需求、7 AP 架構、ERD、Mermaid、API 契約 | ✅ 基線完成 | 最新 9 domain tables、7 AP PNG/SVG/Mermaid、OpenAPI、route matrix；[API 32 項放行清單](https://github.com/CurrentTi1024/secure-3d-render-api/blob/main/docs/v2.3/release-checklist-v2.3.md) |
| 02 | PG、SQLAlchemy asyncpg、Alembic migration 與連線 | ✅ 本機完成 | PG 16 實際 migration、並發鎖、TLS verify-full、pool 恢復、非破壞性 legacy guard；真目標舊資料另列 #19 |
| 03 | Team workspace、角色、管理權限、common config | 🟡 本機隔離與 CRUD 通過；跨隊 Admin 實作待校正 | 已驗團隊隔離、admin 不可自賦權、字典 CRUD、Monotonic roster。最新原需求明許官方 Admin 跨隊管理／生成，禁止代替隊伍報名；API、FE 獨立修正與驗收中，正式身份另列 #17。 |
| 04 | POST 路由、code/message/data、Axios 統一處理 | ✅ 本機完成 | 25 業務 POST、14 條 Image2CAD split 契約、146 assertions、HTTP/biz/binary；正式 Gateway 另列 #17 |
| 05 | PG job queue、雙 AI Worker、限流、lease/fence | ✅ 本機完成 | 75 組、8 identities 實際 PG；global/source/per-worker admission、原 ID 重試、ACK loss、durable replay 語義；10 萬筆統計 55.88→0.074ms 合成 PG |
| 06 | 真實 AI upstream 執行、七檔輸出／release timing | 🟡 本機替身通過 | 實際 HTTP synthetic producer + real worker/PG/MinIO、模型和六張 PNG；Image2CAD 真 upstream、Text2CAD adapter 契約仍待供應方 |
| 07 | MinIO 原始文件、覆蓋、soft delete、原子保存／重開 | ✅ 本機完成 | 真 MinIO，SHA、CAS、fence、同 assetId 換檔、GC、assembly pins／重複組裝，刪除來源後仍可重開；企業 IAM/TLS 另列 #20 |
| 08 | Robot Library 管理、分類/廠商、來源、搜尋、匯入 | ✅ 本機核心完成 | 遠端查詢／新增 common config、管理 API、分類與廠商聯動、6 視圖、admin route；正式身份與上架另列 #16/17 |
| 09 | 真實廠商模型相容性、URDF/GLB/ZIP/7z | 🟡 部分相容、待正式樣本 | 舊版 220 包基本 HTTP 匯入/PNG；V2.3 有真 ZIP/7z、8 種惡意/異常包、native 渲染/關節、B1/G1/Nero/DOBOT 等；myCobot DAE 不兼容有明確拒絕，不冒稱全部支援 |
| 10 | 前端路由、Step 01–04、模態/六視圖、任務中心與模型庫 | ✅ 本機候選完成 | 18 語、162 locale/route 佈局檢查、新版 18 步實頁示例、16 actual/11 prototype 視覺比較、38/38 units & build；實際官網視覺/報名需 #17 |
| 11 | 3D 編輯、關節 FK、尺寸、量測、位移、Undo/Redo | ✅ 本機核心完成 | 真 API/Render/PG 流程、原生關節與 pin、覆蓋重開、40 history entries；Chromium 31 frame 慢回應 coalescing／指標/鍵盤；沒有宣稱所有產品視覺細節 1:1 |
| 12 | Render 動態降面、原始幾何／精度隔離、快取 | ✅ 本機候選完成 | 靜態 1.5M/source display-only、3M original scene/1M display；保護 native URDF、exact 1M/source/1.5M scene。品質 gate、scope LRU、原始 pose 不變，125/125 tests |
| 13 | URDF 每 link 動態 proxy、原生重型混合場景 | 🟡 獨立候選真實公開模型及回歸通過；預設關閉 | [e98694d](https://github.com/CurrentTi1024/secure-3d-render/tree/e98694d0f1e9acb53ee9cf7349c433392d75cbe3)，6 Techman 實例 1,230,796→999,964，IoU 99.97%，FK、精確量測/原始幾何不變；1CPU/2GiB 單次 warm joint1.123s、peak447.5MiB，134/134 Linux。2,970,100 場景因 protected floor 正確拒絕。無正式 load/SLA；無 main merge。 |
| 14 | 跨 Pod 共享 proxy cache、預先降面 | 🟡 共享 cache 本機短測通過；預處理未啟用 | scoped HMAC/STS/TLS；2GiB warm 1 RPS 60/60、P95 1.697s、CPU 1.319 core-s/success，12 cache objects 均驗證。冷測進行後本機離線，勿等同暖快取 SLA；正式 IAM/TLS、長穩及 prewarm 策略待驗。 |
| 15 | CPU/GPU、面數、四 Pod 混合容量與 RPS 公式 | 🟡 冷 0.5 RPS 完整段通過；1 RPS 受控拒絕 | 4×1 CPU/2GiB 本機：冷 0.5RPS 300/300，P95 1.981s、P99 6.024s；冷 1RPS 589/600，11 受控503，成功 P95 1.887s、P99 5.619s；2RPS 部分 141/185，44 受控503，成功 P95 5.337s。觀測峰值 1457.48MiB，無 OOM/restart；未跑完30min。暖 1RPS 短測60/60 P95 1.697s，不能當冷容量。 |
| 16 | 公開廠商資產整理、打包、Git/Docker | 🟡 16 公開包已推 Git，鏡像未推 Hub | `CurrentTi1024/robot-library` main 4f6e250（明確批准的 16 包、各包低於 32MiB；非私有包；本機再次校驗 16/16、52,192,322 bytes 合計、最大 ZIP 5,676,228 bytes、最大展開 31,159,395 bytes）；本機 data-only image 50,416,816 bytes 可抽取；遠端 main SHA 已再次確認。Docker Desktop 未發現 Docker Hub 登入帳號，registry namespace/login 待提供；其他廠商須授權後上架 |
| 17 | 官網 React 整合、SSO/roster、管理員、Step4 正式報名 | 🔴 正式外部聯調未完成 | 需要實際官網根/子路徑、SSO/roster 契約、Gateway ACL、正式 sandbox 報名與回跳。不得送正式報名冒充測試 |
| 18 | Image2CAD / Text2CAD 真服務聯調 | 🔴 正式外部聯調未完成 | 需要兩個真實 POST producer 測試地址與規格，durable exact replay、receipt retention、6 視角真結果、確認 GPU 完成語義後 release |
| 19 | PG legacy 資料切換、對帳、rollback | 🔴 真資料待驗 | 9 表與 migration guard 已完成；若舊資料非空需實際 mapping/SHA/引用/任務和停舊寫入對帳、回退演練。不可自動猜資料 |
| 20 | 企業 MinIO/PG/IAM/TLS/registry 部署 | 🔴 正式環境待驗 | 需正式非生產環境的 CA/IAM/角色/憑證供應方式、PG pool/MinIO ACL；本機非 root、TLS、STS 已驗。API/Render 本機候選 image 已 build source overlays，未正式 registry push |
| 21 | 目標 K8s 資源、30 min 尖峰、4 h 長穩、故障恢復 | 🟡 本機冷測資料已恢復；長穩與企業目標待驗 | [長測工具及恢復報告 83102e2](https://github.com/CurrentTi1024/secure-3d-render/tree/83102e228a94a751c45e54bbc295d9ebc9fd3ed8)（12 tests）。前20min、第三段部分共1085 requests；最後 telemetry 1298.407s，最終 cache HMAC audit 不完整。重連後驗證5個容器、網路、卷、私有暫存全部清理，零殘留。起始每 Pod 1 CPU request/limit、1.5GiB request/2GiB limit；正式需暖/長穩及目標叢集驗收。 |
| 22 | 維護文件、技術 PPT、圖版與驗收證據 | ✅ 目前已恢復證據同步完成；後續測量再更新 | 7 AP/ERD/MD/原始 JSON/技術 PPT v11（15頁；原14頁保留），第15頁冷暖快取、CPU/MEM/P95 可編輯表格，PowerPoint 實際驗證；[PPT 獨立分支 c25b518](https://github.com/CurrentTi1024/secure-3d-render/tree/c25b51831a61d502de9d359eea3b7745bd4aa9f8)。 |
| 23 | 三倉 code review/合併 main | ✅ 程式基線與 CI 已發布；PROD 另有門檻 | API a52dc61、Render 472897d、FE ada76cf，全數 GitHub Actions 綠。API54 + Render125 + FE38 = 217 unit/integration（另 build/Chrome）；未宣稱 30 次正式部署或零 bug。#17–21 的企業門檻未完成。 |
| 24 | GLB 刪面／實體挖孔 | 🟡 有限表面裁切三倉最新真實串接通過；實體挖空待驗 | 獨立 Render [ef79207](https://github.com/CurrentTi1024/secure-3d-render/tree/ef792072057604b7f0d7788a291e022ad7b2ca1f)、API [998f010](https://github.com/CurrentTi1024/secure-3d-render-api/tree/998f010bf7a0a36e183766ff09749c73ad5eab4c)、FE [5c4e7e8](https://github.com/CurrentTi1024/secure-3d-render-frontend/tree/5c4e7e81a47d87f655356f0b1341a0a8fb776809)；114 真 PG/MinIO/Render 回歸無 skip，實際 Chromium e2e 12→20 面/rev0→1，零模型下載，前後 ISO PNG、競態與惡意 PNG 拒絕、原子保存。標準 10k 不變，100k 私有 server-only profile 實測兩種 99,856 具貼圖合成模型，paired PNG1.698/1.900s、peak493.45MiB。任意實體、正式環境未驗；gate off、不合併 main。 |
| 25 | 碰撞與干涉檢查 | ⏸️ 後續優化 | 使用 URDF collision 或專用 mesh 的精度/效能 trade-off，依用戶指示暫不納入當前復賽交付 |

## 已驗證發布與測試

| 倉庫 | 已驗證 main | GitHub Actions |
|---|---|---|
| API | `a52dc6168957ab0f9468eceae947c720f0340ca6` | [51210924015：成功](https://github.com/CurrentTi1024/secure-3d-render-api/actions/runs/51210924015)，真隔離 PG/MinIO/Render gates |
| Render | `472897d1a8620d4767944dc6e47c89ee1d857570` | [51215492562：成功](https://github.com/CurrentTi1024/secure-3d-render/actions/runs/51215492562)，Linux CPU VTK、7z subprocess、non-root Docker |
| Frontend | `ada76cf9ecaeb616c31ae68b5b256ed3e4778b98` | [51208981842：成功](https://github.com/CurrentTi1024/secure-3d-render-frontend/actions/runs/51208981842)，build、Chromium、Demo |

獨立表面裁切實驗：Render 200 tests；API 26 contract、46 targeted、55 full gates（重疊套件不可加總）；FE 43 unit、6 組 canonical Chromium、真 browser E2E 與動畫回歸。參閱各分支的 [Render contract](https://github.com/CurrentTi1024/secure-3d-render/blob/feat/workshop-glb-edit-study-20261223/docs/surface-cut-private-contract-20261223.md)、[API contract](https://github.com/CurrentTi1024/secure-3d-render-api/blob/feat/workshop-glb-surface-cut-v23/docs/v2.3/surface-cut-feature-contract.md)、[FE verification](https://github.com/CurrentTi1024/secure-3d-render-frontend/blob/feat/workshop-glb-edit-20261223/docs/surface-cut-frontend-20261223.md)。淺層單面開窗正視圖 0 個像素變化，ISO 14,172 個像素變化；同攝影機前後 PNG 實際渲染、同一模型 SHA。任意閉合實體 [Manifold study](https://github.com/CurrentTi1024/secure-3d-render/blob/feat/workshop-glb-edit-study-20261223/docs/glb-manifold-study-20261223.md) 與百萬面 [surface study](https://github.com/CurrentTi1024/secure-3d-render/blob/feat/workshop-glb-edit-study-20261223/docs/glb-edit-study-20261223.md) 均為研究，並非已正式開放的功能。

**12/23 20:46 補充實測：** [URDF per-link LOD 候選技術與 public-model HTTP](https://github.com/CurrentTi1024/secure-3d-render/blob/feat/workshop-native-link-lod-20261223/docs/native-link-lod-candidate.md)：不改原始 link mesh/FK/碰撞/量測，源解碼先加載，只有 derivative cache 冷；六實例 exact 2.541s、proxy 2.041s、warm joint 1.123s，非 P95 或 cold boot。GLB 最新 [dense candidate](https://github.com/CurrentTi1024/secure-3d-render/blob/feat/workshop-glb-dense-cloud-20261223/docs/glb-dense-candidate-20261223.md)；兩種近十萬面帶貼圖模型原始 SHA／材質／貼圖與派生 digest 驗證，server-only 100k，不改 API/FE 10k 正式限制。最新 [跨三倉驗收 JSON](https://github.com/CurrentTi1024/secure-3d-render-api/blob/feat/workshop-glb-surface-cut-v23/docs/v2.3/surface-cut-cross-review-verification-20261223.json)：真114/114回歸、兩輪fixture清理、瀏覽器17 POST無模型下載，原獨立分支已正常快轉。

本機冷測恢復證據：[可重現脫敏統計 JSON](https://github.com/CurrentTi1024/secure-3d-render/blob/feat/workshop-v23-long-soak/docs/performance/v23-cold30-recovered-partial.json)、[方法、CPU/記憶體、逐段統計與清理](https://github.com/CurrentTi1024/secure-3d-render/blob/feat/workshop-v23-long-soak/docs/v23-long-soak.md)。1 RPS 達 98.17% 成功而非全成功；2 RPS 部分為 76.22%，不能代表整段。最大 cgroup 峰值 1457.48MiB/2048MiB（71.2%）；不據此認定記憶體是瓶頸。受控 503 顯示服務 admission/冷請求的排程與延遲仍需優化。先保守以冷 0.5 RPS 為已實測無拒絕邊界、暖 1 RPS 為短測觀察值，不承諾正式 SLA。

## 剩餘工作優先順序

1. Windows 已復連，恢復 0.5/1 RPS 完整段與 2 RPS 部分資料；原測試隔離資源清理完成。待其他本機回歸測試完成後執行暖快取長測對照、視結果安排 4h 長穩；不重複覆寫原報告。
2. GLB 獨立三倉已完成安全複審與交叉驗收，URDF per-link display-only 候選已驗真公開模型；仍須真實生成模型 corpus、全面材質/實體挖空、正式隔離与多 Pod 容量。Admin 跨隊授權需依原需求實作並聯測，禁止代報；API 路徑已依用戶較新明示確認 `/api/v1/{feature}/{function}`，不遷移。
3. 公司需提供：官網 SSO/roster、兩個真實 AI POST endpoint/契約、非生產 PG/MinIO/K8s、registry/CA/IAM、舊資料盤點與報名 sandbox。密鑰安全配置，不在聊天或公開 repo 中傳送。
4. 目標叢集實測：冷熱 0.5/1/2 RPS、4 RPS 過載限流、30min 峰值、4h 長穩、故障恢復及監控；完成後更新性能文件及 PPT，通過 official gates 才部署 PROD。
5. 碰撞與干涉依既定需求延期，非本次正式交付的必要條件。

**禁止將合成供應端、短時間壓測、公開模型授權、原型或本機鏡像當成正式可上線證據。**
