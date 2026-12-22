# Robot Library 管理員匯入

Robot Library 的模型上傳由 **Workshop API** 直接處理，官網只提供已驗證的管理員身分和專案。檔案送到私有 MinIO，不送到 Docker Hub 或公開 GitHub；公開候選包的發布另行核准。此匯入也不是參賽者的「我的模型」上傳。

```mermaid
sequenceDiagram
    actor Admin as 管理員
    participant Web as Robot Library 表單
    participant Gate as 官網受信任入口
    participant API as Workshop API
    participant Worker as 私有 Scene Worker
    participant Store as 私有 MinIO + PostgreSQL
    Admin->>Web: 遠端搜尋廠商，單選或新增
    Web->>Gate: 同源 GET ／ POST taxonomy
    Gate->>Gate: 驗證身分，移除 client 管理旗標
    Gate->>API: 受信任身份與注入的 library admin attestation
    API->>Store: 專案維度名稱正規化，保留穩定 ASCII ID
    Admin->>Web: 選分類和 URDF／ZIP／7z／GLB
    Web->>API: 經同源入口送 multipart、revision、requestId
    API->>Worker: 驗證檔案與視覺預算，建立衍生顯示網格
    API->>Store: 寫原始來源與可顯示產物，再發布專案索引
    API-->>Web: asset ID、revision
    Web->>API: 打開後端出圖的 PNG 預覽
```

| 操作 | 介面／規則 |
|---|---|
| 權限 | `POST /api/access/v1/get` 的 `libraryAdmin` 由受信任入口判斷。前端不代存官網信物，不能因為傳一個布林值就變成管理員。入口必須移除瀏覽器送入的 `X-Workshop-Library-Admin` 等信任標頭，只針對已授權的 editor 由伺服器注入。檔案、搜尋和新增端點都自行檢查。 |
| 廠商和分類 | `POST /api/library-admin/v1/search-taxonomy` 傳 `{kind:"vendor",query:"..."}`；用 `kind=category` 搜尋分類。`POST /api/library-admin/v1/create-taxonomy` 接受 `{kind,name}`，正規化同名重複不另新增。目錄用 `POST /api/library/v1/taxonomy` 取選項，不為取得分類載入整批模型；文字顯示可用中文。 |
| 上傳 | `POST /api/library-admin/v1/upload` 以 multipart 傳 `file,name,vendorId,category,revision,requestId`。廠商與分類用既存 ID，不用使用者輸入路徑；依模型匯入既有限制做格式、內容與相依校驗。只有成功才可被對應專案的 Robot Library 列表讀到。重送相同 requestId 不應建立第二份資料。 |
| 存放 | `<MINIO_BUCKET>/robotic_workshop/robot_library/{vendor-id}/{category-id}/{asset-id}/`。ID 和物件名稱採 ASCII，檔名使用固定 `model.glb`、`source.urdf`／`source.zip`／`source.7z` 等，不使用瀏覽器上的原始檔名做 storage key。原始 URDF 家族獨立保留；各物件為私有，專案歸屬在 PostgreSQL 中檢查，不依賴路徑是否可猜。舊資產不搬動。 |
| 型號參考連結 | 上傳可附 `referenceUrl`。既有資產以 `POST /api/library-admin/v1/set-reference` 提交 `{id,referenceUrl,expectedRevision}`；`null` 清除。只有受信入口驗證的管理員可維護。它是外部參考資料，不下載、不代理，不改幾何版本。 |
| 本機預覽 | 可看表單和示意選項，但不放寬寫入權限。正式官網串接後才能在真實入口使用管理員身分；本機隔離驗收不等同正式部署。 |

參賽者由 [Robot Library 選型指引](robot-library-selection.md)區分庫內可用模型及原廠產品總覽。

獨立回歸：`python -m benchmarks.verify_library_taxonomy`（需要隔離用 PostgreSQL／MinIO Docker 映像、Scene CPU 渲染設定及相鄰 API checkout）。覆蓋管理員與跨專案隔離、原始 ZIP 重送、ASCII 物件路徑、廠商選項、參考連結更新清除及六張 PNG。僅用合成 URDF，不讀正式資料。
