# Secure 3D Render

## 目录与入口

Render 入口为 src/workshop_render/main.py。geometry/ 负责 GLB、URDF、网格解析、轻量化和装配，renderer.py 负责 VTK 出图。tests/ 为回归测试，benchmarks/ 为性能与跨仓联调工具，docs/ 为三仓共享规格。

Robotic Workshop 复赛的静态 3D 编辑器渲染服务。浏览器发送视角、位姿和拾取坐标，业务 API 从私有存储读取模型，Render 返回 PNG 图层及量测结果。导入后的模型和组合文件只在服务端流转。

**试点建议**　先用两个单核 CPU Worker 验证轻量模型，限制拖动预览频率。5 件轻量场景每秒 8 次编辑请求的 P95 为 220 ms，10 件时升到 7.53 s。高面数贴图模型需要单独验证，当前数据不足以承诺 75 组并发。

**75 组短峰复测**　5 件场景、30 RPS、5 秒窗口，2 个单核 Worker 的 P95 为 9.615 秒，6 个单核 Worker 三轮为 0.842–1.208 秒。[查看压测范围与 React 17/18 联调结果](docs/verification.md)。

[架构与约束](docs/design.md) · [完整压测表](docs/capacity.md) · [联调记录](docs/verification.md)

## 1. 本机配置与复测

Windows PowerShell，在 Render 仓库根目录执行。实测 i5-12400F、RTX 4070、Python 3.14.2、VTK 9.7.2、Node 24。安装项目后使用模块命令，避免迁移至 `src/` 后找不到包。

```powershell
python -m venv .venv
$py = (Resolve-Path .venv\Scripts\python.exe).Path
& $py -m pip install -e '.[test]'
```

| 模式 | 准备 | 如何确认 |
|---|---|---|
| CPU | 将 osmesa.dll、zlib.dll、zstd.dll 放到 .local/mesa/。本机取自 conda-forge win-64 的 mesalib 25.0.5、libzlib 1.3.2、zstd 1.6.0 的 Library/bin。Linux 需 libOSMesa | RENDER_DEVICE=cpu，启动时强制检查 vtkOSOpenGLRenderWindow 和 llvmpipe |
| GPU | 安装支持 OpenGL 的显卡驱动。脚本清除 CPU 强制选项 | RENDER_DEVICE=auto 由系统选卡。检查启动日志中的 NVIDIA 显卡名称，单看 /health 返回 auto 无法确认 GPU |

[设备脚本](benchmarks/device.ps1) 只修改当前终端环境，将 Mesa、VTK、OpenBLAS 和 OpenMP 线程数都设为 1。切换设备须重启 Python 进程。下列 4、2、8 是逻辑 CPU 编号，按本机可用核调整，CPU 和 GPU 对照保持同一编号。

```powershell
& .\benchmarks\device.ps1 cpu
& $py -m pytest -q
& $py -m benchmarks.bench_capacity --cpu 4 --expect llvmpipe --out .local/cpu
& $py -m benchmarks.bench_capacity --cpu 4 --expect llvmpipe --cases texture --samples 10 --out .local/cpu
& $py -m benchmarks.bench_http --cpus 2 8 --plan 5:8:edit 10:3:edit 10:8:edit
& $py -m benchmarks.bench_http --cpus 2 8 --plan 5:5:preview 5:15:preview proxy:3:edit
& $py -m benchmarks.bench_http --cpus 6 10 --seconds 10 --plan texture:3:edit

& .\benchmarks\device.ps1 gpu
& $py -m benchmarks.bench_capacity --cpu 4 --expect NVIDIA --out .local/gpu
& $py -m benchmarks.bench_capacity --cpu 4 --expect NVIDIA --cases texture --samples 10 --out .local/gpu
& $py -m benchmarks.compare_frames .local/cpu .local/gpu
```

### 启动完整编辑器

三个仓库同级时使用下列路径。若 API 和前端在其他目录，只需改前两行。默认端口为前端 5178 → API 8920 → Render 8921。本机此前使用 5178 → 8924 → 8923，切换时同步修改两个端口变量。仅限本机演示，使用未设置 DATABASE_URL 和 MINIO_ENDPOINT 的终端。

