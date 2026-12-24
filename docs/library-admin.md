# Robot Library 管理員匯入 · V2.4

Robot Library 上傳由 Workshop API 直接驗證官方身分，使用者只得到模型可用資訊及 PNG。素材及私有 GLB/URDF 來源寫入 MinIO；目錄在 PostgreSQL。請使用 [Workshop Platform API V2.4](https://github.com/CurrentTi1024/secure-3d-render-api/blob/main/docs/v2.4/Workshop_Platform_API_v2.4.md) 區段 3.1、3.2–3.4、3.7–3.9、3.13–3.15 的唯一 schema；不在 Render repo 另複製表單欄位與授權合約。

```mermaid
sequenceDiagram
  actor Admin as 管理員
  participant Web as Robot Library
  participant API as Workshop API
  participant ID as 官網 SSO／roster
  participant R as 私有 Render
  participant Store as 私有 MinIO／PG
  Admin->>Web: 搜尋或新增廠商／分類
  Web->>API: POST config/query 或 config/upsert
  API->>ID: 驗證官方 Bearer 與當前 Admin
  API->>Store: common config 字典
  Admin->>Web: 選分類及 URDF／ZIP／7z／GLB，選填 referenceUrl
  Web->>API: POST library/upload
  API->>R: 驗證來源及真正七張 PNG
  API->>Store: 审核前 unlisted 資產
  API-->>Web: id／revision
  Web->>API: 授權檢視實際可用 PNG
  Admin->>Web: 確認素材內容／授權
  Web->>API: POST library/visibility
  API->>Store: 經授權發布
```

- 只由官方 claims、PG active roster 及必要的撤權 guard 核驗 Admin，禁止信任瀏覽器自報身分／角色或代替隊伍正式報名。
- vendor/category 使用 common config 的 stable ASCII slug 與獨立顯示名稱；名稱遠端查詢／新增修改遵循 canonical config ID、權限、revision 及 requestId。
- 存放以現行 PG/MinIO manifest 為準：robotic_workshop/robot_library/{vendorSlug}/{categorySlug}/{assetId}/，固定 ASCII 路徑，不用客戶檔名。信任來源不是 MinIO 前綴，必須獨立權限檢查；renderer 不直接管理來源儲存。
- referenceUrl 為經校驗的外部頁面，不由平台代理/下載模型。普通隊員只讀已發布素材，未發布的內容只有實際有權管理者檢視。
- [型號選擇及原廠目錄](robot-library-selection.md) 是選型入口，不代表公司 Fab 驗證或再發布授權。實際上架與公司 SSO/部署需 [正式放行](release-todo.md)。
