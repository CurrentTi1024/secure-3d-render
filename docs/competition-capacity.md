# V2.4 · 75 組復賽容量規劃

75 組、每組最多兩名主要建模者與其他輔助人員，不等於所有人同時出圖。以實際有效使用者操作（非 mousemove、非任務輪詢、非既有 PNG 讀取）估算：
```text
R_offered = 75 × active_team_fraction × editors_per_active_team × effective_commit_rate
R_CPU = allocated_cores × target_utilization / measured_core_seconds_per_success
```
每 3s 一次有效 commit、2% 同時活躍，期望 0.5 RPS；5% 為 1.25 RPS。四個真配給 CPU、60% 使用率與 mixed 4.89–5.46 core-s/success 對應 0.44–0.49 RPS，不是通過的零拒絕 SLA。100m request 每 Pod 只保證調度權重下約0.4 core 合計，不是 4 專屬核；不建議當作 current capacity 配置。優先申請每個 request/limit 1 CPU、2GiB memory limit，1.5–2GiB request。以目標叢集逐步驗收，維持 current exact/display face limits。詳細實際方法、原始逐請求證據、CPU/RSS、混合資料與比較見 [最新 Linux 2GiB 實測](verification/render-2g-capacity-20261224.md)。

[現行實作設計](design.md) 和 [放行門檻](release-todo.md) 定義限制與實測條件。本頁不另外聲明歷史上限或規劃假設為現行 SLA。
