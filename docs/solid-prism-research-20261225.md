# GLB 實體挖孔：受控布林裁切可行性研究
> 2026-12-25 Windows 本機隔離 PoC。使用現有獨立 Manifold3D 3.5.4 Windows CP312 wheel；未修改三倉，未開放 API，未啟動 Docker，沒有公司或真實 AI 客戶資料上傳。以下為幾何證據，不是生產放行。

## 1. 技術結論
閉合、方向一致且無自相交的靜態 GLB，可真正扣除所選體積，生成封閉孔壁與盲孔底面；與表面裁切的「只移除三角面、不生成壁」不同。橢圓仍為同一個 surface-prism-v2 適應式多邊形近似規格（半 raster pixel / 最小 0.1mm，16–64 點）。

## 2. 管線與原始資料安全
```mermaid
flowchart LR
 A["原始 GLB + canonical 頁面投影"] --> B["完全不修補的幾何驗證"]
 B --> C["精確幾何位置 weld／邊方向／vertex link／單一 shell"]
 C --> D["AABB sweep + 三角形相交判詞"]
 D --> E["Mesh64 幾何位置 + UV/法向 property vertices"]
 F["框選輪廓 + 深度"] --> G["CrossSection → prism extrusion"]
 E --> H["Manifold 差集及交集體積"]
 G --> H
 H --> I["source run ID / face ID 證明原屬性"]
 I --> J["新孔壁 neutral PBR + 新法向"]
 J --> K["GLB Float32 重讀、閉合、自相交、體積、SHA、anchor"]
 K --> L["相同相機真實 VTK PNG"]
```
1. 以既有 canonical frame 取得 authored right/up/direction，映射正規化 bbox 或 polygon 至實際米座標。嚴格拒絕自相交/退化輪廓；CrossSection 的 area 必須等於驗證多邊形 area。Extrude 到指定 depth，through 貫穿並包含遠端適當 epsilon。
2. GLB exact-position weld 僅用來檢查 topology 與建立 Mesh64 merge vectors，保留每個 property vertex 的 UV/normal seam，不做 tolerance merge、封洞、voxel/重網格或表面裁切 fallback。
3. 先用有預算的 AABB sweep 與實際 triangle contact 檢查。清楚分離的平面可快速判定；具有共享非共面邊之三角形只能交於該共享邊。近共面／曖昧案例使用 Fraction 對已儲存 float 值做精確有理數半空間、平面交線與 2D 多邊形交集判詞。非合法共享邊/點的接觸即拒絕。此為窄域研究判詞，尚未對大 corpus 或 native exact-predicate 庫做交叉驗證。
4. 每個原始 primitive 有獨立 material run ID，face_id 綁原三角形。Boolean 輸出原始區域逐 triangle 以獨立 barycentric 檢查 POSITION、TEXCOORD_0、NORMAL 的內插來源，不符合就拒絕。新孔壁只用 neutral opaque PBR 材質以及依三角面新建的法向，不將原紋理硬貼到孔內，不偽造 UV。原材質表、PNG bytes、node transform 均保留；重複編輯重用同一孔壁材質。
5. 確認交集移除正體積，source volume = result volume + intersection volume。Float32 GLB 輸出重新解析、拓撲及幾何相交檢查、volume 回讀、圖片 byte digest、原始/衍生 SHA、地面 anchor 不變。結果不能為空或整體參考原點發生改變。正規產品仍必須沿用原 API 的 preview TTL/receipt、revision CAS、來源與結果 SHA、原子覆蓋。

## 3. 實際結果
- 共 **29 個成功衍生**（10 個雙材質封閉箱體、六向與重複編輯、曲面 320/1280/5120 面、凹形 L solid）及 **18 個受控拒絕**。其中 16 個相同 recipe 的重複衍生完全 byte-identical；另起兩個獨立 Python process 的橢圓 case 也產生同一 SHA，與先前儲存的結果一致。
- 10 個 12-face 合成箱體結果為 32–168 faces；各形狀都做了 200mm blind recess 和 700mm 貫穿。原始 exterior PNG 貼圖與另一路無貼圖材質完全保留，牆與底面追加獨立材質，source/cavity 為真實 closed triangle boundary。箱體原始正體積 2.239999995 m³。
|形狀|淺挖移除體積 m³|貫穿移除體積 m³|淺挖/貫穿結果面數|牆面三角面（淺/貫）|
|---|---:|---:|---:|---:|
|rectangle|0.096015|0.336054|32 / 40|12 / 12|
|circle|0.055100|0.192851|128 / 136|84 / 60|
|ellipse|0.066341|0.232192|160 / 168|108 / 76|
|convex|0.091341|0.319693|36 / 44|15 / 14|
|concave|0.077318|0.270612|40 / 48|18 / 16|

