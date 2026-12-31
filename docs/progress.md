# V2.4 開發進度

目前三倉已整合至 main，對應 2026-12-24 本機與遠端驗收。維護最新程式與規格，不保留舊版待辦重複計數。歷史證據可追溯至 [驗證索引](verification.md) 或 Git commit。

| 倉庫 | 已發布 main 基線 | 驗收 |
|---|---|---|
| API | 5c4644e | GitHub CI 51476070561 成功；實際本機 PG16/MinIO+Render 290/290；Prompt Check 與 callback 仍需正式 provider/SSO |
| Render | 4370415 | GitHub CI 51475198432 成功；Windows 259/259、Linux CPU 私有 API/surface-cut 真實測量，原生 8 個廠商 fixture |
| Frontend | 31570cc | GitHub CI 51477988417 成功；54 unit、12 Chromium suites、18-step demo、本機實際 API 入口 |
| 跨倉 | API V2.4 docs | 7 AP、PG/ERD、Image2CAD、Text2CAD（Prompt Check）、Render、Platform API 皆已整理；正式生成服務、官網與公司叢集未驗收 |

來源：[API V2.4 與最終端到端證據](https://github.com/CurrentTi1024/secure-3d-render-api/tree/main/docs/v2.4)、[Render 整合驗收](verification/v24-integrated-render-20261224.md)、[容量 2GiB](verification/render-2g-capacity-20261224.md)、[裁切合約](surface-cut.md)。GLB 表面裁切預設關閉；solid cavity 研究沒有 production route。未完成事項只維護在 [release-todo.md](release-todo.md)。

後續 feature/fix：從最新 origin/main 開獨立分支、登記 scope/owner、更新對應有效契約/驗收及真實未測項、推送分支由公司端合併。不能把候選分支當作主線完成。

## 整站編排候選（2026-12-24）

Render `feat/workshop-v24-compose` 以已驗收清理分支 48898f5 為基準；API、Frontend 同名分支協作。現行 V2.4 API 契約保持不變，整站 Compose 唯一公開 Web 入口。Render 提供既有私有接口，限制容器執行緒並停用信任 proxy headers。完成本機 259/259 CPU 回歸；Linux 端到端由 API/Compose 驗收入口統一記錄，不宣稱正式生成服務或公司環境完成。

## 2026-12-25：GLB 視覺裁切（獨立 feat/workshop-glb-cut-tools）

Runtime d0718e3：Render 310/310 本機回歸；1CPU/2GiB 真實私有 HTTP 12/12（六視角及 50萬／100萬面），無 OOM；跨倉 API 407/407，會員真實 Web 36 POST 完成四形狀、儲存及重開七視角。文件與 [資源驗收](surface-prism-v2.md) 齊全；功能分支待公司正式整合，未合併 main。已清理隔離 QA 容器。

## 2026-12-25：公司聯調 Robot Library 預覽品質

fix/workshop-company-regressions：私有七向 catalogQuality 抗鋸齒與 768×540 圖；24 個真實本機供應商 ZIP 全通過。未推 main，詳細 [驗證](verification/catalog-seven-view-quality-20261225.md)。公司異常 URDF 原始檔待提供。

## 2026-12-26：私有服務 API Key

fix/workshop-company-regressions：Render 單一 X-API-Key（WORKSHOP_INTERNAL_API_KEY、WORKSHOP_ENV）取代私有 Bearer；開發明確 development 可用 test-internal，正式強金鑰由 Vault/K8s Secret 注入。跨倉 API client、Gateway 與上游驗證須同步切換。Linux CPU Render 完整回歸 346/346、Ruff 通過。獨立真實 Docker HTTP 正式/開發兩模式驗證完成，正式現場 Vault/K8s 不在本次本機測試。


## 2026-12-26，公司聯調 Render 發布審核

fix/workshop-company-regressions runtime b3cce78，Windows 原生 Render 完整 347/347（含 7z、MinIO client config，無 skip）；實際 24 個 ZIP／168 張七視角逐張驗證透明抗鋸齒及原始面數不變。DAE diffuse 顏色修正已推修正分支，未合併 main。功能／證據／限制見[發布審核](verification/render-company-release-audit-20261226.md)。

## 2026-12-27：AP API 前綴統一（候選分支）

Render `feat/workbench-20261227-ap-prefix-rbac` 自 main `132a921` 建立。所有私有業務 POST 統一為 `/api/render/v1/{action}`，舊 `/api/v1/render/{action}` 無 alias，回 404；egress、HTTP action 紀錄、回歸、實際 CI smoke 及 benchmark client 同步更新。GET /health 為私有基礎設施探針例外，不開放公開代理；X-API-Key、來源 integrity、feature gate、原生資源保護及幾何處理未變。API/Frontend 由同名候選分支協作；新舊 API / Render 不可混合部署。正式跨倉契約以 [API 同名候選分支](https://github.com/CurrentTi1024/secure-3d-render-api/tree/feat/workbench-20261227-ap-prefix-rbac/docs/v2.4) 為準。驗收見 [驗證](verification.md)。

## 2026-12-28：公司聯調 GLB 匯入相容性修正（候選分支）

在隔離 Linux 以合成 GLB 與 URDF+GLB+STL 重現：已支援的 static binary GLB 因可選 KHR_materials_specular 一律被拒絕，修正為允許已知、僅限材質的非必需 extension，VTK 渲染核心 fallback；保留原始檔、貼圖／幾何預算及安全限制，不開放 required／未知／幾何壓縮／外部 URI。回傳安全且可操作的原因。精確公司 GLB 及 UR5.zip 未提供，實際檔案仍須交叉驗證。詳見 [驗證](verification.md)。

### 2026-12-28 · 互動畫布尺寸同步（fix/workbench-20261228）

三倉共同：Render 私有 `frame` 接收 viewport，native PNG、projection/pick/measure 使用同一尺寸；Workbench API 驗證並轉傳；FE 以 ResizeObserver 取得實際畫布，非圖片反向決定布局。已在隔離雲端工作區提交候選，等待跨倉整合驗收及枝上推送；未碰公司開發機、不改 AI provider 介面。

- 2026-12-28 / fix/workbench-20261228：GLB 靜態相容 adapter、Docker 固定版本依賴與回歸。公司失敗原檔未取得；未知 required codec 尚未驗證；外部 Image2CAD/Text2CAD 契約不變。


## 2026-12-29 · fix/workbench-20261229（Render）

修正靜態 GLB preview/exact save 解碼分流、FB_ngon/BasisU、core 材質 CPU 呈現、原始作者 metadata 保存與 UV/TANGENT core 衍生、ISO-first、URDF 全部 active surface 驗證及 collision mesh-only 近似 fallback。完整測試 379/379；21/21 真實 GLB 七視角、10/10 URDF 逐連桿。詳 [驗證](verification.md)。本分支與同日 API/Frontend 協作；正式公司 GLB/URDF 原檔、release Docker CI 與 cgroup 環境仍待確認；不直接合併 main，不做部署。

- 2026-12-29 `fix/workbench-20261229`：Render 共用 CPU raster 邊緣 AA 改善；editor 高頻最後一幀以 native 為主、符合原 700k raster／30 萬面及精確比例時 1.25×，單 owner 重用 layer、catalog 中小模型 2.5×／密集維持 2×，Canvas2D 動畫圖層、viewport/pick/measure 與 API 契約不變。真實三款廠商前後對照及資源數據見 verification；待有限 2GiB/1CPU 及公司素材驗收。

- 2026-12-29 最終 production review：修正 sustained native stall 無法被既有 K8s liveness 自動回收的缺口。正常工作/啟動/drain 不受影響；待遠端 CI。

## 2026-12-30 · 限制風險／收益整改（fix/workbench-20261230 候選）

Render 工作流依 [十輪決議與 R01–R23](verification/restriction-review-20261230.md) 完成：安全非引用附件（含 nested archives 之 opaque bytes）不因副檔名拒絕；非零 negative mesh scale 正確 mirror/winding；native link/joint identifier 對齊既有 API catalog 255；compose table 預算由原 4096 與 import 8192 不一致改為共同 8192。無新增 Render action、provider Verify 不重畫亦不新增強制 native 依賴；API/Frontend 同版協作。未自行提高 native memory/幾何/texture 上限。正式公司檔案與有限 cgroup 壓測仍屬發布驗收，非本次局部測試結果。

## 2026-12-31：Fab 48 實例 Render 候選（未合併 main）

本 feature 將 Render 場景實例、rigs、multipart 獨立來源與 persistent LOD descriptor count 統一為 48；49 明確拒絕，原始幾何、bytes、vertex/visual/texture、cache、concurrency 限制全部不變。隔離原生及真實私有 ASGI 已驗證 48 獨立 GLB 與 KUKA 混合近 100 萬顯示面，以及 busy/error recovery、持久 LOD 不得繞過原始場景限制。見[候選證據及放行門檻](verification/fab-capacity-48-candidate-20261231.md)。API/Frontend 有效容量、私有契約、真實 MinIO/PG、三倉 CI、目標 K8s 多 Pod／公司素材驗收仍需協同；不是正式上線。

## 2027-01-01：場景品質優先的更新（取代 48 候選）
本版有效上限24，保留資產、持久 LOD、來源去重與權限；48 歷史測試結論不作正式放行。初次 editor frame 使用對應 viewport aspect 的投影包圍盒 fit，留 12% 邊距；顯式 center/span、canonical cut、固定七視圖相機不變。輕場景≤300k 可 1.5×（≤1.6M 採樣像素），中場景≤600k 可 1.25×（≤1.1M），其他 native。顯式 `detailPreview:true` 僅不選中且無 points 的 display-only frame 允許≤1.8M 輸出像素，單張 PNG；輕／中場景額外採樣仍受2.8M總採樣上限。普通編輯 viewport ≤700k 不變，不增加拖曳請求。見 [同源場景畫質／負載測試](verification/fab-quality-20270101.md)。

## 2027-01-01：末端工具安裝（沿用 feature/fab-environment-lod-20261231）

完成 Render 選中實例的世界位姿資料與 API 推薦法蘭及前端 inline 預覽設計；本次不新建或刪除分支、不修改 AI provider、PG schema 或原始幾何。Render 完整 regression 428/428 通過；三倉聯調、最終 UI 截圖及使用者確認須在發布前完成。前置 [三階段評審](verification/mount-design-review-20270101.md)。
