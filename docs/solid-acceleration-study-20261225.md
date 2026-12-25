# 實體挖空擴充研究：受限資源實驗（2026-12-25）

**研究分支，非 production route；無調整正式面數限制、無合併 main。** 前提為完整封閉、單一連通、正向且可驗證的靜態 GLB 殼體。自交、非流形、重疊、開口、巢狀不明、資料缺失或超過預算均拒絕，不自動修補或降面。模型全部自建，非公司機密 GLB。

## 實際結果

Windows Python 3.12.14 / NumPy 2.3.5 / trimesh 5.2.5 / Manifold3D 3.5.4，單執行緒 BLAS；非 CPU quota 等效。同一 5,120 球面來源、原 scalar 5.879 秒、新 0.337 秒（約 17.4x），輸出 SHA-256 相同。

| 合成資料 | 輸入 → 輸出三角面數 | 全流程時間 | Process peak RSS |
|---|---:|---:|---:|
| Windows 曲面球 | 5,120 → 5,232 | 0.337s | 77.4 MiB |
| Windows 曲面球 | 20,480 → 20,490 | 1.120s | 104.0 MiB |
| Windows 曲面球 | 81,920 → 81,372 | 4.420s | 241.7 MiB |
| Windows 紋理化機箱 | 12,288 → 12,412 | 1.198s | 90.5 MiB |
| Windows 紋理化機箱 | 49,152 → 49,200 | 4.697s | 173.2 MiB |
| Linux 1CPU / 2GiB 機箱 | 49,152 → 49,200 | 4.983s | 178.3 MiB |
| Linux 1CPU / 2GiB 機箱 | 196,608 → 196,190 | 24.753s | 530.3 MiB |

Linux 49k **cgroup memory peak** 156.7 MiB，196k 510.0 MiB；這是容器計量概念，與 process peak RSS 不同，不相加。兩者正常結束、OOM=0。196k 為提高實驗預算的長時壓測，非同步 HTTP 門檻。PNG 內容 SHA、材質、UV/normal 逐角點來源、體積、參考原點與序列化後拓撲均通過。Windows 5k、20k、82k 球面及 12k 機箱 scalar/batch 同來源輸出 digest 完全一致。不同平台各自建立的 GLB PNG encoding 可能不同，故不宣稱跨平台相同 digest。

| Linux 量測（秒） | 49,152 | 196,608 |
|---|---:|---:|
| Source GLB native manifold + topology + validation | 2.413 | 12.071 |
| Native intersection/subtraction/volume/Mesh64 | 0.033 | 0.115 |
| Output encoding（內含 batch attrs） | 0.097 | 0.366 |
| GLB float32 roundtrip/postcheck | 2.405 | 12.093 |
| Total | 4.983 | 24.753 |

Source 和 output 的 topology 合計 1.094s / 4.522s；batch UV/normal 驗證 0.081s / 0.310s。細項為巢狀時間，不重複加總。196k source/output 分別 1,671,120 / 1,669,308 候選對、2,040 / 2,196 精確分數 fallback。主要瓶頸為幾何安全驗證，不是布林引擎。

## 關鍵技術流程

Source GLB → exact-position weld、拓撲及連通 → Morton centroid 排序（8 triangles/group）→ 保守 group AABB sweep（最少工作軸）→ 分批 triangle AABB 相交候選 → orient3d/orient2d 保守符號證書（不確定回原 Fraction predicate）→ Manifold Mesh64 boolean → 原面 ID / Material run / seam merge → batch SVD barycentric UV/normal（病態、近門檻回原 scalar）→ GLB float32 序列化 → 再做拓撲及相交驗證 → 結果。任一階段失敗均拒絕保留原檔。

Morton 排序僅是空間分組，不做幾何取樣/修補。Group AABB 覆蓋所有成員，含同組候選。分組後用真實 AABB 過濾並限制對數及工作量。共點/共邊僅使用能證明合法接觸的證書：在浮點誤差裕度內不可確定，落回原 Fraction oracle。共點但共平面時，角平分方向僅提議分離線、仍需符號證書。不能直接跳過相鄰面。

Batch 3x2 SVD 計算 barycentric weights、重建位置及 UV/normal；病態/邊界採原 per-face lstsq；使用收緊門檻作研究快速路徑。這不是已完成正式浮點證明；下一步適用經驗證的 robust predicates native library，需對 subnormal / extreme / exact oracle 擴增 fuzz；不擴張安全語意。

## 驗證與限制

