# 將 Robotic Workshop 3D 工作台接入官網

以**同網域、獨立子路徑**部署。官網 React 17 不需升級或共用 React 18 runtime。不要把本機的 `127.0.0.1:52946` 當上線網址。

1. **建置工作台。** 在 Frontend 執行 `npm ci`，以 `WORKSHOP_BASE_PATH=/robotic-workshop/` 執行 `npm run build`，把整份 `dist/` 一起發布到此路徑，不混用前後版本的 HTML 與靜態資源。
2. **在官網放普通頁面連結。** 工作台用 `/robotic-workshop/`，型號庫用 `/robotic-workshop/library`，Text to CAD 用 `/robotic-workshop/generate/text`。這些網址應能直達、重整、前進／後退，不需 iframe 或複用官網元件。
3. **分流 HTML 與 API。** 前端路徑給相應 HTML 殼層；未找到的前端頁保留 404，缺少 JS／PNG 或 API 端點也必須各自回錯，不改成 HTML。現有前端固定呼叫同源 `/api/…`，不會加上工作台前綴。官網已使用 `/api` 時，應按端點明確分流；有同名端點先協調新增命名空間或獨立子網域，不直接覆蓋。
4. **接真實官網身分。** 官網驗證 session；受信閘道丟棄瀏覽器送入的身份／權限標頭，再由伺服器為私有 API 注入 `X-Gateway-Token`、`X-Workshop-Project`、`X-Workshop-Role`。只有真正有權上架的 editor 才由閘道注入 `X-Workshop-Library-Admin: 1`。API 仍逐端點查專案與權限，Scene／PostgreSQL／MinIO 保持私有。
5. **接回複賽報名。** 用 `meta[name=workshop-registration-url]` 設定官網的同源報名路徑。工作台把參賽者確認的組裝 ID 和版本帶回官網，不直接報名；官網須按登入專案核對資料和版本，再由參賽者確認送件。

```mermaid
flowchart LR
    Entry["官網：複賽／Robot Library 入口"] --> UI["同網域 /robotic-workshop/"]
    UI -->|同源 /api| GW["官網登入與權限閘道"]
    GW --> API["Workshop API"]
    API --> PG["私有 PostgreSQL／MinIO"]
    API --> Render["私有 Scene Worker"]
    Render -->|PNG| API
    API -->|受控影像與目錄資料| UI
    UI -->|組裝 ID＋版本，不送件| Signup["官網報名頁"]
```

## 官網測試站驗收

- 用正式預計的子路徑打開型號庫、Text to CAD、已保存的組裝；驗證重整、返回、靜態 404、API 404 與非 HTML 錯誤。
- 分別以普通隊員、庫管理員、評委及另一團隊登入：只有庫管理員看到並能使用上傳／參考連結維護；跨專案不能讀取私有模型。
- 確認同源上傳進私有桶、瀏覽器只收模型圖片，外部原廠頁不嵌入、不代理。用測試報名驗證回跳及版本衝突，不送正式件。