|來源與驗證|本機 derive + 所有幾何/材質檢查（秒，min / median / max）|
|---|---:|
|箱體 12 faces，10 案|0.046 / 0.074 / 0.336|
|偏心曲面 320 faces，3 案|0.359 / 0.370 / 0.414|
|偏心曲面 1280 faces，3 案|1.296 / 1.319 / 1.320|
|偏心曲面 5120 faces 橢圓，單案|4.953|

- 5120→5232 面，104 新孔壁面。來源 sweep 771,628，結果 sweep 816,431，距 100 萬 work cap 已近；來源 triangle pairs 31,194、結果 32,365。host 峰值 RSS 未量測；沒有 Linux/1CPU/2GiB 或實際 HTTP 資源數據，不能套用表面裁切 100 萬面結果。
- 六方向箱體矩形均成功；箱體兩次分離凹槽 32→56 faces，第二次材料表未增加重複牆材質。相同已挖區再挖，無正體積移除，拒絕。
- 初版近共面浮點判詞保守拒絕曲面，後續改 exact rational fallback 後偏心 320/1280 全通過；中心矩形/橢圓仍因移除球面 +Z 極值而改變 anchor 正常拒絕，未放寬 anchor。這些不是演示失敗隱去的結果。
- 18 個受控拒絕包含：open、duplicate、reverse、disconnected、nested、overlap、pinched、connected self-cross（源 topology 正體積仍通過舊檢查，但新幾何相交檢查拒絕）、非 opaque、bowtie、自身無重疊、整體刪除、anchor 改變、重複同區 no-op、四個中心球面 anchor 改變。

## 4. 正式支援的最小範圍與建議
- 首版推薦**只允許 2,000 三角面**以內來源、單一 instance/單一閉合連通 shell、1–8 primitive，僅靜態 POSITION + NORMAL + 可選 TEXCOORD_0；只核准 opaque baseColorTexture/無貼圖 PBR。保留原圖 bytes；生成孔壁固定 neutral material。其他 attributes、normal map、extensions、skin、morph、動畫、反射/退化 transform、巢狀與多個閉合 component、任意模糊幾何一律拒絕，不自動修補。不保證任意 Image2CAD 有合格拓撲。
- 5,120 面單個曲面 case 可行但接近 100 萬 broad-phase sweep cap；首次上線不要調至 5k，2k cap+嚴格 work budgets 足以先支持 CAD 級較簡單實體。若後續 Linux 1CPU/2GiB、真實 source 與複雜 shape corpus 全通過才考慮 5k。保留現有 16s CPU / 25s wall / 2GiB native child、來源/結果尺寸與 face/output guard。需實測跨 source/output 的總 sweep/pair/exact predicate 工作量限制，不只面數。
- 使用與表面裁切相同視覺框選，另外選「實體挖孔」（只有 eligibility 合格才啟用，清楚提示拒絕原因）。獨立 feature flag 預設 off。不要在不合格模型上自動轉成表面裁切，避免改變使用者意圖。
- 仍須補齊原始來源/跨 process Linux reproducibility、完整異常與記憶體預算、授權、相同 receipt/CAS/原子覆蓋、七視角及瀏覽器真實交互、輸出模型重開與再次切割，經 QA 方可開放；不提供任意封閉模型修復、物理/碰撞/CAD 精度聲明。

## 5. 證據
- benchmarks/solid_prism_study.py / report.json：十個箱體形狀與深度實驗、真實 VTK 渲染。
- benchmarks/solid_prism_edge_study.py / edge-report.json、benchmarks/solid_prism_curved_study.py / curved-report.json、benchmarks/solid_prism_medium_study.py / medium-cap-report.json：非法拓撲、重播、六視角、曲面與 5,120 面測量。
- benchmarks/solid_prism_replay.py / cross-process-sha.txt：獨立 process 同一 SHA。
- iso-contact.png（推薦）、front-contact.png：由結果 GLB 實際 VTK 渲染，不是示意圖。
- verification/solid-prism-study-results-20261225.json：完整整合統計與機器證據。

## 6. 可重現方式

同一 Render source checkout，額外使用已獨立驗證的 manifold3d==3.5.4 CP312 wheel（見 [既有 Manifold3D 無網路研究](glb-manifold-study-20261223.md) 的官方 wheel SHA-256），不修改 requirements-prod.txt 或 Dockerfile。
Windows 如需 wheel 的 bundled DLL，先將 MANIFOLD_DLL_DIR 設為已驗證 wheel 的 .data/platlib 資料夾；將 PYTHONPATH 設為 src 加現有獨立依賴資料夾。研究腳本不下載、不安裝。Linux 使用符合 cp312/manylinux2.27/2.28 的已驗證 wheel；Linux extracted bundle 可供隔離實驗，尚未提供正式可重建的 artifact pipeline。

