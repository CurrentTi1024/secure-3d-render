# 關鍵技術鏈路

本頁分開說明三件事：**正式 Web 的私有資產與算圖服務**、**正式 Web 的 2D 拖曳預覽**、**離線 HTML 原型自己的 Canvas 2D 算圖**。它們不是同一條前端算圖路徑。產品範圍、服務細節與實測紀錄分別見[需求](requirements.md)、[設計](design.md)、[私有算圖工作程序](design.md)與[驗證紀錄](verification.md)。

## 1. 正式 Web：匯入、保留來源、伺服器算圖

```mermaid
sequenceDiagram
    actor User as 使用者
    participant Web as 正式 Web
    participant API as 受驗證的 Workshop API
    participant Store as 專案資料與私有物件儲存
    participant Worker as 私有 Scene Worker
    participant VTK as VTK OpenGL 離屏算圖

    User->>Web: 選擇模型檔與模型名稱
    Web->>API: 上傳檔案
    API->>API: 檢核身分、專案與大小
    alt 靜態 GLB 2.0
        API->>Worker: 檢查 GLB 與幾何
        Worker->>Worker: 驗證嵌入資源與預算，再以 Trimesh 載入
        Worker-->>API: 尺寸與可選的伺服器端互動簡化網格
        API->>Store: 保存私有 來源及 manifest
    else 展開的 URDF 或相依檔壓縮包
        API->>Worker: 私有 URDF 和 rig 檢查
        opt 檔案是 7z
            Worker->>Worker: 受資源限制的解碼程序，轉為記憶體內 ZIP
        end
        Worker->>Worker: 驗證 XML、相依路徑、樹狀結構與視覺面網格
        Worker-->>API: 靜態 GLB、關節與連桿資料
        API->>Store: 保存原始來源、必要衍生與尺寸 manifest
    end
    API-->>Web: 模型識別碼與必要中繼資料，不回傳來源檔

    User->>Web: 開啟七視角或編輯場景
    Web->>API: 要求影像或傳入場景、相機與操作參數
    API->>Store: 依資產版本取出來源，核對內容摘要
    API->>Worker: 私有請求帶入資產、實例與關節資料
    Worker->>Worker: Trimesh 幾何、URDF 正向運動學與實例組裝
    Worker->>VTK: 提交 actor、相機、色彩與支援的貼圖
    VTK->>VTK: CPU 模式使用 OSMesa 與 llvmpipe
    VTK-->>Worker: RGBA 像素
    Worker-->>API: PNG 或拾取、量測結果
    API-->>Web: 七視角 PNG，或編輯影像及有限互動中繼資料
```

