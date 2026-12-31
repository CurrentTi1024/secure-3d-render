# V2.4 正式放行 · 尚待外部驗收

本機整合及對應 main CI 已通過；[現行交付進度](progress.md)；跨倉完整放行門檻與 endpoint 由 [API V2.4](https://github.com/CurrentTi1024/secure-3d-render-api/tree/main/docs/v2.4) 維護。本頁只列仍需正式環境確認的事項。

| 優先 | Gate | 完成標準 |
|---|---|---|
| P0 | 真實生成 service + ingress/SSO | 公司 provider callback_v24／Text Prompt Check、長請求、同 id 重送/晚回調/失聯/重啟、權威執行額度、七 PNG、真實 SSO roster/跨隊/離隊/管理員撤權與報名入口，PG migration、MinIO 私有 policy、回退與故障演練；不拿測試替身當正式驗收 |
| P0 | 目標 CPU/K8s | 4 replica 各 request/limit 1 CPU，memory limit2GiB、request1.5–2GiB；以實際 Fab GLB + 真實廠商 URDF，冷暖多隊混合從低於0.5 RPS 起驗零拒絕、1 RPS及更高受控過載；量 p95/p99、busy、CPU 核秒/throttling、RSS/OOM、Pod 失效及恢復。30min 尖峰+4h soak，依實測調資源，不先提三角面限制 |
| P0 | Fab 48 場景候選（本 feature） | 48/49 實例、rigs、parts、descriptor 量驗收；API effective capacity 與公開/私有契約一致、Frontend 非硬編；逐 Pod 版本一致後才廣告 48；真實 PG/MinIO/Render、保存重開、cut/精確 pick/measure/export、代理故障與舊版本回退；維持現有原始/顯示資源限制。main 不因私有單 worker 成功而自動改為 48。 |
| P0 | 供應鏈及私網 | 固定核准 base digest、transitive lock/hash、漏洞/映像掃描；以 least privilege 啟動，驗證 health watchdog 與 network policy。真實來源逐包確認授權、分類、尺寸與關節；只有實際管理員審查發布 |
| P0 | GLB 裁切開關 | 預設 off；獨立隔離身份、無 PG/MinIO/SSO 素材憑證、readonly、網路 deny、seccomp/AppArmor、實際 Fab corpus、resource limits 與端到端驗證完成才允許啟用；不降低 safety gate 作 demo |
| P1 | 效能優化 | 現行 2 GiB/Pod 不帶來 CPU 加速。驗證受控 scoped cross-Pod derivative cache/預熱及 真實模型品質與冷成本，必要時申請 CPU 或擴 replica；native per-link LOD 未上線 |
| 完成後 | 正式發布 | 公司核准分支及 CI，固定三倉版本、候選映像與回退方案，維護狀態及證據。禁止宣稱本機或 Git 推送即生產上線 |

實測及 RPS 計算見 [2GiB 容量報告](verification/render-2g-capacity-20261224.md)。碰撞、實體挖空和實機控制另立議題，不混入基本復賽。
