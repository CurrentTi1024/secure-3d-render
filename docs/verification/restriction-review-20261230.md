# 2026-12-30 Render 限制風險／收益十輪決議

本次是三倉相容性、體驗及限制審查的一個工作流（對照全案 R01–R23），不是擴大 native 容量的壓測。原始檔由 API/MinIO 保存；Render 只解碼私有來源，禁止在瀏覽器傳原始模型。所有仍保留的硬限制均為既有值；沒有自行新增業務上限。

## 十輪交叉審查

| 輪次 | 核心問題 | 最終改善／決議 |
|---|---|---|
| 1 業務必要性 | 不需精確預覽尺寸、不需禁止非引用的額外副檔名。 | provider PNG 權威來自實際像素解碼而非 Render 產出慣例；URDF 無害附件允許。 |
| 2 格式互通 | 匯入解碼器、Verify、保存輸出各自卡不同表數與名稱。 | 不再複製更窄的 Verify 白名單，實際使用時由 Render 解碼能力把關；compose 4096 改為既有 8192 table envelope；native 名稱 64 改既有 catalog 255，與 API 編輯同步。 |
| 3 安全 | 任意接受附件是否引入執行、路徑穿越、壓縮炸彈？ | 接收安全外層的 opaque member，不遞迴解壓、不執行，仍檢查完整 bytes、path、重複、加密、link、展開量。 |
| 4 正確性 | 物件未損壞但負 scale 被判 invalid，直接取 abs 會畫錯。 | 以局部反射烘焙到每個 mesh copy，反轉 winding/normal，再用其餘 affine 保留真實 world 位置、UV、rig。 |
| 5 資源 | 放寬上限是否使 native CPU/MEM 或 response 膨脹？ | 不放寬 byte、面／vertex／texture、graph、native permit、cgroup 安全界限；table 數量 8192 沿用既有輸入，aggregate 先檢再複製。 |
| 6 冗餘運算 | provider 已提供七圖，verify 再全部算圖沒有收益。 | 不新增 provider Verify 的強制 Render 依賴；避免搶用唯一 native permit 或讓 Render 故障阻斷已完成生成。既有 inspect/rig 只在原本匯入或實際操作流程使用。 |
| 7 併發／恢復 | native 任務超時是否實際停止？ | 保留 pinned permit、stall watchdog/health；不在 API 邏輯失敗時提前釋放原生工作。 |
| 8 前後端一致 | viewport 大小、名字、場景 ID 是否違背既有客戶？ | Browser 原有 frameViewport 等比 downsample，後端維持精確 pick replay；只放寬 native link/joint name，aliases 仍 64；新增長名稱需 Render 及 API 編輯同版部署。 |
| 9 測試 | 只測箱體或 mock 會掩蓋真實格式問題。 | ZIP/7z 真實編解碼、內層惡意路徑不被讀取、鏡射非對稱 mesh 幾何及 winding、長 link/joint 與 textured GLB visual 的私有 HTTP rig/frame/七視角；大 table compose 後真實 reimport；保留跨現有全量測試。 |
| 10 維護責任 | 哪些應由 DB 熱調，哪些是真正硬體／算法限制？ | API DB 管業務 flag/生成 timeout；Render 無 PG，原生資源表徵仍 deployment/native constants。主 URDF 多入口、未知 required codec、動態 rig/animation 需明確契約和能力測試，不猜測或偷偷縮 geometry。 |

## 逐項決策

