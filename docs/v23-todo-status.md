# Robotic Workshop V2.3｜待辦追蹤與正式放行門檻

更新：2026-12-23 20:27（UTC+8）。此處以已驗證的遠端 main、獨立功能分支與測試證據為準，區分程式發布、隔離驗收、正式企業環境驗收。**已推送 main 不等同已部署公司 PROD。** 2026-12-23 08:28 使用者決定先發布程式基線，再推送驗證後的優化。

狀態圖例：✅ 本機已實作並有驗收證據；🟡 本機已驗證但正式環境／容量／外部介面未驗；🔴 尚未完成，列明原因。完成本機項目不等於正式放行。

| # | 任務 | 目前狀態 | 驗收證據 / 下一步 |
|---:|---|---|---|
| 01 | 需求、7 AP 架構、ERD、Mermaid、API 契約 | ✅ 基線完成 | 最新 9 domain tables、7 AP PNG/SVG/Mermaid、OpenAPI、route matrix；[API 32 項放行清單](https://github.com/CurrentTi1024/secure-3d-render-api/blob/main/docs/v2.3/release-checklist-v2.3.md) |
| 02 | PG、SQLAlchemy asyncpg、Alembic migration 與連線 | ✅ 本機完成 | PG 16 實際 migration、並發鎖、TLS verify-full、pool 恢復、非破壞性 legacy guard；真目標舊資料另列 #19 |
| 03 | Team workspace、角色、管理權限、common config | ✅ 本機完成 | 團隊隔離、admin 不可自賦權、字典 CRUD、Monotonic roster；正式身份另列 #17 |
| 04 | POST 路由、code/message/data、Axios 統一處理 | ✅ 本機完成 | 25 業務 POST、14 條 Image2CAD split 契約、146 assertions、HTTP/biz/binary；正式 Gateway 另列 #17 |
| 05 | PG job queue、雙 AI Worker、限流、lease/fence | ✅ 本機完成 | 75 組、8 identities 實際 PG；global/source/per-worker admission、原 ID 重試、ACK loss、durable replay 語義；10 萬筆統計 55.88→0.074ms 合成 PG |
| 06 | 真實 AI upstream 執行、七檔輸出／release timing | 🟡 本機替身通過 | 實際 HTTP synthetic producer + real worker/PG/MinIO、模型和六張 PNG；Image2CAD 真 upstream、Text2CAD adapter 契約仍待供應方 |
| 07 | MinIO 原始文件、覆蓋、soft delete、原子保存／重開 | ✅ 本機完成 | 真 MinIO，SHA、CAS、fence、同 assetId 換檔、GC、assembly pins／重複組裝，刪除來源後仍可重開；企業 IAM/TLS 另列 #20 |
| 08 | Robot Library 管理、分類/廠商、來源、搜尋、匯入 | ✅ 本機核心完成 | 遠端查詢／新增 common config、管理 API、分類與廠商聯動、6 視圖、admin route；正式身份與上架另列 #16/17 |
| 09 | 真實廠商模型相容性、URDF/GLB/ZIP/7z | 🟡 部分相容、待正式樣本 | 舊版 220 包基本 HTTP 匯入/PNG；V2.3 有真 ZIP/7z、8 種惡意/異常包、native 渲染/關節、B1/G1/Nero/DOBOT 等；myCobot DAE 不兼容有明確拒絕，不冒稱全部支援 |
| 10 | 前端路由、Step 01–04、模態/六視圖、任務中心與模型庫 | ✅ 本機候選完成 | 18 語、162 locale/route 佈局檢查、新版 18 步實頁示例、16 actual/11 prototype 視覺比較、38/38 units & build；實際官網視覺/報名需 #17 |
| 11 | 3D 編輯、關節 FK、尺寸、量測、位移、Undo/Redo | ✅ 本機核心完成 | 真 API/Render/PG 流程、原生關節與 pin、覆蓋重開、40 history entries；Chromium 31 frame 慢回應 coalescing／指標/鍵盤；沒有宣稱所有產品視覺細節 1:1 |
| 12 | Render 動態降面、原始幾何／精度隔離、快取 | ✅ 本機候選完成 | 靜態 1.5M/source display-only、3M original scene/1M display；保護 native URDF、exact 1M/source/1.5M scene。品質 gate、scope LRU、原始 pose 不變，125/125 tests |
| 13 | URDF 每 link 動態 proxy、原生重型混合場景 | 🔴 尚未啟用（研究已完成） | B1/G1 離線 feasibility 1,217,466→999,966；live endpoint 仍拒絕 native protected floor >1M。必須驗證品質、材質、FK/pose/cache、exact 量測與容量後才啟用。 |
| 14 | 跨 Pod 共享 proxy cache、預先降面 | 🟡 共享 cache 本機短測通過；預處理未啟用 | scoped HMAC/STS/TLS；2GiB warm 1 RPS 60/60、P95 1.697s、CPU 1.319 core-s/success，12 cache objects 均驗證。冷測進行後本機離線，勿等同暖快取 SLA；正式 IAM/TLS、長穩及 prewarm 策略待驗。 |
| 15 | CPU/GPU、面數、四 Pod 混合容量與 RPS 公式 | 🟡 冷 0.5RPS 完整段通過；1RPS 仍受限 | 本機 4×1 CPU/2GiB 冷 0.5RPS 連續10min 300/300，P95 1.981s、P99 6.024s、峰值 1151.81MiB；下一個 1RPS 段只驗證 401 成功、11 受控503（412 次），峰值 1457.49MiB。尚未取回 30min 完整報告；暖 1RPS 60/60 P95 1.697s，不能當冷啟動容量。 |
| 16 | 公開廠商資產整理、打包、Git/Docker | 🟡 16 公開包已推 Git，鏡像未推 Hub | `CurrentTi1024/robot-library` main 4f6e250（明確批准的 16 包、各包低於 32MiB；非私有包；本機再次校驗 16/16、52,192,322 bytes 合計、最大 ZIP 5,676,228 bytes、最大展開 31,159,395 bytes）；本機 data-only image 50,416,816 bytes 可抽取；遠端 main SHA 已再次確認。Docker Desktop 未發現 Docker Hub 登入帳號，registry namespace/login 待提供；其他廠商須授權後上架 |
| 17 | 官網 React 整合、SSO/roster、管理員、Step4 正式報名 | 🔴 正式外部聯調未完成 | 需要實際官網根/子路徑、SSO/roster 契約、Gateway ACL、正式 sandbox 報名與回跳。不得送正式報名冒充測試 |
| 18 | Image2CAD / Text2CAD 真服務聯調 | 🔴 正式外部聯調未完成 | 需要兩個真實 POST producer 測試地址與規格，durable exact replay、receipt retention、6 視角真結果、確認 GPU 完成語義後 release |
| 19 | PG legacy 資料切換、對帳、rollback | 🔴 真資料待驗 | 9 表與 migration guard 已完成；若舊資料非空需實際 mapping/SHA/引用/任務和停舊寫入對帳、回退演練。不可自動猜資料 |
| 20 | 企業 MinIO/PG/IAM/TLS/registry 部署 | 🔴 正式環境待驗 | 需正式非生產環境的 CA/IAM/角色/憑證供應方式、PG pool/MinIO ACL；本機非 root、TLS、STS 已驗。API/Render 本機候選 image 已 build source overlays，未正式 registry push |
| 21 | 目標 K8s 資源、30 min 尖峰、4 h 長穩、故障恢復 | 🟡 本機長測中斷；企業目標未驗 | [長測工具 0d04e72](https://github.com/CurrentTi1024/secure-3d-render/tree/0d04e72a96ce3c735e33c2a677aca2e11b0a388f) 已推獨立分支，7 units、真 5h STS/ACL、單 Pod 2/2 smoke；冷 30min 實驗中途 Windows 離線，最後資料見 #15。重連後先恢復報告及核對清理。建議起始每 Pod 1 CPU request/limit、1.5GiB request/2GiB limit；需實際目標叢集驗收。 |
| 22 | 維護文件、技術 PPT、圖版與驗收證據 | 🟡 基線文件/PPT 完成；長測待補 | 7 AP/ERD/MD/原始 JSON/技術 PPT v10（14頁），CPU/MEM/RPS/動態 LOD 與 2GiB warm shared cache 已更新；30min 完整證據待本機重連後再補，勿以部分數據冒稱完成。 |
| 23 | 三倉 code review/合併 main | ✅ 程式基線與 CI 已發布；PROD 另有門檻 | API a52dc61、Render 472897d、FE ada76cf，全數 GitHub Actions 綠。API54 + Render125 + FE38 = 217 unit/integration（另 build/Chrome）；未宣稱 30 次正式部署或零 bug。#17–21 的企業門檻未完成。 |
| 24 | GLB 刪面／實體挖孔 | 🟡 有限表面裁切獨立版三倉通過；實體挖空待驗 | Render [441677b](https://github.com/CurrentTi1024/secure-3d-render/tree/441677b6e6773cf077829a6054d132f33237830f)、API [80abb67](https://github.com/CurrentTi1024/secure-3d-render-api/tree/80abb677215ed50253e6ac44e9ee35adb6fe2cb6)、FE [4b8233f](https://github.com/CurrentTi1024/secure-3d-render-frontend/tree/4b8233f1ca7f9dc8eeda5f715b3e77b208871e53)，真 Chromium→API/PG/MinIO/VTK，12→20 面、revision 0→1、前後 PNG/ISO、原子保存、隊伍隔離；gate off、未合併 main。10k source、100k result、32MiB、4M texture px。百萬面表面研究與 closed-solid feasibility 不代表任意實體挖空或高面數正式 endpoint。 |
| 25 | 碰撞與干涉檢查 | ⏸️ 後續優化 | 使用 URDF collision 或專用 mesh 的精度/效能 trade-off，依用戶指示暫不納入當前復賽交付 |

## 已驗證發布與測試

| 倉庫 | 已驗證 main | GitHub Actions |
|---|---|---|
| API | `a52dc6168957ab0f9468eceae947c720f0340ca6` | [51210924015：成功](https://github.com/CurrentTi1024/secure-3d-render-api/actions/runs/51210924015)，真隔離 PG/MinIO/Render gates |
| Render | `472897d1a8620d4767944dc6e47c89ee1d857570` | [51215492562：成功](https://github.com/CurrentTi1024/secure-3d-render/actions/runs/51215492562)，Linux CPU VTK、7z subprocess、non-root Docker |
| Frontend | `ada76cf9ecaeb616c31ae68b5b256ed3e4778b98` | [51208981842：成功](https://github.com/CurrentTi1024/secure-3d-render-frontend/actions/runs/51208981842)，build、Chromium、Demo |

獨立表面裁切實驗：Render 200 tests；API 26 contract、46 targeted、55 full gates（重疊套件不可加總）；FE 43 unit、6 組 canonical Chromium、真 browser E2E 與動畫回歸。參閱各分支的 [Render contract](https://github.com/CurrentTi1024/secure-3d-render/blob/feat/workshop-glb-edit-study-20261223/docs/surface-cut-private-contract-20261223.md)、[API contract](https://github.com/CurrentTi1024/secure-3d-render-api/blob/feat/workshop-glb-surface-cut-v23/docs/v2.3/surface-cut-feature-contract.md)、[FE verification](https://github.com/CurrentTi1024/secure-3d-render-frontend/blob/feat/workshop-glb-edit-20261223/docs/surface-cut-frontend-20261223.md)。淺層單面開窗正視圖 0 個像素變化，ISO 14,172 個像素變化；同攝影機前後 PNG 實際渲染、同一模型 SHA。任意閉合實體 [Manifold study](https://github.com/CurrentTi1024/secure-3d-render/blob/feat/workshop-glb-edit-study-20261223/docs/glb-manifold-study-20261223.md) 與百萬面 [surface study](https://github.com/CurrentTi1024/secure-3d-render/blob/feat/workshop-glb-edit-study-20261223/docs/glb-edit-study-20261223.md) 均為研究，並非已正式開放的功能。

## 剩餘工作優先順序

1. 本機 Windows 恢復連線：先取回已啟動的 30min 冷測完整資料，確認隔離測試資源已清理；不可重複啟動或覆寫既有證據。之後決定暖快取對照與 4h 長穩。冷 0.5RPS 首段已完成，後續資料為部分，不宣稱整場通過。
2. 可獨立完成的遠端／雲端工作：三倉獨立裁切安全、邊界與回歸複審；URDF per-link display-only proxy、保留原始精度；真實生成模型高面數、複雜材質和實體挖空仍需獨立驗證。雲端結果另列，不代替 Windows 實測或企業叢集容量。
3. 公司需提供：官網 SSO/roster、兩個真實 AI POST endpoint/契約、非生產 PG/MinIO/K8s、registry/CA/IAM、舊資料盤點與報名 sandbox。密鑰安全配置，不在聊天或公開 repo 中傳送。
4. 目標叢集實測：冷熱 0.5/1/2 RPS、4 RPS 過載限流、30min 峰值、4h 長穩、故障恢復及監控；完成後更新性能文件及 PPT，通過 official gates 才部署 PROD。
5. 碰撞與干涉依既定需求延期，非本次正式交付的必要條件。

**禁止將合成供應端、短時間壓測、公開模型授權、原型或本機鏡像當成正式可上線證據。**
