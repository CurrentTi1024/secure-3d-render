# 3D 安裝／組裝產品設計評審（2027-01-01）

基線：Render `1405ed0` / API `d861236` / Frontend `ecade87`。
本頁記錄實作前決策與驗收計畫，不是測試通過聲明。

## 需求評審（五輪）

| 輪次 | 發現與調整 |
|---|---|
| 1 真實行為 | Fab 組裝的絕大部分物件為靜態擺放；安裝工具需要跟隨可動機械臂。保留既有移動/旋轉，明確區分兩類。 |
| 2 工程語義 | URDF 的 link 不是通用裝配接口；末端法蘭、TCP、感測器、底座不可混為一談。預設只推薦有充分證據的法蘭。 |
| 3 模型來源 | Image2CAD GLB 可當工具；Text2CAD URDF 可有可動夾爪。不能因 child 格式而拒絕；沒有 URDF link 的 GLB 不提供自動 target。 |
| 4 例外需求 | 手臂側面攝影機、轉接座等可能需要不同位置。保留手動選擇，警示但不新增無依據的單法蘭容量限制。 |
| 5 成功定義 | 兩次主操作（選中物件之後，啟動安裝/確認）、實際畫布預覽、隨關節運動、可取消/拆卸/撤銷、保存重開一致。 |

## 功能評審（五輪）

| 輪次 | 發現與調整 |
|---|---|
| 1 三倉現狀 | Studio 與 StageAssemblyEditor 均展示所有 links；前者附掛時歸零，後者保留座標。Render 已支援 parentId/linkId 與局部姿態的組合。統一操作。 |
| 2 來源語義 | 11 份既有公開廠牌 URDF 有多個 leaf（base、ft_frame、tool0 等）；UR5e 的法蘭與 tool0 旋轉不同，FANUC 同時有 flange/fanuc_flange/ee_link。不能以最後 leaf 或 joint index 代替。 |
| 3 邊界 | 既有 scene graph 和後端循環防護保留；顯示推薦不是寫入白名單，舊組裝或特殊裝配保持可讀可編輯。已發佈原檔不改。 |
| 4 位姿 | 安裝以連杆局部座標預覽且可調整，不假設 GLB 原點即安裝面；拆卸需保持當前世界位置與旋轉，子樹仍跟隨其原父件。 |
| 5 性能/安全 | 不傳 GLB/URDF 到前端；使用現有 Render 真實 frame 與受限姿態 metadata。保持單次點擊/選擇的 latest-wins、場景容量、team/rights、保存原子性；不新增資料表。 |

## UI/UX 評審（五輪）

| 輪次 | 發現與調整 |
|---|---|
| 1 操作路徑 | 浮窗遮住模型且阻斷旋轉；改成右側屬性面板原位操作，不增加頁面或向導。 |
| 2 資訊層級 | 單目標單法蘭時預選、簡單文字顯示；多候選明確選擇，將其他連杆收在可展開區域。 |
| 3 文案視覺 | 用「安裝」「安裝到」「末端法蘭」「確認安裝」「解除安裝」；使用現有配色、對齊、按鈕間距。 |
| 4 回饋/取消 | 真實 Render 預覽並保留相機，載入/錯誤狀態清楚。取消、Esc/離開安全退出，不寫入工作副本。 |
| 5 可用性 | 沒有可安裝的目標時不展示無效入口；已安裝可按更換/拆卸，與現有 undo/redo 一致。鍵盤與易懂的原因提示；不把一般初學者暴露給 URDF 原始 link 清單。 |

設計參考：[Apple HIG Disclosure controls](https://developer.apple.com/design/human-interface-guidelines/disclosure-controls)、[Panels](https://developer.apple.com/design/human-interface-guidelines/panels)、[Undo and redo](https://developer.apple.com/design/human-interface-guidelines/undo-and-redo)；[UR 官方 robot frames](https://docs.universal-robots.com/Universal_Robots_ROS2_Documentation/doc/ur_description/doc/robot_frames.html)。

## 複合驗收矩陣（實作後執行）

- 白盒：推薦語義與固定/多分支拓撲、legacy links、位姿 FK、任意軸及嵌套拆卸、循環、單位、權限。
- 黑盒：API rig/profile/open、具選中物件的 frame、無選中物件、非法 parent/link、保存重開；現有服務契約 verifier。
- 端到端：真 URDF + GLB；裝配前、預覽、取消、確認、調關節、拆卸、撤銷重做、保存/重開、DB 與 MinIO 影響符合工作副本規則。
- 瀏覽器：單/多目標、無目標、無可辨認法蘭、一般 link、高級微調、載入/失敗/重試、視角一致與視覺對齊。保存各狀態真實 screenshot；記錄實際測試環境及任何未測的公司服務。
- 發布：使用既有 feature/fab-environment-lod-20261231，不新增或刪除分支；先交使用者確認，不直接推 main。