```powershell
python benchmarks/solid_prism_study.py <isolated-output>
python benchmarks/solid_prism_edge_study.py <isolated-output>
python benchmarks/solid_prism_curved_study.py <isolated-output>
python benchmarks/solid_prism_medium_study.py <isolated-output>
python benchmarks/solid_prism_replay.py <isolated-output>
python -m pytest -q --import-mode=prepend benchmarks/test_solid_prism_study.py
```

所有 GLB、PNG 與 JSON 證據皆由上述腳本產生至指定隔離輸出路徑；不要將二進位模型或圖片提交 Git。Git 只保存研究程式、報告與去敏機器結果。

研究專用 regression：23/23（0 skip，3.56s），並使用上述研究分支重跑獨立 process 橢圓結果 SHA-256，符合原始實驗：015f13800f6d61c5798a43bd56bc55439a8ef8015b9b65effd956bee5d4a2f66。研究程式中的 10,000 面上限是實驗範圍，不代表建議上線上限（初始 2,000 面）。

## 7. Linux 單核受限資源驗證（2026-12-25）

既有 Render 本機 Docker image、Python 3.12.16、Manifold3D 3.5.4 Linux CP312 extracted wheel 唯讀掛載；無網路、無對外 port，不修改 production dependency。每例獨立 container：1 CPU、2 GiB（無 swap 增量）、16s CPU soft limit、25s wall timeout。全部 6 例符合預期，無 OOM/restart，測試容器完整移除。不是 HTTP 或真實產品環境壓測。

| 操作（合成資料） | 輸入 → 輸出面數 | 孔壁面數 | 幾何耗時 | cgroup peak |
|---|---:|---:|---:|---:|
| 雙材質箱體：矩形盲孔 | 12 → 32 | 12 | 0.062s | 34.7 MiB |
| 雙材質箱體：橢圓盲孔 | 12 → 160 | 108 | 0.366s | 35.5 MiB |
| 封閉曲面：偏中心橢圓 | 1,280 → 1,398 | 84 | 1.346s | 36.0 MiB |
| 封閉曲面：偏中心橢圓 | 5,120 → 5,232 | 104 | 4.898s | 56.4 MiB |
| 開放箱體 | 拒絕 | — | 0.011s（含 fixture） | 34.1 MiB |
| 同一 Windows 原檔：橢圓盲孔 | 12 → 160 | 108 | 0.326s | 35.6 MiB |

5,120 面 process RSS peak 65.9 MiB、cgroup CPU 5.154s（含 Python import/啟動）；但原始/產出掃描量 771,628 / 816,431 已逼近 100 萬工作上限，維持初始 2,000 面建議，不因記憶體尚餘空間直接擴大。數字僅研究程序、不含 VTK 繪圖、API、完整 render container 常駐負載。成功案例原始資料不變、材質/texture bytes 保存、孔壁/體積校核通過、anchor 為零。

Linux 與 Windows 各自生成的合成 GLB 不一定是相同 bytes（PNG 編碼差異等）；原檔一致才可比較。掛載完全相同 Windows 原始 GLB（SHA c61a28c5230a3794087b53d14f12e51a343f7aa3bd176a8d46ad700e537e8dea），Linux 橢圓盲孔產出 SHA 015f13800f6d61c5798a43bd56bc55439a8ef8015b9b65effd956bee5d4a2f66，與 Windows 兩個獨立 process 完全一致，僅單例而非任何版本/硬體保證。正式預覽憑證應綁定算法、source digest、projection、selection、depth、derived SHA 及 native build/版本；部署換版或重算 digest 不一致須重新預覽。

重現：唯讀掛載本研究 checkout 到 `/study`、已驗證相容的 extracted wheel 到 `/manifold`，設定 `PYTHONPATH=/study/src:/study/benchmarks:/manifold`、`PYTHONDONTWRITEBYTECODE=1`、`OPENBLAS_NUM_THREADS=1`、`OMP_NUM_THREADS=1`；獨立既有 image 受限 CPU/memory/swap、網路 none、read-only root、tmpfs `/tmp`，執行 `timeout 25s python /study/benchmarks/solid_prism_linux_case.py CASE`。參數 `cabinet-rectangle`、`cabinet-ellipse`、`sphere-3`、`sphere-4`、`open-shell`；同檔 replay 將 Windows generator 的 `source.glb` 唯讀掛載到 `/exact-source.glb` 再跑 `cabinet-ellipse-replay`。每例收集 JSON 與 container exit/OOM/restart 狀態後移除自己的 disposable container。[原始量測](verification/solid-prism-linux-20261225.json)。
