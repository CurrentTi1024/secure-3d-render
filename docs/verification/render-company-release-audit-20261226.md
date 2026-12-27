# 公司聯調修正分支：Render 發布審核（2026-12-26）

受測 runtime：fix/workshop-company-regressions `b3cce781eed26c27c4752f0c70be88c0ca74d73a`；未合併 main。Windows 原生 CPython 3.14、VTK 9.7.2、Mesa OSMesa llvmpipe；以既有 MinIO 與 py7zr 測試依賴重新執行 Render 完整 pytest（停用額外 plugin autoload、cache provider）：**347 通過、0 跳過、0 失敗，18.62s**。本次未接公司實際 SSO/AI、PG/MinIO 正式服務、GPU 或公司 K8s。前端與 API 的端對端結果另由各倉驗收。

## 功能與邊界

| 功能 | Render 驗證證據 | 限制／判定 |
|---|---|---|
| 七視角與抗鋸齒 | 實際 scene.compute preview-views + catalogQuality + interactionProxy；24 個公開廠商 ZIP（16 個交付包、8 個既有 fixture）共 168/168 張 RGBA PNG，全部 768×540、有完全不透明和部分透明邊緣，原始／繪製三角形數逐件相等，25.153s | 2× offline supersampling；極繁紋理超過 7 MiB base64 集合會降為 512×360，保留七視角；歷史預覽不自動重製。互動 frame 仍為 1000×700，未提高其 AA |
| URDF 與 GLB 連桿 | test_urdf_glb_visual、test_v2_native_acceptance；五個公開模型的實際關節變動及兩組合成 GLB 貼圖測試，49 張七向圖，均實際可見材質色；TM12S 76,862 面、7 網格、11 links、6 控制關節保持不變 | 僅 visual 參與繪圖，碰撞 STL 不會覆蓋 visual GLB；未攜帶 visual 的邏輯 link 不應有假網格。未知公司 URDF 包須原始檔驗收 |
| 材質保真 | DAE 本地 profile_COMMON diffuse RGB 綁定修正；顏色、外部參照拒絕解析、URDF 覆蓋優先由 test_urdf 驗證。TM12S 記憶體副本停用原本具名綠色覆蓋時恢復 10 種 diffuse 色 | 不等同於完整 DAE/OBJ 貼圖及 PBR；GLB 內含 RGB texture 與頂點顏色受支援，紋理 alpha、metallic/roughness 等不保證。詳見[品質驗證](catalog-seven-view-quality-20261225.md) |
| 量測、組裝與縮放 | test_render、test_assembly、test_v2_native_acceptance：相機可重現、遮蔽、校正、混合關節、選取／兩點實際表面尺寸；精確量測拒絕 proxy 路徑，預算不足不假造尺寸 | 稠密模型顯示 proxy 允許近似並回報三角形數；精確操作仍需通過其獨立預算。UI 的解碼原子換幀與拖曳提示由前端驗收；模型本身重疊面可能 z-fight |
| 檔案與資源限制 | test_sevenzip、test_v24_render_audit、test_scene_budget、test_boundary、test_ingress_integrity：32 MiB source、64 MiB scene、有限值、依賴路徑、ZIP/7z 安全、解碼／面／頂點／紋理預算、缺件明確拒絕 | 不執行 Xacro 或取外部 URI，不應以相似模型代替；最大 68 MiB multipart，預覽 JSON 最大 8 MiB。此次功能測試不是新的容量基準；2 GiB CPU 部署建議仍用既有[容量報告](render-2g-capacity-20261224.md) |
| 私有傳輸與來源保護 | test_internal_auth、test_private_transport、test_browser_gateway、test_ingress_integrity；X-API-Key、private/no-store、CRC/圖像形狀及資料預算、固定私有 binary 動作 | 外部公開 API 是否正確屏蔽 GLB/URDF 仍須 API/前端聯合測試；Render 與 PG/MinIO 隔離，不讓瀏覽器直接呼叫私有 Render |
| GLB 幾何切除 | test_surface_prism_v2、test_surface_cut_private：六向、矩形／橢圓／polygon、depth／through、UV/材質、preview hash 與 derive 重算校驗 | 投影柱狀切開和封閉實體內挖空是不同功能。後者仍是研究，不是上線產品/API，詳見[surface-cut](../surface-cut.md)與[柱狀裁切](../surface-prism-v2.md) |

圖檔位於受測 worktree 的 .local/seven-view-audit.png、.local/TM12S_DAE_Materials.png，為測試資料不提交。公司未知產品素材、供應商 callback、正式部署環境仍需分別驗收。
