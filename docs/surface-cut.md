# V2.4 GLB 局部表面裁切 — Render 私有合約與實驗驗收

> 本文件記錄原 surface-window-v1 協議，供相容驗證。新版直接在來源正交影像框選、矩形／圓形／橢圓／多邊形套索、深度與貫穿模式的 surface-prism-v2 合約及驗收見 [新版裁切](surface-prism-v2.md)；功能分支預設 off，尚未合併 main。

狀態：已整合 V2.4 主線，預設關閉；正式環境尚未放行。此文件是目前 Render 私有裁切的實作規格；下列早期測量為有日期的驗證證據。四個 demo 模型與大量合成幾何為測試資料，沒有取得真實 Fab 機臺 CAD，不宣稱已驗證真實廠內模型。

## 1. 功能與資料安全

矩形裁切使用 authored GLB model space（m，Y-up）的三維 axis-aligned box，逐個静態 primitive 移除實際交集的三角面積、重新三角化與 barycentric UV/正常向量/vertex colour 插值。維持 scene hierarchy、node transforms、材質/texture/sampler 綁定與嵌入圖片 bytes。新增邊界不補洞，不保證 watertight、質量、體積或碰撞；裁切後看到後方壁面不等於內部真的掏空。無隱式降面，原始 GLB bytes 不變；不支援的 extension/attributes、退化／歧義 geometry、全移除、無正面積變化直接拒絕。

靜態 GLB 已知且非 required 的 material-only extensions 與一般材質一樣保留於衍生 GLB（含材質定義、texture/sampler 綁定及嵌入圖片 bytes）；來源及結果的預覽使用一般 Render 的暫時相容材質渲染，不會改寫原檔。此處不代表完整 PBR shader 支援。FB_ngon_encoding、壓縮/量化幾何、其他非材質或 required extension，以及不支援的 vertex attribute 仍需獨立的可驗證裁切轉換後才可接受；不可套用只用於畫面檢視的相容性正規化而默默丟失拓撲。

```mermaid
flowchart LR
  A["已授權的 Image/Video GLB"] --> B["校驗來源 SHA、大小、面數、貼圖"]
  B --> C["authored AABB → primitive-local 平面"]
  C --> D["vectorized retain/remove/boundary"]
  D --> E["exact clipping + attribute interpolation"]
  E --> F["GLB 重建、面積/材質/圖片/loader 驗證"]
  F --> G["同 camera 真實 before/after PNG"]
  F --> H["重算同一 recipe；衍生 SHA 必須相符"]
  G --> I["API 預覽：只回 PNG / metadata"]
  H --> J["API 私有 bytes → PG/MinIO CAS 保存"]
```

只有 API 有權依使用者、team、asset、revision 與來源類型判斷 eligibility，禁止 URDF、Robot Library、他隊 asset、非 Image/Video→CAD GLB；Render 私有執行服務不具該資料庫權限。瀏覽器不取得 GLB bytes、Render API key、MinIO URL；必須經 API 完成短效 preview intent、apply 權限重驗與 revision CAS，原始資產直到原子保存成功前保持不變。保存後無使用者可見多版本歷史。

## 2. 私有 HTTP 合約（不新增公網路由）

所有 action 使用 `POST /api/render/v1/{action}`、私有單一 `X-API-Key`、僅 multipart `file`（一個 GLB）與 `options`（一個 JSON string）。啟用現有 `RENDER_REQUIRE_ASSET_INTEGRITY=1` 時，每個檔案 part 必須有 `X-Render-Asset-Bytes`（十進整數）及 `X-Render-Asset-SHA256`（小寫十六進制），與實際 payload 相符；`sourceSha256` 另須與 actual source SHA 相符。保留 V2.4 strict multipart、Content-Length、UTF-8、duplicate key、admission、egress、no-store 與 timeout 規則。傳輸 integrity error 503 必有 `X-Render-Reject-Reason: asset-integrity`；其他失敗不假造該標記。

| Action | options 額外欄位 | 回傳 |
|---|---|---|
| surface-cut-capability | `algorithm: surface-window-v1`, `sourceSha256` | JSON `{algorithm, sourceSha256, sourceFaces, boundsMinM, boundsMaxM}` |
| surface-cut-preview | 同上 + `cutterMinM`, `cutterMaxM`, `view` | JSON `{algorithm, sourceSha256, derivedSha256, cutterMinM, cutterMaxM, sourceFaces, resultFaces, anchorCompensationM, view, previewPng, sourcePreviewPng}` |
| surface-cut-derive | 同上 cutter（不能有 view）+ `expectedDerivedSha256` | 私有 `model/gltf-binary`，`X-GLB-SHA256`、`X-GLB-Source-SHA256`，只供 Backend 保存 |