| 盤點 ID | 決議及風險／收益 |
|---|---|
| R01 | 保留既有 32MiB 真實 I/O envelope；識別按檔案內容。突破容量需原始存檔與 display 代理分流實測，不靜默拒絕普通副檔名。 |
| R02 | 保留 24 files、單件/scene/HTTP、metadata 及 parse deadline 物理預算（多來源 aggregate），不拆掉防 CPU/MEM 放大保護。 |
| R03 | 保留出站 bytes 與 egress permit；PNG 分辨率是品質預設而非 provider 交付契約。 |
| R04 | 保留 GLB buffer/accessor/texture/graph/visible/decode allocation 預算與實際三角面檢查。這是原生執行邊界，不以 GLB 副檔名或任意 metadata 猜損壞。 |
| R05 | 保留既有 compat 8192 views/accessors、28s worker/35s scene normalization、64MiB decoded aggregate 等原生解析預算；compose 對齊同一 table 常數。 |
| R06 | 既有 Draco/Meshopt/FB_ngon/quantization/WebP/BasisU/sparse/strip/fan 等正常靜態 fallback；未知 required decoder 不能假造出正確幾何。來源位元組由 API/MinIO 保存，不把「不可編輯」說成壞檔。 |
| R07 | 已移除 ZIP/7z 對 opaque nested archive 的 suffix/magic 禁止；非引用附件任意型別，原始包不改寫。仍拒絕加密/分卷外層、symlink、重複/逃逸路徑、超限、缺少／多個 URDF 主入口。 |
| R08 | 保留無外部 URI、DTD/entity、Xacro執行；無 SSRF、XXE、任意腳本執行。 |
| R09 | 保留 tree/FK/mimic/limits正確性與256 links 現有 physical bound。floating/planar 等完整運動不承諾，未驗證靜態降級會造成錯誤裝配，暫不自行凍結或猜 pose。 |
| R10 | 已對齊 native link/joint 1–255 printable（既有 API catalog），普通 scene ID、multipart alias 仍舊值。原名完整保留。需同版 API editor。 |
| R11 | 已允許非零負 mesh scale，奇數反射局部烘焙修正 winding，偶數反射保持 proper affine；有限數值和非零仍必要。 |
| R12 | 保留 URDF 1M 面、1.5M vertices、512 parts 和每 GLB/累計紋理硬預算，原檔與展示 LOD 分離。 |
| R13 | 保留 STL/OBJ/DAE/PLY 解析/三角化預算。無害附件不是解析器輸入；沒有驗證的幾何不能悄悄丟失。 |
| R14 | 保留 24 instances/rigs 作當前已驗收 assembly / multipart 邊界，增加須與 API、UI 和 1CPU/2GiB 壓測一起決定，不能只改某層。 |
| R15 | 保留場景 native 面/vertex/visual/raster/cache 限額；顯示代理不得做精確量測或匯出。未取得更高正式資源證據，不改現值。 |
| R16 | FE 已按 viewport aspect 及 700k/1600 既有預算等比 downsample；Render 仍拒絕任意 oversized raw request，精確 pick/measure 回放相同實際相機。 |
| R17 | 保留 finite 及相機/非零尺度與既有跨倉數值 envelope；大模型、角度無限 wrap 若僅改 Render 會與 API/前端矛盾，需獨立跨倉測試，不在此次偷改。 |
| R18 | 保留 alias/parent/FK graph 唯一、無循環、實際 link 驗證，避免錯誤裝配與失敗保存。 |
| R19 | 量測最多兩個 normalized point 為兩點距離語義，與 SAM 標點數無關，保留正確性。 |
| R20 | 裁切 algorithm polygon/fragment/native memory等已驗證硬 gate 保留；業務 feature flag 由 API DB 管理，不能繞過 Render 實際 Linux/cgroup readiness。更多套索點或深度需以實際 algorithm work budget 驗證再放寬。 |
| R21 | API 負責 preview token 生命周期與 revision/digest。保留過期安全及完整性，不能拿舊選擇去操作已修改的模型。 |
| R22 | compose 4096 views/accessors → 既有 input 8192 同一常數，aggregate guard 在 table 複製前；圖、byte、vertex、貼圖預算不變。 |
| R23 | 保留 deployment native worker admission/compute/stall/close/egress 物理邊界，不混同 job timeout。 |

## 需協作的契約

- Provider Verify 最終不新增對 Render 的強制依賴，不新增 inspect option／路由。API 獨立完成資料完整性與安全結構檢查，避免 Verify 和 editor 共用 native permit；實際使用仍由 Render 檢查真實能力。

- Native 名稱與 API editor 同時切換；已有效的 64 以內輸入都相容。
- 生成結果的 safe PNG、callback/reconcile、原檔保存、上游配額/DB 與其他限制具體由 API 倉庫 owner 驗收。
- 這次沒有變更外部 AI provider 介面、實體 K8s/Vault 配置、放寬 native memory 額度或對公司檔案宣告驗收。


### 複審補充・GLB 原始 opaque metadata

同輪交叉 Verify 時發現 `extras` 為作者任意應用 metadata；其中名為 uri、sparse、extensions 或 targets 的欄位不是 glTF 資源、拓撲或 decoder 宣告，不應造成拒絕。Render 保留原件與 transient compatible core metadata，native loader 的臨時輸入才避免重新解釋額外 metadata（實際 buffer/image/extension URI 仍嚴格檢查，codec 原有深度/結構/byte budget 未改）。
GLB 可有未知 chunk type；兼容層驗證完整長度、對齊、首個唯一 JSON、唯一 BIN，忽略其餘 opaque chunk bytes，組成僅 JSON/BIN 的暫時解碼副本。原件不改寫；含 opaque chunk 的尺寸校準沿用原件＋logical scale 的保存策略，避免靜默丟失。精確 surface-cut 仍是已驗證 core capability，不能宣稱支援編輯未知內容。
