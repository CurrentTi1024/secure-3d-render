# 實體挖孔方案比較：Sculta v0.4.8 隔離實證

日期：2026-12-25。範圍：僅以合成 GLB 驗證替代方案，不改正式程式、不安裝系統軟體、不調整 Docker、不使用公司模型。

## 實驗結論

Sculta 可無 GPU 執行小型閉合實體的布林差集，但現行版本無法滿足本工作台的大型機台 GLB（50–100 萬面）及原始貼圖保留需求。暫不列入正式服務，優先改善既有 Manifold 幾何驗證瓶頸。Blender Exact 可作 CPU-only 對照候選，尚未實測。

| 案例 | 實際結果 |
|---|---|
| 12 面合成機台（2 種材質，原始 PNG） | 匯入再匯出成功，12 面、2 材質、PNG bytes SHA256 相同 |
| 矩形盲孔布林差集（0.6 × 0.4 × 0.6 盒體，偏移後與機台交疊） | 12 → 32 面；Sculta 報告 WT=ok、NM=0、B=0；體積 2.240 → 2.186 m³，差值 0.054 m³ |
| 同一機台布林差集後 GLB 結構 | 2 材質仍在，但 images 空、TEXCOORD_0 全部消失、baseColorTexture 消失；僅保留位置與重建法線及 PBR 基本色因子 |
| 外加 normal / metallic-roughness / occlusion maps 的同一合成機台 | 匯入 warning 三種 map 不保留；匯出 JSON 確認三種欄位遺失 |
| 204,160 面閉合索引球體（102,082 點；3,675,452 bytes） | 硬拒絶，錯誤 GLB exceeds max face budget (200000)，無輸出 |
| 首次 CLI wall elapsed（Windows，非正式資源限制） | 匯入匯出 0.071s、PBR 往返 0.060s、裁切 0.058s、超限拒絕 0.071s；小模型、含 process startup，**不可外推 Linux 1 CPU/2GiB 或五十萬面效能** |

## 可重現

官方來源：https://github.com/wrong-nebula/sculta/releases/tag/v0.4.8
官方 Windows archive：sculta-windows-x86_64.zip（5,962,221 bytes）
官方 GitHub release API metadata SHA256：f86616293c7c3f1fe27e65ee55e001e48e5a8409084b963e1b31cd2f562702dd
已下載檔案 digest 一致，CLI --version 為 sculta 0.4.8。
原始合成 fixture source.glb SHA256：c61a28c5230a3794087b53d14f12e51a343f7aa3bd176a8d46ad700e537e8dea；由既有 study checkout benchmarks/solid_prism_study.py 的 textured_cabinet(two_materials=True) 生成，非真實公司模型。

本資料夾含 source.glb、fixture.py、run_sculta_study.ps1、verify_glb.py、release.zip 及原始輸出。執行 run_sculta_study.ps1 即可使用現有已驗證套件與來源重現，不需要網路。每次在 GUID 子資料夾重新解壓，不覆蓋既有實驗，Start-Process timeout 15 秒。若缺少原 archive，可由上方官方 release 取得，執行前需比對 digest；無需安裝 npm 或 Rust。

```powershell
# 在獨立 scratch 資料夾執行
.\run_sculta_study.ps1 -Python 'C:\path\to\python.exe'
# runner 會生成 cli-results.json 及 glb-results.json
```

fixture.py 只使用 Python stdlib：依原機台 GLB JSON 將三個 PBR 貼圖欄位都指向已有 PNG，維持原始 BIN 不變，再建立 320×320 以極點唯一的經緯索引球體，並確保有向體積為正。verify_glb.py 解析 GLB header、JSON、BIN 記錄面數、材質圖層、UV/NORMAL 等 attribute、嵌入圖片 SHA256，核實試驗失敗不留輸出。

CLI 實際操作：
```text
p = load("source.glb")
p = load("pbr-maps.glb")
p = load("source.glb") | cut(box(0.6, 0.4, 0.6) | move(0,-0.4,0.7))
p = load("sphere-202k.glb")
sculta.exe eval --strict --out NAME.glb NAME.sculta
```

## 其他技術方案

- **Blender 無頭**：建模 Boolean Exact 使用 CPU，無需獨顯；不必呼叫 Blender Render，仍由既有 VTK 渲染。如果執行後續對照，固定版本、Linux 1CPU/2GiB 容器、無網路、同一 GLB 與刀具，分別測匯入/布林/匯出時間、cgroup memory peak、mesh 拓樸/體積及材質/UV/法線/原始貼圖。未安裝 Blender，未實測，不宣稱可靠或更快。官方：https://docs.blender.org/manual/en/5.0/modeling/modifiers/generate/booleans.html
- **Manifold C++**：目前平台已有研究驗證，避免更換 kernel 增加維護風險。優先使用受控的原生快速幾何檢查並保留精確疑難判定、來源 UV/material provenance，依 Linux 實測再評估上限。
- **boolmesh 純 Rust**：官方文件支援布林與插值 UV/normal 等附加資料，但輸入須閉合、無重疊。尚未驗證 GLB 完整 I/O、複雜高面數與 PBR 保留。https://docs.rs/crate/boolmesh/latest
- **Hullyeah 純 Rust**：適合獨立探索網格修復、LOD、降面、UV/PBR baking；GPU 為可選 Apple Metal baking 功能，不能無提示以 voxel remesh 或修復替換使用者原檔幾何。https://github.com/wrong-nebula/hullyeah

Sculta 官方 GLB 格式限制：https://github.com/wrong-nebula/sculta/blob/main/docs/reference/language-and-formats.md
以上實驗僅用公開工具與合成模型，不證明任何方案達 production 驗收。