```powershell
$api = (Resolve-Path ..\secure-3d-render-api).Path
$web = (Resolve-Path ..\secure-3d-render-frontend).Path
& $py -m pip install -r "$api\requirements.txt"
$env:LOCAL_DEMO = '1'
$env:WORKER_TOKEN = & $py -c "import secrets; print(secrets.token_hex(32))"
$env:WORKSHOP_API_PORT = '8920'
$renderPort = 8921
$env:RENDER_URL = "http://127.0.0.1:$renderPort"
& .\benchmarks\device.ps1 cpu   # 使用显卡时将 cpu 改为 gpu
$renderProcess = Start-Process $py -ArgumentList "-m uvicorn --app-dir src workshop_render.main:app --host 127.0.0.1 --port $renderPort" -RedirectStandardError "$PWD\render.log" -WindowStyle Hidden -PassThru
$apiProcess = Start-Process $py -WorkingDirectory $api -ArgumentList "-m uvicorn --app-dir src workshop_api.main:app --host 127.0.0.1 --port $env:WORKSHOP_API_PORT" -WindowStyle Hidden -PassThru
for ($i = 0; $i -lt 30; $i++) {
    if ($renderProcess.HasExited -or (Select-String -Quiet -Path .\render.log -Pattern 'Application startup complete')) { break }
    Start-Sleep -Seconds 1
}
Get-Content .\render.log -Tail 8
Invoke-RestMethod "$env:RENDER_URL/health" -Method Get
Push-Location $web
try {
    npm.cmd ci
    npm.cmd run dev -- --host 127.0.0.1 --port 5178
} finally {
    Pop-Location
    Stop-Process -InputObject $apiProcess,$renderProcess
}
```

## 2. 对照实验与结果

2026-12-16 本机合成数据，输出 1000 × 700。实验 1、2 使用同一批场景和视角。每种操作预热 2 次，采样 20 次，重贴图组采样 10 次。实验 3、4 使用两个单核 CPU 进程，按固定速率轮询发送请求，从计划发送计到读完 JSON，包含排队和本机 HTTP，不含业务 API、MinIO、跨厂网络和浏览器解码。

### 实验 1 · 换 GPU 能加快哪些操作？

固定逻辑核、线程数和场景，仅切换 OpenGL 后端。旋转只出一张图，选中和松手需生成全图、背景及选中层，分开测能看出不同交互的收益。每格为 **CPU / RTX 4070 中位耗时（ms）**，含 GLB 解析、组装、绘制和 PNG 编码。

| 场景 | 三角面 | 旋转预览 | 点击选中 | 松手重绘 |
|---|---:|---:|---:|---:|
| 2 件 | 2,484 | 86 / 62 | 111 / 76 | 112 / 85 |
| 5 件 | 5,280 | 137 / 126 | 155 / 156 | 165 / 206 |
| 10 件 | 12,420 | 229 / 223 | 300 / 266 | 247 / 244 |
| 5 件高面数 | 86,888 | 192 / 200 | 214 / 176 | 225 / 214 |
| 5 件高面数 + 2048² 贴图 | 332,648 | 622 / 612 | 660 / 632 | 734 / 470 |

重贴图松手重绘耗时下降约 36%，旋转预览只下降约 2%。GPU 收益随操作变化。解析、组装、编码仍占时间，需分阶段计时才能定位瓶颈。

### 实验 2 · CPU 是否牺牲画质？

每个场景取三种操作各一张完整画面，按相同相机逐像素配对。透明度大于零的区域用于比较轮廓，双方共同前景用于比较颜色，避免大面积透明背景稀释误差。

**15 对画面轮廓 IoU 均为 1.000000，单对前景 RGB 平均绝对误差最高 0.215 / 255。** 这些样本轮廓一致，仍需用真实 SAM 资产验证透明和复杂材质。

### 实验 3 · 两个 CPU Worker 何时开始排队？

固定模型提高请求率，再固定请求率增加实例数，区分操作频率和场景复杂度的影响。每档 12 秒，编辑请求为选中和松手各半。RPS 为整个池每秒请求数。