兩張 base64 PNG 必須完整、同原始 camera、1000×700，各 ≤3MiB、合計 decoded ≤3.5MiB、JSON ≤5MiB。Front 下的淺開窗可能因背壁遮擋而完全沒有像素變化；ISO 斜角用於確認（review-only，與原 editor camera 一致），不可把 ISO 當作選區坐標。六方向的 authored camera axes 見下表；保留全精度 metres，mm 只做 UI 格式化，through 深度必須伸出實際 bounds，不能與面共面。衍生 `anchorCompensationM` 依原位置、軸向 scale 與 rotation 正確轉換。`expectedDerivedSha256` 是私有重算一致性檢查，不是 bearer、storage key 或可公開 token。

Authored camera mapping（Y up、正交投影）：

| Orthographic camera | Screen right | Screen up | Depth axis |
|---|---|---|---|
| front +Z | +X | +Y | Z |
| back -Z | -X | +Y | Z |
| right +X | -Z | +Y | X |
| left -X | +Z | +Y | X |
| top +Y | +X | -Z | Y |
| bottom -Y | -X | -Z | Y |

ISO 斜角 (1,0.7,1.4) 只供檢視；非選區座標。Capability 的 bounds 由真實引用頂點及 authored node transforms 計算，校驗實際 loader bounds 絕對誤差 1e-7 m；不支援 tangent、零面積、超出範圍或不一致未引用頂點範圍的來源。Through-cut 應在 ±20 m 允許範圍內將選區延伸超出兩端（建議 max(0.001m, 軸跨度的 1%)），共面接觸不視為刪面。

成功 JSON 維持 `code:0/message/data`；business validation HTTP 200/code422，invalid auth401，feature off404，body413／408，資源不可用503。Parent 除檢查 metadata schema、數字界限及 SHA 外，還檢查 GLB framing 與 PNG 完整性；不信任 child output filename/symlink。

## 3. 實測後的界限與部署

| 欄位 | V2.4 現行限制 |
|---|---|
| 開啟條件 | `GLB_SURFACE_EDIT=1` 且 Linux，finite cgroup memory ≥2GiB，`WORKER_MAX_INFLIGHT=1`；其他情況 404。預設關閉 |
| Source face | `GLB_SURFACE_MAX_FACES` default 1,000,000；只能部署端降低，絕對上限 1,000,000 |
| Derived face | ≤1,000,000（或較低 source cap 的 bounded growth），符合既有 exact renderer；超界拒絕，沒有暗中降面 |
| Boundary | 最多 25,000 crossing triangles；避免複雜裁切爆炸 |
| File | source/output 各 32MiB；body max 32MiB+32KiB multipart overhead |
| Texture | source unique decoded pixels ≤4,000,000；per-primitive expanded pixels ≤8,000,000；保留原始圖像 bytes |
| Cutter | 各軸 ±20m；最小尺寸 0.1mm；拒絕非有限數與退化 geometry |
| Child | One-shot, bounded RLIMIT_AS **2GiB**、CPU soft16/hard17秒、hard wall25秒、per-file40MiB、no core、清理 temp；原 worker admission/egress fence |

1.5GiB child address-space 初測的 1M 紋理模型 preview 503。單獨重現為 VTK Float64Array `std::bad_alloc`（配置記憶體 629,985 個 double 失敗），cgroup peak 682.5MiB、OOM=0：證據指向 virtual address-space limit，而非 physical 2GiB OOM。將 RLIMIT_AS 有界調整至 2GiB（物理 cgroup 仍2GiB）後，同 child 成功且 peak701MiB；以下完整 HTTP 重跑皆成功。

**安全邊界提醒：** 同 UID 子行程 + rlimit + env allowlist 不等同 OS sandbox；正式開啟前須部署獨立 surface worker/container 身份，無 PG/MinIO/SSO credential、最小權限、readonly root、禁止對外網路 egress、seccomp/AppArmor/公司安全 review 與目標環境驗證。主線維持預設關閉，2GiB/1CPU/單 native admission 為實測基準，不聲稱實際公司 K8s 已驗收；任何資源 gate 不可為 demo 放寬。

## 4. 獨立實驗證據（2026-12-24）

固定現有 Linux Render dependency image SHA `d9e941cbac90891936358ca0eb85bb3d1792e384c752545f7faf715f8f24d2dc`，掛載當前 feature source read-only。每個 case 使用獨立 container：1CPU、2GiB（memory+swap limit2GiB）、network none、no-new-privileges、cap drop ALL；實際 Uvicorn POST、per-part integrity 必開啟。下方 peak 包括 API server + 原生 child + 同容器測試 client/fixture generator，是保守 cgroup 觀測，不是單 process RSS。

