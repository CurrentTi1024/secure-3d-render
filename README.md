# Secure 3D Render · Robotic Workshop V2.4

私有同步算圖服務：FastAPI、Trimesh/NumPy、VTK、Mesa OSMesa/llvmpipe（CPU）。
Render 接受 API 伺服器授權的模型與操作，回傳 PNG 或私有處理結果；
瀏覽器不取得可重建模型的 GLB/URDF、Render API key 或私有儲存 URL。

## 文件索引

| 文件 | 內容 |
| --- | --- |
| [業務需求](docs/requirements.md) · [技術設計](docs/design.md) · [技術鏈路](docs/technical-pipeline.md) | CPU 算圖、編輯／組裝、相機與資產安全 |
| [URDF 與 Mesh 範例](docs/urdf-worked-example.md) · [URDF 封裝](docs/urdf-archives.md) | URDF 連杆、材質與依賴檔 |
| [GLB 表面裁切](docs/surface-cut.md) · [表面棱柱裁切](docs/surface-prism-v2.md) | 功能邊界與驗收（功能預設關閉） |
| [容量與面數預算](docs/capacity.md) · [CPU/RSS 實測](docs/verification/render-2g-capacity-20261224.md) · [動態面數實測](docs/verification/vertex-budget-sweep-20261224.md) | 配置、效能與邊界 |
| [決策](docs/decisions.md) · [交付狀態](docs/progress.md) · [放行門檻](docs/release-todo.md) | 維護與交付 |
| [末端安裝產品評審](docs/verification/mount-design-review-20270101.md) | 需求、功能、UI/UX 三階段及複合驗收 |
| [驗收證據](docs/verification.md) · [12/29 抗鋸齒測量](docs/verification/render-aa-20261229.json) · [壓測工具](benchmarks/README.md) | 可重現測試與測量 |
| [官網整合指南](docs/workshop-website-integration.md) · [開發協作規範](AGENTS.md) | 部署與協作 |

**跨倉來源（唯一權威）：** [V2.4 API／PG／ERD／8 AP 架構](https://github.com/CurrentTi1024/secure-3d-render-api/tree/main/docs/v2.4) · [Frontend](https://github.com/CurrentTi1024/secure-3d-render-frontend)。

營運建議起點為 4 個 Render replica，各 request/limit 1 CPU、2GiB memory limit（request 至少 1.5GiB，優先 2GiB）、單 native admission；須在目標叢集規模驗證。實測四隊混合 URDF/百萬面 GLB 的 0.5 RPS 已見 busy，不承諾零拒絕 SLA。顯示降面依場景，精準量測保持原始幾何。

## 開發與測試

```powershell
python -m venv .venv
$py = (Resolve-Path .venv\Scripts\python.exe).Path
& $py -m pip install -r requirements-prod.txt
& $py -m pip install pytest==9.2.0 httpx==0.29.0 ruff==0.17.8
$env:PYTHONPATH = "$PWD/src"
& .\benchmarks\device.ps1 cpu
& $py -m ruff check src tests
& $py -m pytest -q -rs -p no:cacheprovider
```

Windows 的 CPU 模式需要 .local/mesa 內受信任的 osmesa.dll、zlib.dll、zstd.dll；Linux 透過 libOSMesa。CPU 模式必須真實回報 llvmpipe；GPU 模式需實際 GPU OpenGL driver，不能從環境變數或顯卡存在推定。GPU 效能未完成正式驗收。
歷史可重現 benchmark 與 JSON 有日期/原始版本標識，僅為測量證據，非舊版產品實作；以 [最新容量實測](docs/verification/render-2g-capacity-20261224.md) 重跑現行壓測。

## 私有 CPU 容器

```powershell
docker build -t workshop-render:v2.4-local .
# 開發環境（僅隔離本機）：WORKSHOP_ENV=development、WORKSHOP_INTERNAL_API_KEY=test-internal。
# 正式環境：WORKSHOP_ENV=production，WORKSHOP_INTERNAL_API_KEY 由 Vault/K8s Secret 注入，與 API 一致。
```

Dockerfile：Python 3.12 Bookworm slim、Mesa OSMesa/llvmpipe、釘定直接依賴、單 native context、OpenBLAS/OMP/VTK 單執行緒、non-root UID/GID 10001。禁止將 secret 打包；正式環境 LOCAL_DEMO 不啟用，GET `/health/live`（程序 liveness）與 `/health/ready`（native readiness）皆為私有探針，舊 `/health` 仍是 readiness 相容入口，業務請求 POST /api/render/v1/{action}。部署需核准 base digest、transitive lock/hash 與供應鏈掃描、目標 CPU/RSS 資源、private network policy、正式 SSO/生成服務聯調。參考 [部署設計](docs/design.md) 與放行門檻。


### 整站 Docker Compose（V2.4）

統一編排位於 API 倉庫；使用三倉最新已驗證的 main，或共同約定的同日 fix 分支。不要分別開放 Render port 或將 private X-API-Key 放入前端。Compose 中 Render 監聽容器 `0.0.0.0:8921`，僅由 API 透過 Docker DNS `RENDER_URL=http://render:8921` 存取；正式公司 TLS 與 NetworkPolicy 依實際部署設定。唯一 LAN 公開入口為同源 Web gateway，IP/hostname 在編排環境指定，而非寫死在程式中。

Render 不連 PG、MinIO 主資產桶與生成服務，不需要隨內外網資料庫切換而重配。私有 `WORKSHOP_INTERNAL_API_KEY` 與 API 一致，API 以單一 `X-API-Key` header 呼叫。正式須 32–512 個 URL-safe ASCII（A–Z/a–z/0–9/_/-），拒絕缺少、錯誤或重複 header，不再使用 Bearer；預設 production，只有明確 development 才接受 test-internal（Render 不取得公開瀏覽器金鑰）；`RENDER_REQUIRE_ASSET_INTEGRITY=1`；`WORKER_MAX_INFLIGHT=1`、1 CPU/2GiB，不發布 8921。read-only root + 有界 `/tmp`、`stop_grace_period` 至少 30 秒；只有 container 內 GET `/health/ready` 探針使用 loopback，與 Web 分享連結無關。Compose restart policy 僅重啟退出程序，單純 unhealthy 仍由營運監控處理，正式生產須由 orchestrator 管理 liveness。

目錄：src/workshop_render/ 為正式後端，geometry/ 負責 GLB、URDF 與場景，renderer.py 算圖，runtime.py/scheduling.py 管理 native 資源；tests/ 為回歸，[benchmarks/](benchmarks/README.md) 為離線工具與可重現測量。舊版 UI 測量工具只供歷史驗證，不當作正式 API 合約。前端整合驗收由現行 Frontend/API 各自的入口測試負責。

**變更一律從最新遠端 main 開獨立分支，完成證據及 review 後推送該分支，經明確授權且 CI 通過才合併 main；不要直接推 main。** 見 [AGENTS.md](AGENTS.md)。