- **GLB 範圍。** 匯入、七視角、精確 frame／量測及儲存共用靜態自包含 GLB 2.0 相容解碼；支援 JPEG/PNG/WebP、BasisU/KTX2 ETC1S/UASTC、Draco、Meshopt、quantization、sparse accessor、triangle strip/fan、UV transform、GPU instancing、`FB_ngon_encoding` 三角面 fallback。原始檔案不被渲染程序改寫。幾何與材質解析、來源／衍生流程及明確診斷見 [設計](design.md#glb-匯入編輯儲存相容性)。拒絕損壞、外部 URI、缺少有效面、未實作的 required extension、skin/動畫/morph 與超出明確資源預算的操作；不可宣稱任意 GLB 或專屬 extension 都完整支援。CPU VTK 顯示 core UV／頂點色／baseColorFactor+貼圖／透明度 OPAQUE、MASK、BLEND／金屬粗糙度／normal、AO、emissive，採中性光源、雙面檢視；不是原製作工具所有專有材質效果的像素級重現。多 UV 和 TANGENT 保留於精確 core 衍生檔，實時 VTK 對非 baseColor UV 與切線、normal scale/occlusion strength 和物理材質擴充仍有近似限制。
- **URDF 壓縮包。** 獨立 URDF 不得缺少其引用的外部網格；有相依檔就一起放入 ZIP／未加密 7z，保留資料夾結構。包內必須只有一個已展開的 `.urdf`。ZIP 接受 stored/deflate；7z 先用受限子程序解碼，再繼續同一套 ZIP／URDF 檢核。上傳至多 32 MiB、展開合計至多 64 MiB、包內項目至多 256，且單一 URDF XML 至多 2 MiB。封鎖加密、路徑穿越、連結、惡意或不相容的封裝結構；相對路徑／`package://` 必須在包內找到唯一檔案。不啟動 ROS、不上網抓相依檔，也不從本機路徑補檔。具體解碼限制以 `sevenzip_decode.py` 為準。
- **保留原始來源。** API 管理 PG manifest 與私有 MinIO 檔案；確切路徑見 [API V2.4 架構與 PG](https://github.com/CurrentTi1024/secure-3d-render-api/blob/main/docs/v2.4/Workshop_V2.4_Architecture_and_PG.md)。原始 URDF 家族依賴用於 articulated pose，而非從靜態 GLB 猜關節；衍生代理只供私有顯示，不修改來源。
- **輸出分流。** 新資產七視角採等角／前／後／左／右／上／下 512×360 PNG，舊六視角仍可讀，回傳視圖不附可編輯幾何。編輯影格是 1000×700 PNG，可附相機基底、選取 ID、移動分層等白名單欄位。選取由 VTK 表面拾取完成；兩點量測回傳表面兩點的距離（mm），未命中表面不是 0 mm。正式 Web 不下載原始網格或貼圖檔來做 WebGL 算圖；這個架構也不阻止使用者對已看到的 PNG 或畫面截圖。

### URDF 定義與產品支援的區別

[一個完整的 URDF XML 示例](urdf-worked-example.md)用一軸前臂並列 visual GLB、collision STL、關節限位與骨架計算，適合先從語法看起。

| 項目 | 本平台已實作的範圍 |
| --- | --- |
| 連桿與關節 | 一個根節點、無循環且所有連桿可達的樹，最多 256 個連桿。支援 `fixed`、`revolute`、`continuous`、`prismatic`；有限角關節、平移關節與 mimic 相依限制皆會檢核。不是任意 URDF 規格功能全覆蓋，也不處理 Xacro 展開。 |
| 外觀 | 使用 `visual`；支援 box/sphere/cylinder 及有面資料的 STL、OBJ、PLY、靜態 DAE、自包含靜態 GLB 子網格。能解析支援的多邊形面，僅有點或線而沒有有效面的模型無法用於算圖／拾取。URDF 素材不會任意讀取 OBJ/DAE 的外部材質或貼圖；另有內嵌 GLB 貼圖及 URDF RGBA 色彩的受限支援。 |
| 碰撞與運動 | 不建立物理場景。只有連桿完全沒有可顯示三角 visual、且有實際 collision mesh 時才以 collision mesh 做近似外觀；不覆蓋有效 visual、不顯示碰撞盒等 dummy primitive，不吞掉遺失／損壞的 visual 檔案。使用正向運動學算出姿態：子連桿 = 父連桿 × 關節原點 × 關節運動；組裝末端沿指定 parent/link 變換。沒有碰撞檢查、逆向運動學、軌跡規劃、控制器或真實機台安全驗證。 |
| 座標與單位 | URDF 原始長度 m、轉角 rad；將 ROS Z-up 轉成算圖 Y-up，幾何內部以 m。場景 API 的位置、尺寸、量測是 mm，實例 Euler 旋轉是度；原生關節值仍以 rad/m 傳輸（Web 顯示可換算）。模型尺寸校正使用 mm 作為唯一儲存單位；原生關節模型要求等比縮放，標準庫模型鎖定尺寸。 |
| 共同上限 | Fab feature 單場景最多 24 個實例（品質優先）；API 合併後的獨立資產總大小 64 MiB，私有 worker multipart body 68 MiB，exact 單模型 100 萬面、場景 150 萬面；display-only 場景原始 300 萬／實際顯示 100 萬面，native articulation 保真。上限與 worker 併發拒絕策略不代表已驗證的生產容量。 |

## 2. 正式 Web：拖曳是一層 2D 回饋，放開才取得新影格

```mermaid
sequenceDiagram
    actor User as 使用者
    participant UI as React 工作台
    participant Queue as 最新影格請求佇列
    participant API as API 與私有算圖服務

    UI->>API: 取得當前影格與相機資料
    API-->>UI: 完整 PNG，若可分層則附背景與選取層
    User->>UI: 按下平移或移動工具
    loop 拖曳位移
        User->>UI: 移動指標
        UI->>UI: CSS translate 既有影像，不逐像素要求後端算圖
    end
    alt 正常放開
        UI->>UI: 以相機基底將像素位移轉成場景改動
        UI->>UI: 保留放開時的偏移及現有 PNG
        UI->>Queue: 更新場景或相機，編號 frameSeq
        Queue->>API: 單一在途請求，待送改動只保留最新
        API-->>Queue: 影像與原 frameSeq
        Queue->>UI: 丟棄過期結果，在保留畫面時解碼新 PNG
        UI->>UI: 解碼後再次核對編號
        UI->>UI: 同次 React 更新換影格，將偏移歸零
    else 瀏覽器取消指標
        UI->>UI: 清除拖曳與暫時偏移，不提交位置改動
    end
```

1. 服務按同一相機輸出完整影格。已有有效選取時，也可輸出「除選取物之外」的背景與「僅選取物」的透明 PNG。符合選取、非量測、非單體檢視的條件，且拖曳時，React 以兩個圖片疊層，只平移選取層；平移相機或未取得分層時則平移完整影格。這是**暫時畫面**，不會在拖曳中重新算與其他物件的深度遮擋，最終結果以後端的新完整影格為準。
2. 放開時用 viewport 高度、視野尺度與當前相機基底換算世界位移，更新模型或相機，不先把舊圖移回原位。請求包含專案 `revision` 與 `frameSeq`；API 拒絕過期 revision，回傳原本的 frameSeq。編輯器同時只有一個在途影格請求；新的未送工作覆蓋舊工作，防止拖曳引發大量重算。回應和 PNG 解碼完成時都要再次確認編號；解碼成功才把新圖與零偏移一起提交。
3. 拖曳中及等候平移結算時有指標／滾輪守門條件。Pointer cancel 在未提交時只撤掉暫時偏移；舊序號的回應會忽略，但**前端丟棄結果不等於中止服務端原生執行**。目前影格佇列並未為每次淘汰的在途請求承諾取消網路或算圖。最新請求失敗則顯示錯誤並清掉暫時偏移；這不是成功路徑中的閃回。關節調整與旋轉仍依各自的操作提交計算，不把 2D 位移當成真實旋轉。

## 3. 離線原型：自己的 Canvas 2D 軟體三角形光柵器

```mermaid
flowchart TD
    A["HTML 內的示範模型與場景狀態"] --> B["建立相機基底與正交投影"]
    B --> C["投影三角形、剔除背面並計算光照"]
    C --> D["逐像素深度測試並填入顏色與物件 ID"]
    D --> E["Canvas 2D 繪出畫面、網格與操作標記"]
    D --> F["深度與 ID 緩衝提供選取及表面點"]
    F --> G["本地場景變換、兩點量測或拖曳"]
    G --> B
```

- `prototypes/prototype-v2.html` 的內嵌編輯器在瀏覽器直接執行。它用程式化示範網格、局部關節變換、`projectFrame` 與 `paint` 做正交投影、三角形填色及 `depth`／`ids` 緩衝，再透過 Canvas 2D 呈現。點擊可讀取 ID 和深度，回推場景座標，不需呼叫正式 Web 的 VTK 拾取 API。
- 本地平移與移動在拖曳前後採同一繪製品質。若只需同步選取／undo 等介面，放開時保留已畫好的影格，不無故重新畫同一姿態；需要清除量測標記時才更新畫面。旋轉拖曳仍可以暫用低解析度繪製。
- 這是能獨立操作的示範，不是 VTK 或正式匯入服務，沒有 WebGL 取回原始資產的路徑。原型可檢查支援的本地檔案，未知真實模型不承諾和後端同等解碼／預覽；7z 必須用正式 Web。18 步示範用內建資料完成，不下載 GLB／URDF 範例、不送出正式報名。原型中的多視角是示範影像或本地算圖，不能拿來證明正式七視角 API 的相容性。

### 正式 Web、localhost 樣式預覽與官網權限

正式 Web 只有在受信任入口查驗管理員後，才顯示 Robot Library 管理上傳。實際新增廠商／分類和上傳由第一方 API 分別授權，MinIO 物件路徑用 ASCII ID，詳見[管理員匯入與私有儲存](library-admin.md)。本機 loopback 的 `local-preview` 模式仍只供查看，不會退回可寫的 adapter；離線 HTML 不包含正式介面。隔離測試不代表已串接正式官網。
## 實作位置與查核入口

| 倉庫 | 實作 |
| --- | --- |
| Scene | [GLB](../src/workshop_render/geometry/glb.py)、[URDF](../src/workshop_render/geometry/urdf.py)、[7z 解碼](../src/workshop_render/geometry/sevenzip_decode.py)、[場景組裝](../src/workshop_render/geometry/assembly.py)、[算圖](../src/workshop_render/renderer.py)、[CPU 模式](../src/workshop_render/runtime.py) |
| API | `src/workshop_api/platform/editor.py`、`render_client_v1.py`、`render_request.py`（V2.4 現行模組） |
| Frontend | `src/features/editor/Studio.tsx`、`prototypes/prototype-v2.html`；Chrome 原型相關驗證位於 `tests/e2e/prototype-v2-*.test.cjs` |

驗證結果、部署環境和已知限制請以[驗證紀錄](verification.md)及[容量紀錄](capacity.md)為準。三張圖描述實際資料與互動流程，不是效能或硬體容量承諾。

V2.4 現行動態 LOD：現行互動顯示採場景面額動態分配與來源/團隊/cap cache，原始檔不因顯示降面而修改；native URDF link reduction 尚未上線。CPU／記憶體占用、Pod 建議、真實混合壓測與 RPS 公式請見 [最新 2GiB 容量實測](verification/render-2g-capacity-20261224.md)。

## 2027-01-01：場景品質優先的更新（取代 48 候選）
本版有效上限24，保留資產、持久 LOD、來源去重與權限；48 歷史測試結論不作正式放行。初次 editor frame 使用對應 viewport aspect 的投影包圍盒 fit，留 12% 邊距；顯式 center/span、canonical cut、固定七視圖相機不變。輕場景≤300k 可 1.5×（≤1.6M 採樣像素），中場景≤600k 可 1.25×（≤1.1M），其他 native。顯式 `detailPreview:true` 僅不選中且無 points 的 display-only frame 允許≤1.8M 輸出像素，單張 PNG；輕／中場景額外採樣仍受2.8M總採樣上限。普通編輯 viewport ≤700k 不變，不增加拖曳請求。見 [同源場景畫質／負載測試](verification/fab-quality-20270101.md)。
