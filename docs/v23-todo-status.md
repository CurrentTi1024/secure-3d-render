# Robotic Workshop V2.3｜待辦追蹤與正式放行門檻

更新：2026-12-23。以下是目前三倉候選版本的**實際完成與待驗狀態**。不是「已在公司 PROD 上線」聲明。舊版 release-todo/progress 的歷史項目以本頁與 [API 32 項放行清單](https://github.com/CurrentTi1024/secure-3d-render-api/blob/feat/workshop-production-v23/docs/v2.3/release-checklist-v2.3.md)為準。Render 候選核心程式 00b5b25，其後資源/2GiB/共享快取證據更新 94c0cb4（本頁追蹤）；API 620da86；Frontend 683f07d。分支均為 `feat/workshop-production-v23`，已推送。2026-12-23 08:28 UTC+8 使用者決定先發布這版本至 main 作為程式基線，正式部署 gates 不變。

狀態圖例：✅ 本機已實作並有驗收證據；🟡 本機已驗證但正式環境／容量／外部介面未驗；🔴 尚未完成，列明原因。完成本機項目不等於正式放行。

| # | 任務 | 目前狀態 | 驗收證據 / 下一步 |
|---:|---|---|---|
| 01 | 需求、7 AP 架構、ERD、Mermaid、API 契約 | ✅ 候選完成 | 最新 9 domain tables、7 AP PNG/SVG/Mermaid、OpenAPI、route matrix；既有版本保留 |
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
| 13 | URDF 每 link 動態 proxy、原生重型混合場景 | 🔴 尚未啟用（研究已完成） | B1/G1 joint/link 變換不變的離線 feasibility 1,217,466→999,966；live endpoint仍拒絕 native protected floor>1M。需獨立實作質量/材質/pose/cache/壓測，不能降低 exact 精度 |
| 14 | 跨 Pod 共享 proxy cache、預先降面 | 🟡 共享 cache 本機驗證；預處理未實作 | scoped HMAC/STS/TLS 合成同 scope 7.802→1.613s；四隊 2GiB warm shared 1 RPS 60/60、P95 1.697s、CPU 1.319 core-s/success；12 cache object 均驗證。預設關閉，冷啟動、正式 MinIO 政策／長穩；生成後預先常用 cap 目前只是建議 |
| 15 | CPU/GPU、面數、四 Pod 混合容量與 RPS 公式 | 🟡 暖 cache 1RPS 本機通過，容量尚未放行 | 1 CPU worker one inflight；1.5GiB 四隊 0.5RPS 30/30，1RPS 32/60（28 503），優化後 peak 1015.7 MiB。2GiB 同條件 0.5RPS 30/30、1RPS 32/60，P95 7.083s、peak 1456.5MiB；共享 warm 1RPS 60/60、P95 1.697s、peak 986.5MiB；正式壓測另列 #21 |
| 16 | 公開廠商資產整理、打包、Git/Docker | 🟡 16 公開包已推 Git，鏡像未推 Hub | `CurrentTi1024/robot-library` main 4f6e250（明確批准的 16 包、各包低於 32MiB；非私有包；本機再次校驗 16/16、52,192,322 bytes 合計、最大 ZIP 5,676,228 bytes、最大展開 31,159,395 bytes）；本機 data-only image 50,416,816 bytes 可抽取；遠端 main SHA 已再次確認。Docker Desktop 未發現 Docker Hub 登入帳號，registry namespace/login 待提供；其他廠商須授權後上架 |
| 17 | 官網 React 整合、SSO/roster、管理員、Step4 正式報名 | 🔴 正式外部聯調未完成 | 需要實際官網根/子路徑、SSO/roster 契約、Gateway ACL、正式 sandbox 報名與回跳。不得送正式報名冒充測試 |
| 18 | Image2CAD / Text2CAD 真服務聯調 | 🔴 正式外部聯調未完成 | 需要兩個真實 POST producer 測試地址與規格，durable exact replay、receipt retention、6 視角真結果、確認 GPU 完成語義後 release |
| 19 | PG legacy 資料切換、對帳、rollback | 🔴 真資料待驗 | 9 表與 migration guard 已完成；若舊資料非空需實際 mapping/SHA/引用/任務和停舊寫入對帳、回退演練。不可自動猜資料 |
| 20 | 企業 MinIO/PG/IAM/TLS/registry 部署 | 🔴 正式環境待驗 | 需正式非生產環境的 CA/IAM/角色/憑證供應方式、PG pool/MinIO ACL；本機非 root、TLS、STS 已驗。API/Render 本機候選 image 已 build source overlays，未正式 registry push |
| 21 | 目標 K8s 資源、30 min 尖峰、4 h 長穩、故障恢復 | 🔴 需目標環境 | 建議初始 4 Render × 1 CPU request/limit、1.5GiB request/2GiB limit（正式需測）；0.1CPU request 對冷混合負載不足；實際監控與容量決策，未完成不可宣稱 PROD 穩定 |
| 22 | 維護文件、技術 PPT、圖版與驗收證據 | ✅ 候選資料已更新 | 7 AP/ERD/MD/原始 JSON/技術 PPT 版本10（14頁）；更新 CPU/MEM/RPS/動態 LOD，原 11 頁保持，2GiB / shared cache 四隊實測均已更新 PPT |
| 23 | 三倉 code review/合併 main | 🟡 main 程式已發布，正式部署 blocked | API54 + Render125 + FE38 = 217 unit/integration（另 build/Chrome）與 32 gate 核對。未宣稱 30 次正式部署或零 bug。外部 #17–21 完成並容量達標才正式部署；main 程式基線依最新決定先發布 |
| 24 | GLB 刪面／實體挖孔 | 🔴 尚未產品化（隔離研究已通過） | [獨立研究分支](https://github.com/CurrentTi1024/secure-3d-render/blob/feat/workshop-glb-edit-study-20261223/docs/glb-edit-study-20261223.md) remote cf1257e：36/36 tests、四個小型 Demo GLB VTK before/after、兩種 1M 合成表面模型的 1 CPU/2GiB 實測 1.436–1.603s geometry+reload、1.366–1.479s 兩張 PNG；原始 SHA/貼圖/材質不變。預設10k，明確 experiment opt-in 1M、邊界候選25k guard。任意閉合實體 Boolean、真實 AI 生成 fab 樣本、正式前後端 UI/API/覆蓋尚未完成。只 GLB、不改 URDF，絕不合併當前 release |
| 25 | 碰撞與干涉檢查 | ⏸️ 後續優化 | 使用 URDF collision 或專用 mesh 的精度/效能 trade-off，依用戶指示暫不納入當前復賽交付 |

## 未完成工作優先順序

1. 本機已完成同工況 2GiB 與共享 cache 四隊混合對照、保留 raw evidence；繼續評估冷啟動預處理、原生 per-link LOD（不改正式 exact geometry）；更新 PPT/MD 和候選提交。
2. 使用者/公司須提供：官網 SSO/roster 與兩個真實 AI endpoint 契約；可訪問的非生產 PG/MinIO/K8s、registry/CA/IAM 與舊資料盤點流程；正式報名 sandbox。密鑰由公司安全渠道配置，不在聊天中傳送。
3. 目標實測：目標節點冷熱請求、0.5/1/2 RPS、4 RPS 限流、故障恢復與監控、至少 30 分鐘尖峰及 4 小時長穩。驗收到 official gates 才正式部署 PROD；main 可先作程式基線。
4. 獨立功能：GLB 裁切/挖孔研究分支已推，下一步是 10k→百萬面可擴展分類/空間索引、取得代表性生成 GLB、任意 watertight/非流形邊界策略與可靠 Boolean，通過後接正式 preview/apply/atomic save/undo UI/API。與主線 release 解耦，此次 main 不合併研究代碼。碰撞後續。

**本頁不把合成供應端、短時間壓測、公開模型授權、原型或本機鏡像當成正式可上線證據。**

## 2026-12-23 CI 補強

Frontend main ada76cf 的 GitHub Actions run 51208981842 全部成功（格式、typecheck、38 單測、build、6 組 Chromium、Demo 播放）。Render 新增 `.github/workflows/render-v23.yml` 執行 pinned CPU VTK 依賴、Ruff、完整本機測試的 Linux 等價命令與非 root Docker smoke；API 新增 pinned Render/MinIO/PostgreSQL 的獨立 release CI，執行既有 54 項真服務本機契約 suite，禁止 skip。兩份 YAML/Bash 靜態驗證與現有 Ruff 通過；GitHub 首次新 workflow 尚待實際跑完。CI 使用本機隔離替身，**不代表正式企業部署驗收**。API workflow 的 Render checkout 固定提交，跨倉 contract 更新時應同步調整該 pin，並保留可追溯版本。
### 2026-12-23 main 與百萬面研究更新

三倉 main 實際完成快轉發布：API deedaa3、Render e36ba6b、Frontend ada76cf；後續 CI 工作流修正 API a912bef、Render 5a0ebbb 已正常快轉 main。Frontend GitHub Actions run [51208981842](https://github.com/CurrentTi1024/secure-3d-render-frontend/actions/runs/51208981842) 全部成功。API/Render 新 workflow 已被 GitHub Actions 頁面識別，但截至本次查詢尚未有首次 run；不可宣稱 CI 已通過。GLB 研究分支 cf1257e 已獨立推送，不合併主線。正式企業環境、真上游及安全部署仍需同原放行門檻。
CI 追蹤：Render 首次遠端 run 51210909617 的 121/125 通過，4 個 7z 失敗。根因為 pytest 設定只將 src 注入母程序的 `sys.path`，隔離 7z subprocess 不繼承它。本機 Linux 容器以同一檔案復現，設定 `PYTHONPATH=/app/src` 後成功（生產 Docker 原本即設定）。CI 對應加入 workspace/src，未放寬任何 7z 資源限制或改動生產解析程式。等待修正後遠端重跑；API CI 已啟動完整隔離 gate。

### Verified main release gates (2026-12-23, 08:47 UTC+8)

All three GitHub Actions workflows passed at the following tested main commits:
- API `a52dc6168957ab0f9468eceae947c720f0340ca6`: [run 51210924015](https://github.com/CurrentTi1024/secure-3d-render-api/actions/runs/51210924015), including contract and full isolated PostgreSQL/MinIO/Render release gates.
- Render `a544080c6b0534e7e87506b9b4d79b5a418f975e`: [run 51211331906](https://github.com/CurrentTi1024/secure-3d-render/actions/runs/51211331906), including CPU VTK, 7z subprocess environment, and non-root Docker image smoke.
- Frontend `ada76cf9ecaeb616c31ae68b5b256ed3e4778b98`: [run 51208981842](https://github.com/CurrentTi1024/secure-3d-render-frontend/actions/runs/51208981842), including build, Chromium and demo playback.

Item 23: source release and automated CI gates passed; target company infrastructure and real external integrations are still required before PROD. Local synthetic fixtures are not official upstream services.

Item 24: independent GLB study [f3d2254](https://github.com/CurrentTi1024/secure-3d-render/tree/f3d22542d8404fab7bac7b4a71007b957f75bc4c) adds a closed-solid Boolean feasibility test, not just an open-surface window. [Study report](https://github.com/CurrentTi1024/secure-3d-render/blob/feat/workshop-glb-edit-study-20261223/docs/glb-manifold-study-20261223.md): 49 Windows tests and 13 Linux container tests passed; sphere, cylinder and one closed simulated cabinet component actually rendered before/after; volume, source SHA and material checks passed. General self-intersecting, textured or arbitrary generated solid meshes are not certified. Product API/UI, atomic storage integration and million-face solid benchmarks remain incomplete. Keep this feature on the independent branch.

### Independent surface-window feature and soak harness (2026-12-23, 09:09 UTC+8)

All three independent feature branches are pushed and verified, while production code on main remains unchanged:
- [Render study 441677b](https://github.com/CurrentTi1024/secure-3d-render/tree/441677b6e6773cf077829a6054d132f33237830f): 200 tests, private gated capability/preview/derive, exact authored coordinate bounds, deterministic SHA, paired source/result PNG plus ISO. A shallow box showed 0 changed front-view pixels but 14,172 changed ISO pixels. Both previews use the same camera and recipe.
- [API 80abb67](https://github.com/CurrentTi1024/secure-3d-render-api/tree/80abb677215ed50253e6ac44e9ee35adb6fe2cb6): 26 contract, 46 targeted and 55 full gate tests (overlapping suites, do not add totals). Real PG/MinIO/Render; migration 0004 upgrade/rollback; per-team authorization, TTL, duplicate save, replay, source/derivative SHA, asset CAS and pinned assembly consistency.
- [Frontend 4b8233f](https://github.com/CurrentTi1024/secure-3d-render-frontend/tree/4b8233f1ca7f9dc8eeda5f715b3e77b208871e53): 43 unit tests, production build, six canonical Chromium suites, demo checks and protected surface-cut browser scenarios. Real browser/API/PG/MinIO/VTK test changed 12 to 20 triangles, revision 0 to 1; zero browser errors and zero delivered model downloads.

Item 24: the limited static unscaled GLB surface-cut product path passes local end-to-end validation, default disabled and not merged. Source cap 10k, result cap 100k, 32 MiB, 4M texture pixels; placement-changing cuts rejected. Arbitrary solid excavation, dense actual generated assets, native isolation in target K8s and more real model fixtures remain unresolved. Prior million-face surface study is not this API's verified cap. No arbitrary solid Boolean endpoint.

Item 21: [long-soak harness 0d04e72](https://github.com/CurrentTi1024/secure-3d-render/tree/0d04e72a96ce3c735e33c2a677aca2e11b0a388f) pushed separately, verified 7 unit tests, 30m/4h schedule projections and actual one-pod 2/2 HTTP smoke. Real 5h STS lease, restricted access and complete fixture cleanup verified. The 30m four-pod cold-cache run is the next real benchmark; no 30m/4h result claimed yet. Official target resource/SLA gates remain open.
