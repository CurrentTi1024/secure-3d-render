# 2026-12-25 Robot Library 七向預覽品質驗證

## 修正
原本預覽僅 512×360 且 VTK 關閉 multisampling，放大後可見鋸齒、格狀邊緣。預覽改用 2× supersampling、RGBA premultiplied BOX downsample；互動 frame 仍固定 1000×700，拾取、量測、關節與來源幾何完全不改。新增私有 catalogQuality=true（僅 preview-views、單一節點），輸出 768×540 RGBA 或在七圖集合 base64 超過 7 MiB 時一致降為 512×360；API 仍限制總回應 8 MiB。Image/Text 服務的 512×360 契約不異動；舊資產預覽仍可讀。已存的舊圖不會自動提高解析度。

## 真實供應商驗證
Windows 原生 Python 3.14.2、VTK 9.7.2，同機已下載公開 ZIP：16 個公開整理包（Techman DAE/OBJ, OnRobot STL, qb/Robotiq/Wonik STL）及 8 個 scene fixture（Go2, Kuka, Panda, OpenManipulator, XArm 等）。透過 scene.compute('preview-views') 走 exact native rig + display-proxy 預算檢查。24/24 ZIP 成功，168/168 RGBA 七視角均 768×540，所有圖包含不透明及部分透明邊緣像素，originalTriangles==renderedTriangles，全組最多約 410 kB base64。測試資料未提交。

| 模型 | visual geometry | 原始/渲染面數 | 七向完整秒數（含額外 articulate） |
|---|---:|---:|---:|
| onrobot-3fg15 | 7 | 207646 | 1.420 |
| onrobot-3fg25 | 7 | 241716 | 0.763 |
| qb-softhand | 21 | 7672 | 0.244 |
| robotiq-hand-e-c10 | 4 | 19000 | 0.254 |
| techman-tm12s | 7 | 76862 | 0.573 |
| techman-tm14s | 7 | 76096 | 0.431 |
| techman-tm16x | 7 | 212150 | 1.443 |
| techman-tm20s | 7 | 82223 | 0.474 |
| techman-tm20x | 7 | 191098 | 1.145 |
| techman-tm25s | 7 | 91226 | 0.575 |
| techman-tm30s | 7 | 92918 | 0.526 |
| techman-tm5s | 7 | 90554 | 0.527 |
| techman-tm6s | 7 | 73561 | 0.483 |
| techman-tm7s | 7 | 72812 | 0.470 |
| wonik-allegro-v5-left-a | 21 | 493166 | 1.586 |
| wonik-allegro-v5-right-a | 21 | 480078 | 1.348 |
| go2_description | 17 | 398632 | 1.418 |
| kuka | 8 | 8942 | 0.260 |
| model | 8 | 14758 | 0.342 |
| omx_f | 9 | 113976 | 0.550 |
| omy_3m | 8 | 367708 | 1.904 |
| open_manipulator_x | 8 | 81656 | 0.515 |
| panda | 11 | 102759 | 0.866 |
| xarm6_with_gripper | 14 | 100890 | 0.656 |

同一已 articulate 模型的舊/新七向捕捉時間及 base64 bytes（單次、TM12s 舊版包含 GL context cold start，不能當性能比）：
- TM12S 0.531s / 0.192s，107380 / 202280 bytes
- OnRobot 3FG15 0.110s / 0.232s，128488 / 283172 bytes
- Wonik Allegro left 0.185s / 0.299s，87148 / 200148 bytes

Windows native 27/27 private transport、URDF GLB visual、worker 回歸測試通過；新增強制 fallback、部分 alpha、非 catalog route 拒絕 option、editor 1000×700 不變。原生 GLB visual 測試是合成模型；上述供應商包沒有 GLB visual 參照。目視 24 個 ISO contact sheet 未發現整條手臂遺失或大段懸空；少數關節分界、零位姿態源於原 URDF。不能據此確認公司實際異常檔已解決。需要該問題 URDF ZIP；保留原始資料檢查 visual geometry、各 joint origin、mesh scale、實際投影以及供應商原始顯示。不可猜測更改座標轉換。Linux CPU-specific 峰值、實際公司 GPU/CPU 驗收尚未執行。此次 raster buffer 上限約 6.33 MiB RGBA（1536×1080，不含 GL 其他 buffer）。

本機截圖位於 worktree .local/baseline-sheet.png、hq-sheet.png；TM12S、OnRobot、Wonik、XArm 各七向實際 PNG 位於 .local/hq-*.png。


### 材質與連桿補充（公司聯調修正分支）

- DAE 支援經 `instance_material` 綁定的本地 `profile_COMMON` 純色 diffuse RGB；拆分同一網格的材質區域，但不改動三角形、場景節點和關節。URDF 的顏色（內嵌或具名定義）仍優先。忽略外部 URI，不讀網路或工作站路徑。DAE 貼圖、OBJ/MTL 貼圖、透明材質及完整 PBR 不在這次修正範圍。需要貼圖的連桿建議將 Visual 匯出為內含貼圖的 GLB，Collision STL 可照舊；目前 GLB 以底色／不透明 RGB 貼圖渲染，尚不保證貼圖 alpha、金屬度和粗糙度等效果。
- Windows VTK 用五個實體模型（TM12S、OnRobot 3FG15、Wonik Allegro、Panda、Go2）及兩個合成貼圖樣本（直接 GLB、URDF 引用內含貼圖 GLB）重跑 49 張 768×540 七視角，全部有不透明表面和部分透明抗鋸齒像素。五個實體模型第一個關節均造成至少四個可視網格變換；合成 URDF 的兩個 GLB 子網格隨關節移動且保留可見頂點紅色和紋理藍色。
- TM12S 原包的 URDF 明確覆蓋 DAE 顏色，修改前後均為同一綠色，保留了來源語意。在測試記憶體副本移除該覆蓋（不改原檔），從舊版無 DAE 原生色改為辨識 10 種顏色；前後一致為 76,862 面、7 個可視網格、11 links、6 控制關節。不能據此判定未提供的公司模型、全部材質格式或每個不可見連桿的外觀。