| 对照条件 | 变化 | P95 | 停发后排空时间 |
|---|---|---|---|
| 10 件，编辑 | 3 → 8 RPS | 387 → 7,530 ms | 0.03 → 7.35 s |
| 8 RPS，编辑 | 5 → 10 件 | 220 → 7,530 ms | 0.03 → 7.35 s |
| 5 件，旋转预览 | 5 → 15 RPS | 184 → 2,867 ms | 0 → 2.97 s |

即使轻量场景也会被连续预览拖慢。建议每人最多保留一个在途预览，忙时优先处理松手、量测和保存。75 组报名不能直接换算成 75 RPS。

### 实验 4 · 轻量编辑副本是否值得做？

固定 5 件、3 RPS 和编辑动作，对比两种模型预算，评估同时减少三角面和贴图尺寸的综合收益。两组为独立合成样本，无法拆分单项贡献，也未验证真实减面误差。

| 模型预算 | 测试窗口 | P95 | 较高的单进程峰值内存 |
|---|---:|---:|---:|
| 332,648 面、2048² 贴图 | 10 s | 9,094 ms | 1,803 MiB |
| 86,888 面、512² 贴图 | 12 s | 527 ms | 537 MiB |

优先验证轻量副本用于交互，原模型用于最终量测和导出。现已实现自动生成，以上历史压测仍为独立样本。完整 14 档共 1,104 次请求，详见[原始统计与限制](docs/capacity.md)。

### GLB 和 URDF 交互副本

部署顺序为 Render → API → 前端。URDF 或 ZIP 先按零关节位姿转换成完整静态 GLB，再与直接上传及 AI 生成的 GLB 共用入库检查。校准后重新生成。内部 inspect 的 options 加入 interactionProxy=true，成功时额外返回 Base64 proxy、originalFaces、proxyFaces。单独调用 urdf 仍返回完整 GLB。已有资产未批量回填。

每个至少 4,096 面的网格按位置、UV 和顶点色合并重复点，用 VTK DecimatePro 尝试删除 75% 的面，保留拓扑和边界点。纹理最长边限制为 512。副本重新解析后，若体积未减小、面数不一致或包围盒任一端偏移超过最长边的 0.5%，则不用副本。包围盒检查不能保证局部精度。仅拖动旋转和环视用副本，松手、点选、量测、尺寸校准、六视图及提交使用完整模型。

Linux EGL llvmpipe、VTK 9.7.2 合成球体单例，2048² 纯色贴图，固定等轴测，预热 1 次后取 10 次解析和渲染中位数。81,920 → 20,480 面，1,820,388 → 453,944 字节，132.5 → 53.8 ms，轮廓 IoU 0.9996。生成耗时约 397 ms。未计网络、存储及并发，真实 SAM 和机械件仍需验证。

## 3. MinIO 如何存储

业务 API 管理对象，Render 只处理请求里的字节。正式模式预建私有桶，配置 MINIO_ENDPOINT（主机和端口，HTTPS）、MINIO_BUCKET、MINIO_ACCESS_KEY、MINIO_SECRET_KEY 和 DATABASE_URL。默认桶为 `robotic-workshop`。本机演示未配置外部存储时，使用 API 的 `DATA_ROOT`（默认 `.local`）和 SQLite，目录对应相同对象键。

以下路径相对桶根，示例前缀为 `2027/team01/`。资产 ID 和组合 ID 由服务生成，名称可修改，项目归属由数据库中的 `年份/团队/项目` 管理。对象键不含项目名。

| 对象键 | 何时写入 | 用途 |
|---|---|---|
| `2027/team01/assets/{asset_id}/model.glb` | 上传、生成或校准 | 当前可编辑的静态模型，校准时覆盖 |
| `2027/team01/assets/{asset_id}/interaction.glb` | 入库或校准时按需生成 | 拖动预览，缺失或摘要不符回退原模型 |
| `2027/team01/assets/{asset_id}/source.urdf` | 输入为独立 URDF | 保留含基本几何体的原始描述 |
| `2027/team01/assets/{asset_id}/source.zip` | 输入为 URDF 依赖包 | 原样保存唯一 URDF 及其引用的 STL、OBJ、静态 DAE 或 PLY，保留相对路径 |
| `2027/team01/assets/{asset_id}/previews/{version}-{view}.png` | 首次请求对应视图 | 按版本缓存，尺寸更新后使用新版本 |
| `2027/team01/assemblies/{assembly_id}/model.glb` | 提交组合 | 独立静态快照，后续修改草稿不改变该文件 |
| `2027/team01/assemblies/{assembly_id}/previews/{version}-{view}.png` | 首次查看组合 | 评委和展示页读取的图片 |

