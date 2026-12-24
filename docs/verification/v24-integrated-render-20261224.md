# V2.4 Render 整合驗收（2026-12-24）

基準 main `1255c56`，整合三份已獨立驗證的候選：`913f1f4` 原生渲染安全邊界審查、`fa6e616` 預設關閉的 GLB surface-window 剪裁，以及 `93a0769` 2GiB CPU 容量證據。三份合併無 Git 衝突，實際行為複核出一項需要協調的 texture budget：

- 獨立 audit 已對共享 texture 的逐 primitive 展開像素做保守計數；剪裁既有已驗證極限是 4M **唯一內嵌圖像像素**（兩個 primitive 共用，展開 8M）。整合版將兩個 budgets 分離；剪裁固定 4M unique / 8M expanded，非使用者傳入，generic Render 仍保持 32M unique / expanded。未取消安全檢查或私有 feature gate。

## 當前整合分支本機實測

- Windows pinned runtime：全套 **259/259 PASS，0 skip**，8.60s；Ruff PASS。
- 8 個實際 vendor URDF ZIP 逐一 articulate 與基準一致：Go2 398632/42/12、Kuka 8942/8/7、model 14758/8/7、OMX-F 113976/10/6、OMY-3M 367708/9/6、Open Manipulator X 81656/9/5、Panda 102759/13/8、xArm6+gripper 100890/15/7（faces/links/controls）。實際 native Go2、Panda exact frame 1000×700 RGBA 及 7 張 512×360 RGBA PNG 皆通過。
- 實際 1M face textured planes（2000×2000 圖像）來源 capability、裁切、output GLB 原生 reload：822156 faces，8000000 expanded image pixels，原始 SHA、貼圖內容不變；Windows 幾何階段 2.376 秒。
- 實際 1M face textured open cylinders，948058 faces，128 expanded pixels，原始 SHA、貼圖不變，output reload 通過；Windows 幾何階段 2.112 秒。
- 本機 dense 測試為合成幾何的本地直接演算法，不是假稱 Linux endpoint 或現場工廠機台；原獨立 Linux 實測 1CPU/2GiB 私有 HTTP 證據見 `docs/surface-cut.md`。後續本機聯合 gate 已通過，見下方最終驗證；正式公司環境仍待驗收。

## 不變部署限制

僅 Linux、finite cgroup ≥2GiB、單 native admission 且明確設定 `GLB_SURFACE_EDIT=1` 時有 private surface-window API；預設關閉。尚未完成強 OS 隔離與真實 Fab 素材驗收，不啟用正式 production。Manifold solid cavity 保持研究用途，無 production dependency、路由或 UI。

## 最終整合驗證

整合 runtime a425321（最終 main 4370415 僅再補可編輯 PPT 文件）；GitHub CI 51475198432 成功。本機實際 PG16/MinIO/Render 的 API 290/290 通過，Chromium 實際 Prompt Check、GLB 裁切均未取得模型 binary；詳細 [API V2.4 最終驗證](https://github.com/CurrentTi1024/secure-3d-render-api/tree/main/docs/v2.4)。1CPU/2GiB Linux 真實私有裁切的 1M textured planes/cylinders preview 4.475/4.542 s，derive 2.422/2.428 s；cgroup peak 1109.8/1138.2 MiB，無 OOM。未取得正式 Fab corpus/正式 GPU/K8s/provider/SSO，裁切安全 gate 維持 off。