| 來源 | 面數 source → result | capability / preview / derive (s) | cgroup peak | PNG實際變化 |
|---|---:|---:|---:|---:|
| 模擬機臺（舊 demo） | 312 → 342 | .370 / 1.122 / .421 | 347 MiB | 實際開窗 |
| 250k textured planes | 250,000 → 206,356 | .466 / 2.026 / .972 | 505 MiB | 31,416 px |
| 1M textured planes | 1,000,000 → 822,156 | 1.062 / 4.431 / 2.515 | 969 MiB | 31,416 px |
| 1M textured open cylinders | 1,000,000 → 948,058 | .938 / 4.479 / 2.290 | 1,014 MiB | 17,245 px |
| 17.18MiB synthetic machine surface | 999,698 → 852,296 | .933 / 4.406 / 2.310 | 800 MiB | 28,634 px |
| 1M + 4M pixels texture（2000×2000） | 1,000,000 → 822,156 | .998 / 4.520 / 2.637 | 1,115 MiB | 31,416 px |

每項成功均驗證 original SHA unchanged、material/texture image sha 不變、完整兩張 PNG、exact derived SHA、output face count、無 OOM/cgroup memory-limit event。250k planes 與 dense machine 在獨立重啟 containers 亦給出相同 recipe 的相同 SHA。最大 1M + 4M texture source 28.08MB，output 23.27MB。上述是 serial isolated capacity，不是多使用者 soak 或 target K8s SLA；1GiB 不開啟、建議2GiB。

三項額外實際負界限：1,004,004 source faces、26,000 overlapping boundary triangles、4,004,001 decoded texture pixels 均回 HTTP200/code422，source unchanged。實際 1GiB cgroup 即使 feature flag 開啟也判斷 disabled。低面數 HTTP smoke 還驗證錯 bearer401、unsupported solid route404、duplicate part、錯 digest/no-op/stale derivative 422；shallow front/after 0 changed pixels、ISO 14,172 changed pixels，證明 review camera 必要。所有測試容器退出並清理；未發布 image。

Windows 實際 VTK：4/4 本機 demo 同 camera 原始/裁切畫面，多 primitive 機臺312→342 faces、50,644 changed pixels；curved demo robot 2172→1998、12,551 pixels；兩份24-face 例子→60／56；source bytes、material 保持不變。幾何耗時7.9–60.1ms，不與 Linux cold endpoint 直接比較。Mandatory Render suite **247/247 pass, 0 skip**；Ruff src/tests 通過。原生 Linux HTTP 檢驗與 Windows tests 分開記錄，未宣稱正式 GPU 渲染驗收。

原始消毒後 evidence：`verification/surface-cut-dense-results-20261224.json`。完整可重現 harness：`benchmarks/surface_cut_http_study.py`、`benchmarks/surface_cut_dense_http_v25.py`（含 `--texture-size 2000`）、`benchmarks/glb_window_study.py`。測試 PNG 保留本機 ignored `.local`，沒有 source GLB 入庫。

## 5. Closed-solid cavity 是另一件事（研究，不提供產品功能）

Manifold3D optional offline experiment：單一 static primitive、closed orientable topology、uniform material/constant color、≤10,000 faces；拒絕 non-watertight、重疊 ambiguous shells、authored tangent/texture/normal/varying colour 等未支援情況。保留既有 exact weld/edge orientation/vertex link/closed volume/float32 reload guards；**一般 mesh self-intersection 驗證仍未完成**。重新執行 optional 13/13 tests（0.47s）；實際 VTK sphere（1280→1360，volume4.15274→3.26741m³）、cylinder（512→528，6.28066→5.35586m³）、一個模擬 cabinet component（12→32，.34776→.30756m³）三組同 camera PNG 有變化。這不是完整機臺，也不能假設任意 AI 生成 GLB 是 closed solid。可用 `python -m pytest benchmarks/test_glb_manifold_study.py` 額外執行已獨立核准的 optional dependency；不放進 production no-skip required tests、不安裝新 production dependency、不提供 solid API/UI。內部 cavity 完全封閉時外部看不到，不能冒充 surface-window 的實作。

## 整合驗收

見 [V2.4 最終 Render 整合驗收](verification/v24-integrated-render-20261224.md)及 [API V2.4 端到端驗證](https://github.com/CurrentTi1024/secure-3d-render-api/tree/main/docs/v2.4)。研究版本限制不再作為實際上限；不以本機驗收代替正式環境安全放行。