### 为什么 URDF、Mesh 和 GLB 都可能需要保留？

以机械臂为例，URDF 写明底座和连杆怎样连接、关节坐标和轴向，`<mesh filename="meshes/link1.stl"/>` 只指向形状文件。缺少 STL 就无法还原这根连杆的外形。单独留下 STL 又会丢失它装在哪个关节上的信息。

| 输入 | 实际保留 | 原因 |
|---|---|---|
| 自包含 GLB | model.glb | 已含网格，直接渲染，无需再拆一份 Mesh |
| 只用 box、sphere、cylinder 的 URDF | source.urdf + model.glb | 基本形状由参数定义，无外部 Mesh |
| 引用 Mesh 的 URDF | source.zip + model.glb | ZIP 保存可重建的源文件，GLB 供日常预览、拾取和组装。包内网格无需另存一份 |

当前转换只取零关节位移的 visual，将 ROS Z 向上转换为 glTF Y 向上。静态 GLB 无法可靠恢复关节、惯性或碰撞定义。原始包可供后续重新转换和核对，仍需独立验证仿真可用性。当前不支持 Xacro、DAE、外链或 URDF 纹理，单次源文件上限 32 MiB。

### 修改尺寸或重复使用时会存几份？

- 同一资产放入场景多次，只新增实例 ID、位置和旋转。移动或旋转不复制模型。
- 校准更新当前 GLB 和数据库版本，保留 URDF 源文件、源摘要和原始尺寸。若从原始 URDF 重建，需要按当前尺寸重新应用校准。直接上传的 GLB 当前没有独立原档备份。
- 提交会另存组合 GLB，数据库记录各实例引用、位姿和资产版本。业务版本号不会自动保留历次 GLB，若要回滚需另行配置桶版本管理或不可变对象键。
- 浏览器通过业务 API 获取画面。模型转换、缩放、导出均由内部带 Bearer 认证的 Render 接口执行。正式 PostgreSQL、MinIO 和网关联调仍待验证。

## 模块边界与提交前检查

HTTP 边界在 main.py，VTK 设备配置、预热和驱动检查在 runtime.py。scene.py 负责实例校验、组装、出图与导出，geometry/ 处理格式和运动学。几何模块不得依赖 FastAPI 路由。

使用 python -m pip install -e ".[test]" 安装开发依赖。提交前执行 ruff check src tests、ruff format --check src tests 和 python -m pytest -q。Ruff 检查导入顺序、未定义名称和基本风格。测试所需环境见本仓库说明，完整联调从 Render 执行 python -m benchmarks.check_editor。


### V2.3 private sync

Business endpoints are private POST /api/v1/render/{action} with the independent service Bearer. Use internal GET /health for readiness after VTK warm-up. The old business paths are not mounted. Only set LOCAL_DEMO=1 for explicitly isolated synthetic demos. Production API/PG contracts are maintained in the API repository. See [V2.3 design](docs/design.md) and [actual Windows acceptance](docs/verification.md).

### Build private CPU service

Build from the repository root: docker build -t workshop-render:v2.3-local .
The Dockerfile uses Python 3.12 Bookworm slim, Mesa OSMesa/llvmpipe, pinned
direct Python dependencies, one native GL context per process and non-root UID
10001. It contains no API/auth secret. Inject a strong WORKER_TOKEN as a runtime
secret (never image build argument), keep LOCAL_DEMO unset in production, and
use GET /health as an internal readiness probe. A production release must pin
the approved base digest and dependency transitive hashes, verify supply chain
artifacts and CPU/RSS quotas, and place the service behind a private network policy.
