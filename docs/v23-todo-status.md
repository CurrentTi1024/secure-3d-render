# Robotic Workshop V2.3｜待辦追蹤與正式放行門檻

更新：2026-12-23 23:22（UTC+8）。此處以已驗證的遠端 main、獨立功能分支與測試證據為準，區分程式發布、隔離驗收、正式企業環境驗收。**已推送 main 不等同已部署公司 PROD。** 2026-12-23 08:28 使用者決定先發布程式基線，再推送驗證後的優化。

狀態圖例：✅ 本機已實作並有驗收證據；🟡 本機已驗證但正式環境／容量／外部介面未驗；🔴 尚未完成，列明原因。完成本機項目不等於正式放行。

| # | 任務 | 目前狀態 | 驗收證據 / 下一步 |
|---:|---|---|---|
| 01 | 需求、7 AP 架構、ERD、Mermaid、API 契約 | ✅ 基線完成 | 最新 9 domain tables、7 AP PNG/SVG/Mermaid、OpenAPI、route matrix；[API 32 項放行清單](https://github.com/CurrentTi1024/secure-3d-render-api/blob/main/docs/v2.3/release-checklist-v2.3.md) |
| 02 | PG、SQLAlchemy asyncpg、Alembic migration 與連線 | ✅ 本機完成 | PG 16 實際 migration、並發鎖、TLS verify-full、pool 恢復、非破壞性 legacy guard；真目標舊資料另列 #19 |
| 03 | Team workspace、角色、管理權限、common config | ✅ 本機真實隔離／Admin跨隊驗收完成 | API [b9185d4](https://github.com/CurrentTi1024/secure-3d-render-api/tree/b9185d486622589c46c14cc930a0bb7c2f833de9)／FE [e065898](https://github.com/CurrentTi1024/secure-3d-render-frontend/tree/e065898bb1d007fea21378bcf6226061ddce458f)，官方 Admin 明確選隊才可跨隊管理/生成，真 actor NT，獨立 canSubmitRegistration 禁止代報；寫入時角色撤銷不保存。真59 API/40 FE/6 Chromium/real browser 35 POST通過，已推 main；正式SSO待#17。 |
| 04 | POST 路由、code/message/data、Axios 統一處理 | ✅ 本機完成 | 25 業務 POST、14 條 Image2CAD split 契約、146 assertions、HTTP/biz/binary；正式 Gateway 另列 #17 |
| 05 | PG job queue、雙 AI Worker、限流、lease/fence | ✅ 本機完成 | 75 組、8 identities 實際 PG；global/source/per-worker admission、原 ID 重試、ACK loss、durable replay 語義；10 萬筆統計 55.88→0.074ms 合成 PG |
| 06 | 真實 AI upstream 執行、七檔輸出／release timing | 🟡 本機替身通過 | 實際 HTTP synthetic producer + real worker/PG/MinIO、模型和六張 PNG；Image2CAD 真 upstream、Text2CAD adapter 契約仍待供應方 |
| 07 | MinIO 原始文件、覆蓋、soft delete、原子保存／重開 | ✅ 本機完成 | 真 MinIO，SHA、CAS、fence、同 assetId 換檔、GC、assembly pins／重複組裝，刪除來源後仍可重開；企業 IAM/TLS 另列 #20 |
| 08 | Robot Library 管理、分類/廠商、來源、搜尋、匯入 | ✅ 本機核心完成 | 遠端查詢／新增 common config、管理 API、分類與廠商聯動、6 視圖、admin route；正式身份與上架另列 #16/17 |
| 09 | 真實廠商模型相容性、URDF/GLB/ZIP/7z | 🟡 部分相容、待正式樣本 | 舊版 220 包基本 HTTP 匯入/PNG；V2.3 有真 ZIP/7z、8 種惡意/異常包、native 渲染/關節、B1/G1/Nero/DOBOT 等；myCobot DAE 不兼容有明確拒絕，不冒稱全部支援 |
| 10 | 前端路由、Step 01–04、模態/六視圖、任務中心與模型庫 | ✅ 本機候選完成 | 18 語、162 locale/route 佈局檢查、新版 18 步實頁示例、16 actual/11 prototype 視覺比較、38/38 units & build；實際官網視覺/報名需 #17 |
| 11 | 3D 編輯、關節 FK、尺寸、量測、位移、Undo/Redo | ✅ 本機核心完成 | 真 API/Render/PG 流程、原生關節與 pin、覆蓋重開、40 history entries；Chromium 31 frame 慢回應 coalescing／指標/鍵盤；沒有宣稱所有產品視覺細節 1:1 |
| 12 | Render 動態降面、原始幾何／精度隔離、快取 | ✅ 本機候選完成 | 靜態 1.5M/source display-only、3M original scene/1M display；保護 native URDF、exact 1M/source/1.5M scene；品質 gate、scope LRU、原始 pose 不變，最新 151/151 Linux 回歸及 16/16 真 HTTP 通過。 |
| 13 | URDF 每 link 動態 proxy、原生重型混合場景 | ✅ 獨立候選新版真實公開模型通過；預設關閉 | [5ae9dd2](https://github.com/CurrentTi1024/secure-3d-render/tree/5ae9dd2e743fd7bd5f9305928c29c387f70a6d78)，TM16X×4＋TM20X×2 真 1CPU/2GiB；1,230,796→999,964，IoU .999679、MAE .4109/255，精確量測 6447.298 mm 前後一致，原始 SHA/FK/pose 不變；exact2.175s/cold derivative1.804s/warm joint0.957s、peak460.859MiB、161/161 Linux。2.97M protected floor 拒絕。隔離功能無正式負載/SLA，不合 main。 |
| 14 | 跨 Pod 共享 proxy cache、預先降面 | 🟡 本機完整性防護已發布，真實容量待驗 | 兩次 warm audit 未過；第三輪與第四輪 Linux直連的 precompute SHA 拒絕均正確、嚴格 cache12/12、0 未知/缺失。純合成同容器 network-none localhost raw HTTP 39/40，無 h11/ASGI/跨容器 bridge 仍出現同長度字節差；copy/pipe200/200，獨立雲端 raw+h11 600/600。尚不能歸因具體 OS/runtime/hardware 元件。一次安全重試真102/102。共享 cache 預設關閉，正式容量待乾淨 Linux。 |
| 15 | CPU/GPU、面數、四 Pod 混合容量與 RPS 公式 | 🟡 本機冷暖測量，正式容量未放行 | 四 Pod 各 1 CPU/2GiB。第一輪 warm 0.5/1/2 RPS 成功 300/300、597/600、1085/1200；第二輪 300/300、598/600、1093/1200，P95 1.707/1.883/2.249s，最高 cgroup 1410.44MiB。第三輪診斷 0.5 RPS 300/300、1 RPS 部分558/560，1忙碌503＋1完整性503後停；**第四輪 Linux 直連 0.5 RPS 部分165/166、1完整性503後停**，成功 P95 1.472s、峰值930.164MiB；其餘負載未跑。各次無 OOM/restart/timeout，不能作正式容量/SLA。 |
| 16 | 公開廠商資產整理、打包、Git/Docker | 🟡 16 公開包已推 Git，鏡像未推 Hub | `CurrentTi1024/robot-library` main 4f6e250（明確批准的 16 包、各包低於 32MiB；非私有包；本機再次校驗 16/16、52,192,322 bytes 合計、最大 ZIP 5,676,228 bytes、最大展開 31,159,395 bytes）；本機 data-only image 50,416,816 bytes 可抽取；遠端 main SHA 已再次確認。Docker Desktop 未發現 Docker Hub 登入帳號，registry namespace/login 待提供；其他廠商須授權後上架 |
| 17 | 官網 React 整合、SSO/roster、管理員、Step4 正式報名 | 🔴 正式外部聯調未完成 | 需要實際官網根/子路徑、SSO/roster 契約、Gateway ACL、正式 sandbox 報名與回跳。不得送正式報名冒充測試 |
| 18 | Image2CAD / Text2CAD 真服務聯調 | 🔴 正式外部聯調未完成 | 需要兩個真實 POST producer 測試地址與規格，durable exact replay、receipt retention、6 視角真結果、確認 GPU 完成語義後 release |
| 19 | PG legacy 資料切換、對帳、rollback | 🔴 真資料待驗 | 9 表與 migration guard 已完成；若舊資料非空需實際 mapping/SHA/引用/任務和停舊寫入對帳、回退演練。不可自動猜資料 |
| 20 | 企業 MinIO/PG/IAM/TLS/registry 部署 | 🔴 正式環境待驗 | 需正式非生產環境的 CA/IAM/角色/憑證供應方式、PG pool/MinIO ACL；本機非 root、TLS、STS 已驗。API/Render 本機候選 image 已 build source overlays，未正式 registry push |
| 21 | 目標 K8s 資源、30 min 尖峰、4 h 長穩、故障恢復 | 🔴 本機測試受傳輸完整性風險阻塞；正式目標環境待提供 | 第四輪 Linux直連0.5RPS165/166、1完整性503後保護停測，cache12/12，餘段未跑。純合成同容器 TCP39/40、非網路200/200、[獨立雲端對照600/600](https://github.com/CurrentTi1024/secure-3d-render/blob/a4b81f16cc07bc5b7ff93460129f2bc987d0c5f7/docs/performance/cloud-loopback-synthetic-control.md)；雲端無 Docker/cgroup 不能等價壓測。本機不盲跑4h；需要乾淨 Linux Docker 或公司非生產 K8s，重現 4×1CPU/2GiB、同樣本、全程 strict audit；建議起始1 CPU request/limit、1.5GiB request/2GiB limit，僅實測起點、非正式容量。 |
| 22 | 維護文件、技術 PPT、圖版與驗收證據 | ✅ 最新實測與文檔已同步 | 7 AP/ERD/MD/JSON；PPT v14 19 頁（原18頁逐件保留，追加第四輪反證、純TCP/非網路及獨立雲端對照）；中文微軟雅黑、英文 Arial，新增圖表皆為 native 可編輯並經實際 PowerPoint 驗證。最新文件見獨立 [PPT 分支](https://github.com/CurrentTi1024/secure-3d-render/tree/docs/robotic-workshop-ppt)。企業環境測試完成後更新。 |
| 23 | 三倉 code review/合併 main | ✅ 最新主線發布且三倉 CI 成功 | API f6fc63e、Render61b3c81、FE e065898，真102 API+Render聯測、既有151 Linux/16 HTTP、Admin 59 API/40 FE/實際 browser。一次完整性重試僅確證解析前拒絕、非 overload/timeout/未知副作用；不宣稱0 bug、企業正式放行。 |
| 24 | GLB 刪面／實體挖孔 | ✅ 最新有限表面裁切獨立三倉實測完成；任意實體待驗 | [Render a1e6405](https://github.com/CurrentTi1024/secure-3d-render/tree/a1e6405d095d8824722ad07f4fa5d6d88dfa0702)、[API 1897db2](https://github.com/CurrentTi1024/secure-3d-render-api/tree/1897db29eec38fc95ebdc425dd90cfaf5fa719f5)、[FE3897178](https://github.com/CurrentTi1024/secure-3d-render-frontend/tree/3897178274d1a75577aabce811ff3a3a164fb2b0) 已快轉。Linux236 pass/13項未啟用 solid 研究依賴跳過；真171 API零skip、FE45單測/8 Chromium，實際Admin跨隊29 POST，12→20面、rev0→1、6 PNG視圖、0 模型下載/0 瀏覽器錯誤；另獨立真PG持久actor審計1/1（非同一browser fixture）。標準10k、私有dense100k（99,856兩種模型真 paired1.55s）與安全隔離不變；任意實體/正式環境未驗、gate off、未合 main。 |
| 25 | 碰撞與干涉檢查 | ⏸️ 後續優化 | 使用 URDF collision 或專用 mesh 的精度/效能 trade-off，依用戶指示暫不納入當前復賽交付 |

## 已驗證發布與測試

| 倉庫 | 已驗證 main | GitHub Actions |
|---|---|---|
| API | `f6fc63eeb5d98a01f8a920970887cea4c7360ae4` | [51361472858：成功](https://github.com/CurrentTi1024/secure-3d-render-api/actions/runs/51361472858)，真 PG/MinIO/Render 102/102，零跳過 |
| Render | `61b3c8138c406ccc43d2a22f4d183ca74886f071` | [51361373752：成功](https://github.com/CurrentTi1024/secure-3d-render/actions/runs/51361373752)，Linux CPU VTK、7z、non-root、完整性校驗及專用503標記 |
| Frontend | `e065898bb1d007fea21378bcf6226061ddce458f` | [51344197363：成功](https://github.com/CurrentTi1024/secure-3d-render-frontend/actions/runs/51344197363) |

獨立表面裁切實驗：Render 200 tests；API 26 contract、46 targeted、55 full gates（重疊套件不可加總）；FE 43 unit、6 組 canonical Chromium、真 browser E2E 與動畫回歸。參閱各分支的 [Render contract](https://github.com/CurrentTi1024/secure-3d-render/blob/feat/workshop-glb-edit-study-20261223/docs/surface-cut-private-contract-20261223.md)、[API contract](https://github.com/CurrentTi1024/secure-3d-render-api/blob/feat/workshop-glb-surface-cut-v23/docs/v2.3/surface-cut-feature-contract.md)、[FE verification](https://github.com/CurrentTi1024/secure-3d-render-frontend/blob/feat/workshop-glb-edit-20261223/docs/surface-cut-frontend-20261223.md)。淺層單面開窗正視圖 0 個像素變化，ISO 14,172 個像素變化；同攝影機前後 PNG 實際渲染、同一模型 SHA。任意閉合實體 [Manifold study](https://github.com/CurrentTi1024/secure-3d-render/blob/feat/workshop-glb-edit-study-20261223/docs/glb-manifold-study-20261223.md) 與百萬面 [surface study](https://github.com/CurrentTi1024/secure-3d-render/blob/feat/workshop-glb-edit-study-20261223/docs/glb-edit-study-20261223.md) 均為研究，並非已正式開放的功能。

**12/23 20:46 補充實測：** [URDF per-link LOD 候選技術與 public-model HTTP](https://github.com/CurrentTi1024/secure-3d-render/blob/feat/workshop-native-link-lod-20261223/docs/native-link-lod-candidate.md)：不改原始 link mesh/FK/碰撞/量測，源解碼先加載，只有 derivative cache 冷；六實例 exact 2.541s、proxy 2.041s、warm joint 1.123s，非 P95 或 cold boot。GLB 最新 [dense candidate](https://github.com/CurrentTi1024/secure-3d-render/blob/feat/workshop-glb-dense-cloud-20261223/docs/glb-dense-candidate-20261223.md)；兩種近十萬面帶貼圖模型原始 SHA／材質／貼圖與派生 digest 驗證，server-only 100k，不改 API/FE 10k 正式限制。最新 [跨三倉驗收 JSON](https://github.com/CurrentTi1024/secure-3d-render-api/blob/feat/workshop-glb-surface-cut-v23/docs/v2.3/surface-cut-cross-review-verification-20261223.json)：真114/114回歸、兩輪fixture清理、瀏覽器17 POST無模型下載，原獨立分支已正常快轉。

**21:30 Admin 權限修正：** [API實際驗收](https://github.com/CurrentTi1024/secure-3d-render-api/blob/main/docs/v2.3/admin-target-policy-review-20261223.md) 與 [FE實際驗收](https://github.com/CurrentTi1024/secure-3d-render-frontend/blob/main/docs/workshop-v23-frontend.md)：59項真隔離 PG/MinIO/Render 全過、40項 unit/build/6組Chromium；真35 POST跨隊生成、編輯、原 actor NT/目標隊伍、1000×700 PNG、禁止代報、普通member/judge不提權。兩倉 main已推；CI成功，不等同公司官方身份驗收。研究GLB/URDF分支未合併main，須後續對齊已修正的主線權限。

本機冷測恢復證據：[可重現脫敏統計 JSON](https://github.com/CurrentTi1024/secure-3d-render/blob/feat/workshop-v23-long-soak/docs/performance/v23-cold30-recovered-partial.json)、[方法、CPU/記憶體、逐段統計與清理](https://github.com/CurrentTi1024/secure-3d-render/blob/feat/workshop-v23-long-soak/docs/v23-long-soak.md)。1 RPS 達 98.17% 成功而非全成功；2 RPS 部分為 76.22%，不能代表整段。最大 cgroup 峰值 1457.48MiB/2048MiB（71.2%）；不據此認定記憶體是瓶頸。受控 503 顯示服務 admission/冷請求的排程與延遲仍需優化。先保守以冷 0.5 RPS 為已實測無拒絕邊界、暖 1 RPS 為短測觀察值，不承諾正式 SLA。

**完整 30min warm 測量（21:19 UTC+8）：** [脫敏 JSON](https://github.com/CurrentTi1024/secure-3d-render/blob/feat/workshop-v23-long-soak/docs/performance/v23-warm30-local.json) · [方法與失敗 gate](https://github.com/CurrentTi1024/secure-3d-render/blob/feat/workshop-v23-long-soak/docs/v23-long-soak.md)。完整 3 段共 1,982/2,100 成功（94.38%）、114 受控503、4 業務422、0 timeout/OOM/restart。1RPS99.5%而非全成功；2RPS90.42%。最高 cgroup 1458.27MiB/2048MiB（71.2%）。最後 cache audit 未通過，資源清理成功。**不將 422 視為合理過載或把 503 當作成功。**

**22:43 第三輪入口診斷（非正式容量測試）：** [脫敏 JSON](https://github.com/CurrentTi1024/secure-3d-render/blob/feat/workshop-v23-long-soak/docs/performance/v23-warm30-ingress-diagnostic-local.json) · [證據提交 c3e03d6](https://github.com/CurrentTi1024/secure-3d-render/tree/c3e03d6cac9a3f7a8b6f2caeb0d0d5ef12f06ccc)。相同長度但原始 HTTP body 摘要不同，完整性保護在解析前正確返回503且中止診斷；不是 URDF 解碼或降面本身的首發錯誤。已有 870 次正常 body/2,320 files/870 proxy traces，12/12 cache 審計成功。需用合成 echo 隔離 Windows→Docker published loopback、container direct 與 server 收包/ASGI 邊界，不可推論為特定硬體或網路故障。API 傳輸逐檔 SHA-256/size 與 Render 前置拒絕已經真實聯測 75/75、Linux 151/151、HTTP 16/16；有界安全重試尚在獨立驗證。第三輪沒有跑至 2 RPS，不能當作完整容量驗收。

**22:48 純傳輸復現與 22:52 安全恢復驗收：** [真實 echo 證據](https://github.com/CurrentTi1024/secure-3d-render/blob/feat/workshop-render-transport-probe-20261223/docs/v23-transport-echo-20261223.md) 75 offered / 74 success；第73次 sender SHA、header SHA 正確、Linux raw socket h11 解析前與 ASGI 均同一 4KiB 區塊6269不符。沒有模型、ZIP、VTK 或 MinIO，確認該次錯誤在 Windows→Docker 接收邊界內，尚不確定 OS、網路或硬體元件；23:10 Linux sibling direct 同類錯誤復現，Windows發布橋不是必要條件。[真實安全重試102/102](https://github.com/CurrentTi1024/secure-3d-render-api/blob/main/docs/v2.3/render-integrity-retry-verification-20261223.md)：注入首筆資料損壞→明確 precompute 503→一秒後同 bytes 重試真 PNG；持續損壞最多兩次，普通忙碌與時間不足不重試，無 PG/MinIO 原始資料變動。私有標記不暴露到瀏覽器。API 和 Render main 已推、CI全綠。此為韌性防護，不是宣稱底層傳輸故障已修復。

**23:03 最新獨立功能驗收：** [URDF公開模型報告](https://github.com/CurrentTi1024/secure-3d-render/blob/feat/workshop-native-link-lod-20261223/docs/performance/native-link-lod-public-ingress-aligned.json) 161/161 Linux；[GLB三倉與獨立PG actor驗收](https://github.com/CurrentTi1024/secure-3d-render-api/blob/feat/workshop-glb-surface-cut-v23/docs/v2.3/surface-cut-admin-cross-stack-verification-20261223.md) 171/171真服務、真 browser 29 POST、另1/1持久審計、FE45/8。所有獨立分支已發布並預設關閉，無 main merge。Linux sibling→private DNS 四 Pod 暖測已啟動並於23:10 觸發保護停測；原大模型/PNG未跨Windows發布端口、沒有重試，完整性保護仍有效。正式 K8s/SLA 尚未驗。

**23:10 Linux 容器間直連反證：** [脫敏實測 JSON](https://github.com/CurrentTi1024/secure-3d-render/blob/feat/workshop-v23-long-soak/docs/performance/v23-warm30-linux-direct-local.json)、[專屬提交5dd3c1b](https://github.com/CurrentTi1024/secure-3d-render/tree/5dd3c1b1f8564cc3016f71d55d86514a591d5caf)。同一台 Windows/Docker 宿主機內，獨立 Linux sender 經私有 Docker DNS 直連四 Render Pod；模型/PNG 完全不經 Windows published port。0.5 RPS 第166筆，31,444,685 bytes 長度一致、原始 ASGI body SHA 不符而被拒絕（HTTP503），其餘含預暖177 body/472 parts 成功；cache12/12嚴格審計，無額外物件。1/2 RPS 未開始，沒有 OOM、重啟、超時或掉單；Render峰值930.164MiB，sender獨立119.67MiB。證明 Windows 發布端口不是必要條件；不可歸因硬體、OS、Docker或ASGI特定元件。下一步同容器 localhost、Linux sibling bridge 及獨立 Linux 純合成對照，正式公司Linux/K8s仍需驗證；已發布的資料完整性防護與單次有界重試仍有效。

**23:19 獨立純傳輸控制結論（不等同 Render 容量）：** 同一 Linux Docker container，network-none，獨立 client/server 走 localhost 原生 stdlib TCP HTTP；40次中39次正確，失敗序列 sender SHA256/BLAKE2b/CRC32/逐 byte均正確，receiver 同長度31,444,666 bytes 四者不符，首個 4KiB block6913。非網路對照同環境 true copy100/100、child anonymous pipe100/100，全檢查相同。[本機對照證據](https://github.com/CurrentTi1024/secure-3d-render/tree/4ddd62f9a1e4e2faca3c5a0fa23baa393a9eef6e)。獨立 Linux6.18.64 AMD EPYC9V74、9可見CPU、約9.7GiB RAM、Python3.12.16，純生成31,444,685 bytes、raw HTTP300/300和Uvicorn/h11 ASGI300/300，均2RPS、SHA及逐字節全符；P95 raw87.8ms、ASGI100.0ms。[獨立雲端合成對照](https://github.com/CurrentTi1024/secure-3d-render/blob/a4b81f16cc07bc5b7ff93460129f2bc987d0c5f7/docs/performance/cloud-loopback-synthetic-control.md)。該雲端沒有 Docker/podman/cgroup控制，未跑Render或模型資料。已證明 Windows轉發、跨container bridge、h11、ASGI、ZIP/VTK均非重現所必要；不能推定特定Linux/WSL/Docker或硬體故障。本機環境不宜用於核定容量；程式完整性保護與安全重試真102/102通過。已保留五份容量/診斷聚合與獨立純傳輸實驗，未改本機系統設定、未部署PROD。

## 剩餘工作優先順序

1. 兩輪完整暖測 / 第三輪入口診斷 / 純 echo 已保存；確定原始接收資料不一致，且 Linux sibling 直連仍可復現，元件原因待查。已發布安全單次重試；第四輪保護停測、嚴格 audit12/12、完整清理，繼續純合成隔離與獨立Linux控制，暫不核定容量、不盲跑4h。
2. 最新 GLB、URDF 獨立真實跨棧/公開模型驗收完成，功能仍預設關閉不合 main；正式上線需真實生成 corpus、任意實體挖空、正式隔離/容量，官方 SSO/registration 待外部。API 路徑 `/api/v1/{feature}/{function}` 不遷移。
3. 公司需提供：官網 SSO/roster、兩個真實 AI POST endpoint/契約、非生產 PG/MinIO/K8s、registry/CA/IAM、舊資料盤點與報名 sandbox。密鑰安全配置，不在聊天或公開 repo 中傳送。
4. 目標叢集實測：冷熱 0.5/1/2 RPS、4 RPS 過載限流、30min 峰值、4h 長穩、故障恢復及監控；完成後更新性能文件及 PPT，通過 official gates 才部署 PROD。
5. 碰撞與干涉依既定需求延期，非本次正式交付的必要條件。

**禁止將合成供應端、短時間壓測、公開模型授權、原型或本機鏡像當成正式可上線證據。**
