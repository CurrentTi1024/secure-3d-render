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

## 2026-12-25：GLB 實體挖孔（獨立研究，未啟用）

[研究報告](solid-prism-research-20261225.md)：Windows 合成封閉網格 29 例成功、18 例可控拒絕；研究測試 23/23，未進入正式 runtime/API。5,120 面單例 4.953s 已接近 sweep 上限；建議初始只開放 2,000 面以內單一封閉殼體且通過結構/材質檢查。尚未量測 Linux cgroup RSS、正式模型適用率或真實產品流程。
