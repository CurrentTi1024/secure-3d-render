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