- 4,002 個合法/非法三角對比較原 Fraction oracle，含 0/1/2 共點、共平面、近平面、1e-9 / 1e9 倍尺度與遠離原點；非法 1,225，證書錯誤接受 0。40 組 AABB brute force 比對 8,962 對均無遺漏或重複。
- 23 個既有研究測試（開殼、反向、巢狀、重複面、非流形、連通但自交、材質、無效 cutter、一致性）替換 validator 後通過。
- 12k 平面機箱約 10.5k 原始 Fraction fallback，新分離證書降低至 504 / 585；平面、曲面不可假設相同耗時。
- 現有正式路徑、Docker image、依賴、主分支皆未改動。研究預設 100k source / 200k output / 1M candidate pairs；196k run 單獨放寬至 200k / 250k / 2M。40M group/triangle work 與每驗證階段 15k exact pair budget；超限拒絕，不靜默抽樣。
- 無真實 Image2CAD 生成 GLB（25萬/50萬點也不等於三角面數），不能推論 200k 任意模型、正式安全性或併發 SLA。尚需 PBR/UV/normal seam、大三角跨區、薄壁、退化/非封閉素材及真實部署壓力。建議經驗證後低量互動 preview，大模型非同步計算、取消、限併發、Atomic save。
- 首版正式只開表面裁切，不開放研究實體挖空；不可為了支援封閉性不明的模型而靜默修補或降面。

## 原生技術取捨

Manifold3D 仍為已驗證 Boolean kernel；時間顯示不用換引擎來解當前瓶頸。CGAL Polygon Mesh Processing self_intersections/does_self_intersect 可作正式 native robust predicate benchmark；需檢查精確謂詞、adjacent semantics、授權與部署。官方：https://doc.cgal.org/latest/Polygon_mesh_processing/ 。

VTK StaticCellLocator 提供空間定位、bounds 候選，適合 broadphase 比較，無法證明精確 contact，尚未實測本機 CP312（本機 VTK 安裝為 CP314；Linux CP312 有）。官方：https://vtk.org/doc/nightly/html/classvtkStaticCellLocator.html 。

Shewchuk adaptive predicates 原始研究：https://www.cs.cmu.edu/~jrs/jrspapers.html 。正式化需驗證 IEEE-754 sign-filter 誤差界與編譯選項。另見 sculta-solid-cavity-study-20261225.md 的獨立實驗。

## 重現

使用研究 checkout 自身與既有 numpy、trimesh、Pillow、manifold3d==3.5.4（參考前版研究文件 verified wheel）。Python 3.12。在 PowerShell：設定 PYTHONPATH 為 src;benchmarks，PYTHONDONTWRITEBYTECODE=1，OPENBLAS_NUM_THREADS=1，OMP_NUM_THREADS=1，BATCH_ATTRS=1，再執行：

    python benchmarks/solid_acceleration/vector_study.py fast 4
    python benchmarks/solid_acceleration/vector_study.py fast 5
    python benchmarks/solid_acceleration/vector_study.py fast 6
    python benchmarks/solid_acceleration/vector_study.py fast 5 cabinet
    python benchmarks/solid_acceleration/vector_study.py fast 6 cabinet
    python benchmarks/solid_acceleration/adversarial.py

若需使用純 Python 相容依賴，先用 CP312 載入 NumPy/PIL，再以 RENDER_EXTRA_PATHS 將其他純 Python 資源附加，禁止混用原生 CP314 函式庫。Sculta 原 source.glb 可由 solid_prism_study.textured_cabinet(two_materials=True) 回傳 bytes 產生；逐檔照其隔離 runner 規範，避免執行陌生二進位。

Linux cached Render image SHA-256 324ce460d8b5fcedcac9ff4af86a7ed2cafb6cd872c2520b9e8d5f4ab483edb4；唯讀 mount study/src、study/benchmarks、Manifold CP312 Linux wheel extracted；--network none --read-only --cpus 1 --memory 2g --memory-swap 2g --tmpfs /tmp:rw,size=64m；49k --ulimit cpu=16:17 timeout 25s；196k --ulimit cpu=60:61 timeout 90s，STUDY_SOURCE_LIMIT=200000 STUDY_OUTPUT_LIMIT=250000 STUDY_PAIR_LIMIT=2000000。無開 port、無 production container 變更。

資料：verification/windows-results.jsonl、verification/linux-196k-results.txt、verification/linux-49k-result.json。無原生二進位、下載 ZIP 或合成 GLB。

### 流程圖

```mermaid
flowchart TD
 A[Source GLB] --> B[精確位置 weld / 拓撲 / 連通]
 B --> C[Morton 分組 / Group AABB]
 C --> D[Triangle AABB 保守候選]
 D --> E[orient3d / orient2d 符號過濾]
 E -->|證明合法| F[Manifold Mesh64 布林]
 E -->|不確定| G[Fraction oracle]
 G -->|合法| F
 G -->|不合法或超預算| R[拒絕保留原檔]
 F --> H[Material run / 原面 ID / Seam]
 H --> I[Batch SVD UV normal 驗證]
 I -->|不確定| J[原 Scalar lstsq]
 I --> K[GLB float32 序列化]
 J --> K
 J -->|超界| R
 K --> L[拓撲及相交復驗]
 L -->|通過| M[衍生研究 GLB]
 L -->|失敗| R
```
追加：300 個 barycentric provenance 案例（包含故意改 UV / normal 與幾何點）與原 scalar 驗證 100% 一致，batch 模式完整重跑 23/23（0.83s）；紀錄 verification/solid-acceleration-adversarial.json。
