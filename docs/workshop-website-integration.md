# 將 Robotic Workshop 3D 工作台接入官網

以**同網域、獨立子路徑**部署。官網 React 17 不需升級或共用 React 18 runtime。不要把本機的 `127.0.0.1:52946` 當上線網址。

1. **建置工作台。** 在 Frontend 執行 `npm ci`，以 `WORKSHOP_BASE_PATH=/robotic-workshop/` 執行 `npm run build`，把整份 `dist/` 一起發布到此路徑，不混用前後版本的 HTML 與靜態資源。
2. **在官網放普通頁面連結。** 工作台用 `/robotic-workshop/`，型號庫用 `/robotic-workshop/library`，Text to CAD 用 `/robotic-workshop/generate/text`。這些網址應能直達、重整、前進／後退，不需 iframe 或複用官網元件。
3. **分流 HTML 與 API。** 前端路徑給相應 HTML 殼層；未找到的前端頁保留 404，缺少 JS／PNG 或 API 端點也必須各自回錯，不改成 HTML。現有前端固定呼叫同源 `/api/…`，不會加上工作台前綴。官網已使用 `/api` 時，應按端點明確分流；有同名端點先協調新增命名空間或獨立子網域，不直接覆蓋。
4. **接真實官網身分。** 依 [Platform API V2.4](https://github.com/CurrentTi1024/secure-3d-render-api/blob/main/docs/v2.4/Workshop_Platform_API_v2.4.md) 由官方 Token（Authorization: Bearer）及 optional X-Workspace-Id canonical UUID 請求，Backend 官方 resolver 驗證 claims，與 PG active roster 相交。明確跨隊請求由真 Admin 授權；不得信任 browser 自報角色或注入 header。Ingress 按公開 V2.4 路由白名單分流，絕不暴露 Render、PG/MinIO、生成 provider B/D 或 private probe。
5. **接回複賽報名。** 用 `meta[name=workshop-registration-url]` 設定官網的同源報名路徑。工作台把參賽者確認的組裝 ID 和版本帶回官網，不直接報名；官網須按登入隊伍核對資料和版本，再由參賽者確認送件。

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
- 分別以普通隊員、庫管理員、評委及另一團隊登入：只有庫管理員看到並能使用上傳／參考連結維護；普通隊員不可跨隊讀取私有模型；Admin 依真實授權明確指定目標 workspace。
- 確認同源上傳進私有桶、瀏覽器只收模型圖片，外部原廠頁不嵌入、不代理。用測試報名驗證回跳及版本衝突，不送正式件。

## 要保留官網 Layout：同源 iframe

若產品要求保留複賽官網既有頁首和側欄，讓官網路由（例如 `/competition/3d`）渲染自己的 Layout，在內容區以全寬、填滿剩餘高度的 iframe 載入 `/robotic-workshop/library`。外框不能把內容固定成矮頁面；3D 編輯器的滑鼠、滾輪、鍵盤焦點、對話框、離開未儲存與同源報名回跳，都要在實際官網殼層走查。內頁自有瀏覽歷史；若要求分享官網網址時同時定位內頁，另建只接受已知同源工作台路徑的同步協定，驗證來源視窗與 origin，訊息不傳 cookie、token 或個資。

只在工作台路由允許官網嵌入，確認工作台 `Content-Security-Policy` 的 `frame-ancestors`、官網的 `frame-src`，以及既有 `X-Frame-Options` 是否容許同源。不要為了 iframe 關掉全站的嵌入防護，也不要放寬信任標頭。不同域名的部署需要另外驗證 Cookie 和 SSO；本指南優先同源。若公司禁止 iframe，才評估獨立 mount/unmount 的微前端，需要處理 CSS 隔離、彈窗 portal、路由交接、相依版本與卸載，不是直接搬 React 18 元件到 React 17。此案公司 Layout 尚未實測。
