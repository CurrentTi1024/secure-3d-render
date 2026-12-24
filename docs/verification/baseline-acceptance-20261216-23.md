# 歷史實測證據（2026-12-16～24，非現行設計）

下列為各日期、來源提交與當時測試版本的原始驗收紀錄，包含舊路徑/建議/未完成項目，僅用於追溯，不作現行契約或待辦。現行狀態見 [驗收索引](../verification.md)、[現行設計](../design.md) 及 [放行](../release-todo.md)。

# 验证记录 · 2026-12-16

## 2026-12-17 · 模块分层与编码检查

Windows 本机，Python 3.14、VTK CPU、Node 24、Chrome。两个 Python 服务的 ruff check src tests 与 ruff format --check src tests 通过。Render 执行 python -m pytest -q 通过 35 项。前端 Prettier、tsc --noEmit、Vite 构建、5 项 Node 单测和原型 Chrome 测试通过。python -m benchmarks.check_editor 通过 11 项 API 测试及宿主和编辑器流程，Starlette TestClient 仍有 httpx 弃用警告。python -m benchmarks.vendor_models benchmarks/fixtures 通过 8 包、58 个关节限位以及 OMY 与夹爪安装、开合、调姿、保存、重开。未复测 GPU、生产并发及企业网关。

## 2026-12-17 · 三仓主线整合与目录重构

R01–R12 目录迁移回归。Windows、VTK 9.7.2、Chrome，API 6b2fcdc、Frontend ae59c18、Render 基于 beb667c。python -m pytest -q 通过 35 项。python -m benchmarks.check_editor 通过 11 项 API 测试、React 17 宿主嵌入 React 18、上传错误、关节松手刷新、移动和保存重开。Starlette TestClient 仍有 httpx 弃用警告。python -m benchmarks.vendor_models benchmarks/fixtures 通过 8 包、58 关节及机台与夹爪组合。前端 TypeScript、Vite 构建、4 项手势与原型浏览器回归通过。修复首次进入单体目录尚未加载 revision 就上传导致的 409。真实企业服务和压力未复测。

Windows，Python 3.14.2，VTK 9.7.2，NVIDIA RTX 4070 / OpenGL 4.5，Node 24。测试资产为代码生成的机台、标准手臂和尺寸基准块。未使用企业数据。

## 2026-12-16 · 原仓库联调与 75 组模拟

### P0 / P1 渲染与编辑

- Windows、Python 3.14、VTK 9.7.2、OSMesa llvmpipe，1000 × 700。单逻辑核复测预热 2 次、采样 4 次。5 件轻量场景旋转、选中、松手的中位数为 127、143、153 ms。5 件重贴图场景为 525、597、555 ms。小样本仅用于回归，完整基线见 [capacity.md](../capacity.md)。
- Render 22 项通过。新增四色纹理 GLB 回读，检查正视全图和选中层的方向与通道。另测无身份调用、重复文件或实例、非法位姿、实例上限、输出字段、PNG 格式和 200 mm 量测。所有内部 HTTP 响应增加 private, no-store 和 nosniff。
- 原始 API 仓库 test_integration.py 5 项通过，含团队隔离、评委权限、量测及组合快照。使用临时 SQLite 与文件存储。Starlette TestClient 有一条 httpx 弃用提示。P3、P4 未扩展。

### P2 官网集成建议

本次用最小 React 17.0.2 宿主页通过同源 iframe 加载独立 React 18.3.1 编辑器。直接读取前端仓库的 src.tsx、Generate.tsx 和 handles.ts，通过测试专用依赖做类型检查与打包。原仓库依赖仍是 React 19.2.4。测试页面使用根路径 /api，生产部署需确认官网路由和网关身份传递。

Chrome 禁用 WebGL 后，宿主组件在操作编辑器前后都能更新。编辑器载入演示、正视切换、锁定手臂尺寸、右键平移与撤销均通过。拖动期间无新增 API 响应，观察到的 15 个 API 响应均为 JSON 或 PNG 并带 no-store。该检查没有验证真实官网、跨域策略、真实企业资产或截图防护。离线 prototype.html 自带合成几何，不能用于保密资产。

若官网直接合并源码，React 17 没有当前入口使用的 react-dom/client。建议保留独立构建和 iframe 边界。若必须合并组件，需要改造挂载入口并在官网工程内重新验证依赖、样式和事件。

### P5 固定到达率压测

每组 5 个实例，共用合成机台和手臂模型，使用不同实例 ID。每组在一个周期内发出一次选中和一次松手请求，按计划均匀发包，不等待前一次响应。每次检查返回实例及三张 PNG 的文件头。P95 从计划发出到读完并校验响应，排空时间指周期结束后仍需等待的时间。峰值内存取单个进程最高工作集。

| 单核 Worker | 75 组操作周期 | RPS | 成功 | P50 | P95 | 排空 | 峰值 MiB |
|---|---:|---:|---:|---:|---:|---:|---:|
| 2 | 50 s | 3 | 150/150 | 184 ms | 220 ms | 0 s | 317.3 |
| 2 | 5 s | 30 | 150/150 | 5,761 ms | 9,615 ms | 9.93 s | 330.9 |
| 6 | 5 s | 30 | 150/150 | 352 ms | 1,208 ms | 1.01 s | 299.6 |
| 6 复测一 | 5 s | 30 | 150/150 | 320 ms | 1,032 ms | 0.83 s | 300.1 |
| 6 复测二 | 5 s | 30 | 150/150 | 318 ms | 842 ms | 0.60 s | 302.3 |

**结论**　两个 Worker 适合先测分散操作。集中短峰时六个 Worker 三次均低于 2 秒，但仍有排队。建议在目标集群以六个单核 Worker 为起点进行长测。这里只测回环 HTTP 渲染，未包含 75 个真实登录会话、连续预览、业务 API、对象存储、远程网络、浏览器解码或 K8s 限额，不能据此承诺持续 30 RPS。

### 复测命令

在 Render 根目录执行。三个原仓库同级，前端已按锁文件安装 npm 依赖，本机有 Chrome、Node 24 和 README 所述的 Mesa。使用独立测试环境，按实际可用逻辑核调整编号。

```powershell
$py = (Resolve-Path .venv\Scripts\python.exe).Path
& $py -m pip install -e '.[test]' -r ..\secure-3d-render-api\requirements.txt
& .\benchmarks\device.ps1 cpu
& $py -m pytest -q
& $py -m benchmarks.bench_http --cpus 2 8 --teams 75 --case 5 --cycles 50 5
& $py -m benchmarks.bench_http --cpus 0 2 4 6 8 10 --teams 75 --case 5 --cycles 5 5 5
npm.cmd install --prefix .local/host17 --ignore-scripts react@17.0.2 react-dom@17.0.2
npm.cmd install --prefix .local/react18 --ignore-scripts react@18.3.1 react-dom@18.3.1 @types/react@18.3.33 @types/react-dom@18.3.7
& $py -m benchmarks.check_editor
```

## 早期测试记录

[新增纯 CPU 与 GPU 对照及并发测试](../capacity.md)。下表是早期 RTX 4070 串行基线。

| 实例数 | 三角面 | 中位耗时 ms | 最大 ms | 平均进程 CPU ms |
|---:|---:|---:|---:|---:|
| 1 | 312 | 64.7 | 72.4 | 68.8 |
| 2 | 2484 | 84.0 | 92.1 | 87.5 |
| 5 | 5280 | 152.2 | 171.7 | 162.5 |
| 10 | 12420 | 261.4 | 277.1 | 273.4 |
| 20 | 24840 | 478.0 | 529.5 | 503.1 |

bench.py 每档预热 1 次、串行计时 10 次。每次解析 1–2 份内存 GLB、实例化场景、生成 1000×700 全图/背景/选中层与 PNG Base64。排除 HTTP、MinIO 和数据库。模型为低面数合成件，不能据此承诺 75 组或无 GPU 性能。

- Render 5 项通过。相机视角回传与重新拾取、校准重复性、旋转组合回读、外链与异常输入、遮挡拾取与 Alpha 图层。
- API 5 项通过，含旋转预览不写入、与正式渲染一致。真实 Worker 与本地对象存储，200 mm 基准返回 200 mm，另测权限、锁尺寸、重名、过期请求、撤销重做、组合与六视图。AI 测试替换上游 HTTP，覆盖图文任务、错误 Mask、重复同步不重复入库。Starlette 测试客户端有一条 httpx 弃用警告。
- React 类型检查、生产构建和 Node 4 项手势测试通过。桌面 Google Chrome 独立场景验证左键旋转仅修改手臂角度（R4→R5），右键单击无菜单且无写入，Esc 恢复视图操作。滚轮缩放、环视与单击空白取消已在前一版验证。
- 右键拖动通过 Node 模拟前端指针事件，连接真实本机 API 和 Render。正视图拖动 30、20 像素，视图平移使相机中心变化 −90、60、0 mm，场景版本不变。移动手臂时位移方向相反，拖动零请求，松手只写一次，其他实例不变。Chrome 实测见本页上方更新。
- 早期桌面 Chrome 测试覆盖撤销与两点量测，510.044 mm 仅作交互记录。早期独立 headless 脚本因 Crashpad 启动失败，现已通过上方兼容性测试验证禁用 WebGL 的浏览器。

## 本机 CPU 切换

编辑器 5178 经 API 8924 请求 Render 8923。启动日志为 vtkOSOpenGLRenderWindow 和 llvmpipe (LLVM 20.1.8, 256 bits)。同一场景切换前后状态一致，桌面 Chrome 等轴测、正视图均成功。CPU Worker 上 5 项 API 测试通过。

## URDF 与设备脚本复测

CPU 模式 Render 13 项、真实本机 CPU Worker 配合 API 6 项、Node 手势 4 项通过，TypeScript 与 Vite 构建通过。覆盖 STL/OBJ 包、坐标与关节原点、异常输入、上传归档、校准、组合和模拟文本生成返回 URDF。Windows 临时目录过长时，pytest 使用独立短路径作为 --basetemp。测试使用本地文件存储。上游 AI 为模拟响应。新设备脚本已核验 llvmpipe 与 NVIDIA RTX 4070，双进程 HTTP 短测返回 6 帧。重新对比已有 15 对全图，结果与容量报告一致。

## 尚未验收

当前为可运行的本机集成版本。开发存储为 SQLite 与本地私有目录，正式 PostgreSQL、MinIO、网关、真实模型推理服务未联调。标准库仅有演示件，真实目录待定。视频只截取关键帧。六视图首访懒生成，未做发布前预热。没有后台导出队列、完整审计水印、对象与数据库跨服务故障补偿或正式上线配置。所有组合快照锁定尺寸。拖动层无法模拟实时遮挡。

Linux Docker 引擎未运行，K8s CPU、真实 SAM 高面数资产、并发及稳定性尚未验收。上线前按 design.md 的指标复测并验证越权、出口隔离和故障恢复。

## 2026-12-16 · 分支与独立原型补录

以下为先前会话在云端 Linux 的记录，未在本次文档提交时重跑。与上面的 Windows 本机基线分开看，测试数量不跨版本相加。

| 范围 | 环境与样例 | 结果与限制 |
|---|---|---|
| R02、R07、R10 轻量副本 | Render 7844d7d、API 31d0c76、Frontend 3e0fe1b，VTK 9.7.2，EGL llvmpipe | Render 18 项、API 7 项、前端手势 4 项通过，构建成功。合成球 81,920 → 20,480 面，单帧中位数 132.5 → 53.8 ms。未覆盖真实 SAM 和目标集群 |
| R05–R07、R10 独立 Motion Lab | Chromium、WebGL 和服务端 VTK，合成手臂 URDF + STL、夹爪及 GLB 场景 | 同一组点两版均为 830.1 mm。验证滑杆、静态和可动工具切换。样例测值一致仅验证两种实现的一致性。新版尺寸与交付规则未验收 |

## 新需求验收清单（均待三仓集成复测）

| 用例 | 操作与预期 |
|---|---|
| V01 · R01–R02 | 从视频选帧、修正掩膜、重建和文字生成各入库一次。重复同步不重复建档。缺 STL、外部引用和无效关节树返回明确错误 |
| V02 · R03–R04 | 分别尝试缩放库手臂、机器狗、夹爪、含库件组合，以及直接调用 API。均不得改变实物尺寸。换视角和调姿后重测 |
| V03 · R04 | 生成 GLB、URDF 和带关节件逐个执行需求中的 100 × 60 × 40 mm 用例。核对校准值、重新加载、关节轴与安装点。拒绝零、负数及非有限值 |
| V04 · R05–R06 | 调节 J2，验证基座固定、腕部与已挂接工具跟随。测试越界、固定关节、机器狗左右腿独立性、夹指 mimic、静态工具隐藏开合 |
| V05 · R07 | 用已知距离的两个模型表面点比较两种模式和完整模型。验证遮挡、空白点、过期 revision，记录误差与标定依据 |
| V06 · R08 | 关闭后恢复草稿，核对角度、偏移、比例和层级。提交后修改草稿，已交结果不变。Q2 明确后用目标 CAD 软件回读尺寸、层级与姿态 |
| V07 · R09 | 验证跨项目访问、评委写入及未授权导出被拒绝。保护模式检查 Network 和缓存无原模型、降面副本、下载链接或依赖包 |
| V08 · R10 | 从干净工作目录按仓库说明启动两版。记录目标机 CPU/GPU、驱动、资产规模、网络、P95、失败率和内存。分开报告 75 组短峰和持续负载 |

后续每次追加日期、需求与用例、三个仓库的适用版本、运行地点、命令、输入样例、预期与实测、通过或失败及未覆盖项。证据链接不得包含凭据或受限资产。

## 2026-12-16 · 评审原型复验（R01–R05、R07–R08、R11–R12）

[Frontend 8cf4da5](https://github.com/CurrentTi1024/secure-3d-render-frontend/commit/8cf4da5c256d2c96a00b9f9c7a17a65655503035) 已回读，目录树 4589b495fa8a30a4fa92def0dffb9171687b50b9 与测试版本一致。Windows、Chrome 无头模式、playwright-core。本机使用已安装依赖执行 node prototype.test.cjs。换机检出该提交，安装 Chrome，执行 npm ci 后运行同一命令。测试限定于独立临时浏览器上下文。

| 测试 | 结果 | 限制 |
|---|---|---|
| checkWorkspace | 通过。生成入口、模拟队列、确认、搜索、卡片、9 项分页与末页边界、任务详情返回保留页码、四种弹窗关闭、跨库添加、右拖及 Shift 备用、全屏、导航 | 用注入样例验证分页，不代表网络节省量；未覆盖用户浏览器扩展 |
| checkSave | 通过。点选、移动、旋转、两点拾取、单档与组装保存、尺寸与 J2 重开、撤销重做、放弃、源档不变 | 合成几何和 localStorage，未接入正式 API |
| checkViews | 通过。七个视角得到不同图像、滚轮、适应、复制、删除、预览与重开 | 不证明真实工程几何精度 |
| 布局抽查 | 1440、1024、768 像素宽时模型列表首屏所在页面均为 9 项，无整页横向溢出 | 桌面 Chrome。窄屏按列重排，允许纵向滚动 |

本机另用合成 GLB 机台与 MotionLab URDF 解析数据调用 VTK，拾取、100 mm 基准量测、两机器人状态独立、组合 JSON 重读与派生 GLB 包围尺寸验证通过。该实验脚本仅在本机，待 T02/T06 转为仓库内测试。

### 正式开发追加验收

- V11：9、10、18、19 项及空页，搜索与筛选，任务确认和废弃竞态，鉴权缓存，统计当页小图请求、字节数、命中率和 VTK 调用数。
- V12：两次引用同一模型，只改一个实例。松开关节只提交一次帧请求，保存前持久化无变化。保存后重开与导出一致，验证 409、崩溃回退、旧版本、父子安装、多关节 URDF、锁定件、跨团队和只读发布。

## 2026-12-17 · 三仓正式开发分支首轮

Render feat/workshop-scene（85e99f2 + 7844d7d 及本轮实现），API 1ccf74e，前端 e472992，交互参考 8cf4da5。Windows 本机 Python 3.14、VTK 9.7.2、Mesa llvmpipe、Node 24、Chrome 禁用 WebGL。使用合成数据和一次性目录。

| 范围 | 实测 | 证据与边界 |
|---|---|---|
| R02–R07 Render | 28 passed | tests/test_assembly.py 验证混合 GLB、URDF、独立实例、分支、mimic、越界、循环、150×80×60 mm、J2 旋转及挂接工具中心、导出回读。含 PR #1 回归 |
| R01、R04、R08–R09、R11–R12 API | 9 passed | test_agent.py 模拟 HTTP 返回，真实本机 Worker；重复同步与确认、互斥废弃及清理。test_integration.py 测 0/9/10/18/19 和空页、版本冲突、候选回滚、父版本保存后画面一致、评委读写限制。Starlette TestClient 有 httpx 弃用提示 |
| 前端 | TypeScript、Vite 生产构建通过，4 个手势用例通过 | React 18.3.1。studio.test.mjs 上传合成 URDF，J2 拖动 0 请求、释放 1 帧，七视角、右拖、保存前版本不变、重开关节值一致。仅 JSON/PNG |
| R03、R09 官网最小宿主 | 通过 | host_compat.mjs 以 React 17.0.2 iframe 挂载 React 18，验证宿主仍能更新、库件尺寸锁、右拖、撤销与 no-store。未覆盖企业官网 |

复测时将三个开发分支检出为同级仓库。按 README 准备 Render 与 API 依赖和 Windows Mesa，确保 CPU Worker 健康检查显示 llvmpipe。前端安装依赖，Render 的 .local/host17、.local/react18 依赖按本页上文准备，或设 WORKSHOP_HOST_DEPS 指向包含这两个目录的路径。

```powershell
# Frontend
npm.cmd ci
node node_modules/typescript/bin/tsc --noEmit
node node_modules/vite/bin/vite.js build
npm test
# Render，使用已安装依赖的 Python
python -m pytest -q --tb=short
python -m benchmarks.check_editor
```

最后一条启动隔离 Worker、API、宿主与 Vite，并执行 9 个 API 用例及两条 Chrome 流程。测试计数不重复相加。真实模型、双模式同场景对照、企业集成、稳定性与负载测试仍见 progress.md。此前容量数据只代表历史版本。

## 2026-12-17 · 真实 URDF 回归 R02–R07、R10、R12

分支 feat/workshop-scene。Render 基线 1fc06fa 上的兼容改动，API 552be17、前端 bb749be。Windows 本机、Chrome 禁 WebGL、VTK 9.7.2 CPU llvmpipe，真实 Worker、本地 SQLite 和私有对象目录。三组上游 148 个文件已按 Git blob 校验。首轮文件位于本机 .local/real，后续已将公开包和许可纳入开发分支 benchmarks/fixtures。

- [ROBOTIS](https://github.com/ROBOTIS-GIT/open_manipulator/tree/1938884c7697fb3e9e5aefaea307f5b570dd6fa0) 提供 OpenMANIPULATOR-X、OMX-F、OMY-3M。
- [Unitree](https://github.com/unitreerobotics/unitree_ros/tree/42af0795621533717003885bdcbe1c88266a1ce4) 提供 Go2。
- [Bullet](https://github.com/bulletphysics/bullet3/tree/d3afe76132fc76b0f9b2359cbaef47a3766e7fbb) 提供 KUKA iiwa、LWR、Panda、xArm6 带夹爪的仿真样例。后三个品牌的原厂版本可能不同。

修复前 4/8 通过导入和 GLB 回读。Go2 缺 DAE 支持，iiwa 与 Panda 在 OBJ 指令校验处失败，LWR 缺少引用的命名材质。修复后同一批原始模型 8/8 通过。公司内部报错文件尚未提供。

| 样例 | visual 格式 | 独立关节 | 上传至小图 | 添加入场首帧 | 七视角中位数 | 单次调姿 |
|---|---|---:|---:|---:|---:|---:|
| OpenMANIPULATOR-X | STL | 5 | 1366 | 303 | 238 | 261 |
| KUKA iiwa | OBJ | 7 | 334 | 128 | 118 | 109 |
| KUKA LWR | STL | 7 | 300 | 109 | 101 | 86 |
| OMX-F | STL | 6 | 1366 | 298 | 266 | 264 |
| Franka Panda | OBJ | 8 | 1364 | 297 | 299 | 272 |
| xArm6 + 夹爪 | STL | 7 | 1365 | 295 | 264 | 273 |
| Go2 | DAE | 12 | 1955 | 745 | 735 | 846 |
| OMY-3M | STL | 6 | 4032 | 755 | 738 | 748 |

时间单位 ms。上传含列表刷新与小图解码，帧耗时从浏览器发起操作至图像解码完成，含本机网络与自动化开销。每个模型单轮、每视角一次，不能当作 P95 或并发容量。先前未缓存网格时 Panda、Go2、OMY-3M 单次调姿分别为 619、1061、1008 ms，两轮只作观察。

每个包走浏览器上传、缩略图、详情、添加、七个不同视图、选中状态右拖、左拖旋转、首个关节拖动、滚轮缩放、Esc 后右拖平移、可见像素拾取实例与 link、两点量测。检查移动前后相机中心与 span 不变、画面像素有变化、量测距离为正。58 个独立关节均通过原 XML 上下界对照、上下界到达、各越界 1e-5 拒绝。逐个关节限位在服务端验证，浏览器每个模型抽测一个滑杆。真实件量测尚无计量基准。

组合用例通过。合成机台 + Robot Library 中锁尺寸的 OMY-3M + 从 xArm6 公开描述提取的夹爪。通过本机 HTTP 测试替身响应 Text to CAD 请求，进入任务中心、预览、确认保存、挂到 link6、夹爪开合、J2 调姿、保存与重开，清单及挂载一致。测试覆盖生成服务接口，企业模型生成质量未测。

回归共 33 项 Render、9 项 API、4 项前端手势，Chrome 单体与组合、React 17 宿主隔离、TypeScript、Vite 生产构建均通过。API 保留 Starlette TestClient 的 httpx 弃用警告。

三个同级仓库检出对应开发分支，准备上文所述 CPU 环境后，从 Render 根目录运行。首次获取公开样例需要访问 raw.githubusercontent.com，已有完整本机包可跳过首行。

```powershell
python -m benchmarks.vendor_fixtures .local/real --download
python -m benchmarks.vendor_fixtures .local/real
python -m benchmarks.vendor_models .local/real
python -m pytest -q --tb=short
python -m benchmarks.check_editor
```

首次按 Git 树与 curl 获取，随后用 vendor_fixtures 在独立空目录联网重新获取，8 个 ZIP 的 148 个文件全部通过校验。


## 2026-12-17 · D14–D15 返回协议及远程测试包

Render feat/workshop-scene、API 47be5d2、Frontend 343ee21。新协议实测 11 项 API 通过，覆盖成功、HTTP 200 下的业务 403/404/409/415/422/503、HTTP 401 和路由 HTTP 404。Chrome 上传缺失网格的 URDF，校验返回 HTTP 200、code=422，界面显示相同的英文 message。真实网关 502 尚未在企业环境注入。内部 Worker 继续返回原协议。

在 Windows 本机运行上一节的 pytest、benchmarks.check_editor，33 个 Render 用例、React 17 宿主及正式编辑器通过。前端 tsc、Vite build、4 个手势用例、node prototype.test.cjs 通过。原型源文件与测试脚本的 Git 对象分别为 e09eccfb 和 de88536b，与指定评审版本一致。API 测试仍有 Starlette TestClient 的 httpx 弃用提示。

本轮直接使用仓库内 8 个 ZIP，共 148 个源文件，以下命令无需从厂商重新下载。8 个模型逐个通过，58 个关节边界通过，机台、OMY 机械臂和模拟 Text to CAD 返回的 xArm 夹爪完成组装、调姿及重开。

```powershell
python -m benchmarks.vendor_fixtures benchmarks/fixtures
python -m benchmarks.vendor_models benchmarks/fixtures
```

### 2026-12-17 T02–T04、T06 静态 DAE 补测

Windows CPU，Render feat/workshop-scene 基线 87efdcb，API 47be5d2，Frontend 343ee21。python -m pytest -q --tb=short 共 35 项通过。合成 DAE 覆盖辅助线与三角带、三角扇混用，多段起始绕序、面积与法向、非法索引和过短序列。python -m benchmarks.vendor_models benchmarks/fixtures 通过 8 包、58 关节端点、缩略图及七视角，机台、OMY 和模拟 Text2CAD 夹爪安装、开合、J2、保存重开通过。厂内原包与真实 Agent 待验，公开样例回归不代表包含新增图元。

## 2026-12-18：V2 本地端到端与容量摸底

Windows、VTK CPU（Mesa llvmpipe）、独立真实 API 和 Render 进程；PostgreSQL 16 和使用显式受信 CA 的私有 HTTPS MinIO 运行于本机 Docker。两者均绑定随机环回端口，验收结束清理临时容器；真实 AI 与企业网关不在本次范围，改用本机确定性生成适配和测试入口。三个服务单独运行，前端使用正式构建产物。

| 基线 | 实测 |
|---|---|
| Scene / API / Frontend | 45 项真实 VTK、15 项真实 worker API、9 项前端单测，类型检查和构建通过；离线原型 100/100 场景为脚本，不是真人试用 |
| 三仓 HTTP | 合成照片→掩膜→六向 PNG；文字→带关节 URDF；原 ID 失败重试（产生 2 次供应端请求）、废弃结果、标尺校准、两点量测、四实例双臂组装与工具安装、并行重复保存、旧 revision 冲突、软删除保留历史固定版本、独立 API 进程读回 PG + MinIO 结果 |
| 角色与模型保护 | 拒绝错误网关凭证、跨项目读取和评委写入。Chrome 与 Edge 在 WebGL 禁用时重开持久化组装、旋转并接收真实 VTK PNG；实际从 Text to CAD 提交、更新任务、点看六向 PNG 并保存到模型库，未收到源模型下载或存储链接。模拟首次已接单但回包断线，重提使用相同请求 ID，返回同一个任务 |
| 整体 API 混合短测 | 单机 3 RPS × 10s：30/30，p95 61.7 ms；8 RPS × 10s：80/80，p95 63.8 ms。75 个独立项目各一次目录读取，约 30 RPS，75/75，p95 37.1 ms |
| Render 单进程摸底 | 3 RPS 重复五实例，21/21，p95 83.7 ms。75 同时请求时 8 成功、67 明确返回 503；成功请求 p95 699.2 ms。过载时健康探针 10/10，p95 394.1 ms；峰值后恢复。8 个六向任务 p95 108.3 ms |

不能根据目录吞吐量声称支持 75 组同时编辑。压测仅用于可重复的本机基线，未覆盖长稳、真实 AI 延迟、正式数据和资源配额、K8s 多副本、数据库故障切换。需要部署前针对这些因素独立设验收线。

本轮逐屏复刻、20 轮独立审查和复测结论见 [发布审查记录](baseline-release-review-20261218.md)。当前 Scene 对仓库已有 8 个公开 URDF ZIP 复测：148 个文件哈希一致、58 个独立关节端点及越界拒绝通过；实际 Worker 对每个包返回 native rig 元数据及可用 GLB。未导入或发布厂内样例。

### 2026-12-20 · Robot Library 离线兼容性验证

Render main 559a473，API main 29b8691。本地工作目录 D:\Work\llxie\RobotLibrary-20261220。运行 test.py、joints.py、api_test.py、api_last.py、Open.cmd --test。使用本机 Python 3.14、VTK 9.7.2、回环 API、临时 SQLite 和文件存储。87 个 ZIP 通过上传、关节调姿、单件保存、重开及像素输出一致性检查。518 个独立控制量验证上下限、越界拒绝与中间姿态变换。包数含同型号不同来源。UR16e 原始 DAE 有零顶点几何，移除空节点的派生包通过。单独 STL 及 URDF 引用 GLB 均被拒绝。未测公司私有包、正式网页、生产存储、实机或碰撞精度。样本、索引和独立查看器仅留在本机。后续需核实内部 GLB 引用方式及材料授权。


## 2026-12-21：全链路发布验收

[關鍵技術鏈路](../technical-pipeline.md)｜[20 项专项审查](baseline-release-review-20261221.md)｜[百万面容量与复测方式](../capacity.md)

### 真实 Robot Library 资产

| 验证层 | 结果 | 环境与边界 |
|---|---|---|
| 真实 HTTP 上传、元数据、首张 PNG | **220/220**，原有 87、新增 133；上传 p50/p95 **0.77/2.90 s**，首张 PNG **0.18/0.60 s** | API → 原生 VTK llvmpipe，单机逐包，不是并发 SLA |
| API 关节调姿、保存、重开 | 抽测 30 组，29 组可见运动且恢复同一 PNG；EPick 真空状态只改没有 visual 的 link，像素不变符合原始模型 | 不是所有可编辑关节都有可见几何；不代表实机运动 |
| 手臂原生渲染 | **184/184** 转换、模型姿态与复画成功；其中 3 款覆盖 17 个轴逐轴移动并精确复位 | CPU 与 RTX 都验证；1000×700 CPU 姿态更新 p50/p95 131/315 ms，KR810 最慢 968 ms |
| 夹爪／末端、灵巧手、四足 Worker | **36/36** 能转档并出图；34 有可见动作，DH3 无独立控制，EPick 状态不可见 | 这 36 个与上面的 184 个合计 220，不是额外的 HTTP 样本 |
| 实际网页 | 独立隔离后端的 Chrome 核对 7z+关节、ZIP/7z+GLB visual 与六向 PNG、英寸/毫米校准保存、延迟帧接棒、筛选/权限、组装与报名导引 | 用真实 API/PNG；生成调用用可控替身。不会送出正式报名 |

真实可绘制的三角面（按可见网格实例计，不按文件大小估算）：184 个手臂 p50/p95 **69,999／191,468**，最大 **363,316**（Kassow KR810）。其余较重的手臂为 Techman TM16（230,352）、FANUC R-2000（227,434）、Techman TM5-700（219,714）与 TM16X（212,150）。15 个末端最小 11,470／中位 34,794／最大 271,825；7 个灵巧手 7,672／162,834／493,166；14 个四足 8,948／221,260／787,407。最大者分别为 Schunk EGK40、Wonik Allegro V5、Unitree B1。

36 个非手臂样本（每姿态 3 次，1000×700 CPU）：姿态请求 p50/p95 分别为末端 **103/482 ms**、灵巧手 **263/750 ms**、四足 **392/1090 ms**。Unitree B1 约 78.7 万面，最慢样本 **1286 ms**。它们是本机混合复杂度的观察，不可用样本最大值承诺生产 SLA。

未通过或未纳入：部分候选素材存在负 scale、浮动根关节、不可三角化 COLLADA、多档包展开超过 64 MiB、关节数值不合法或几何超限。DH AG95 的供应商模型另含 1 m 模拟底座，可能影响边界框；不得静默删改。通过技术验证不代表授权可公开上架，厂商资产与逐包原始证据只留在本机。

### 持久化与负载

本机 Docker PostgreSQL 16 与私有 HTTPS MinIO 已验证：多团队隔离、只回传受保护 PNG、重启 API 后读回版本与草稿。轻量业务流短测：3 RPS **30/30**、p95 **71.5 ms**；8 RPS **80/80**、p95 **73.4 ms**；75 个不同团队的目录查询约 30 RPS、p95 **38.9 ms**。以上负载不是 75 组同时拖曳，也不是 220 个真实模型或百万面并发渲染。

最终回归：Scene 共 71 项（63 项原生基线、3 项清洁室样图分割、2 项文档 URDF 真算图、3 项离线降面），API 含真实 VTK 与连接器测试 48 项通过；任务来源、模型名、分页、活动数与团队隔离合约另以 Docker PostgreSQL 16 验证。真实前端经 Chrome／Edge + Docker PostgreSQL／私有 TLS MinIO 跑通读取已存组装、旋转、保留原任务 ID、关节、六向、软删和版本，浏览器无几何下发。Chrome 实际数据另核对 Image/Video＋已储存＋模型名切换到 Text 时保留交集条件；手机和 RTL 筛选、快切旧响应由浏览器场景验证。工作台逐项点开四步入口，离线原型 15 步完整播放、前一步复现。生产 SSO、真实生成供应端、正式报名写入、碰撞/实机物理和 K8s 长稳未纳入本轮。

## 2026-12-22：R11 页面网址回归

- 旧版在 Windows 预览地址对 `/` 和 `/api/access` 返回 200，但直接请求 `/tasks` 返回 404。前端原先用 React tab 状态切页，测试网关也只查找实物静态档案；旧点击流程验收没有覆盖地址栏、直达和重新整理。
- Linux 隔离环境：Scene `python -m pytest -q -p no:cacheprovider` 通过 87 项（含 16 项实际 HTTP 网关路由检查）；API 使用真实 VTK EGL／Mesa llvmpipe worker、临时储存和本机测试身份运行全套，53 项通过，保留一条 Starlette TestClient 弃用提示。
- Chromium 加载正式 Vite 产物，经 Scene 预览网关、真实 API 与 VTK 验证页面切换、前进／后退、刷新、任务与已保存编辑器深链接，以及 API 与静态资源 404。独立前端夹具另覆盖根路径、子路径、管理员拒绝和离开未保存组装；这不是正式官网验证。
- 不能用这批结果替代官网实际 Ingress、SSO、PostgreSQL／MinIO 部署压力、目标 K8s 或正式发布管线验收。

## 2026-12-22：Robot Library 選型與分頁

- Windows 獨立 Docker PostgreSQL／私人 TLS MinIO、真實 CPU VTK 執行 `python -m benchmarks.verify_library_taxonomy` 通過。授權管理員可上傳合成 URDF ZIP 並增改清除參考連結；普通 editor 或其他專案拒絕寫入。廠商選項依分類變動；六個視角各回 PNG。既有模型版本和 MinIO 原始 ZIP 位元未改。容器已清理，正式網站未連線。
- Linux 隔離 worker 驗收 API 完整測試：55 項通過，包括相容的每頁 9／18／36、管理授權、跨專案、名稱搜尋、目錄版本與參考連結。
- Chromium 的前端回歸覆蓋分類／廠商聯動、改變每頁筆數、六視角放大與雙向滾輪、管理參考連結與撤權、編輯器按廠商獨立載入、舊搜尋回應丟棄，以及窄螢幕與 RTL。這些 UI 回歸使用隔離回應；真實儲存與算圖另由上一項 Windows 環境驗證。Text to CAD 的短「描述」已驗 18 個語系，仍可以不填尺寸。
- 官網 Layout、SSO 與生產資源仍須依[官網整合指南](../workshop-website-integration.md)聯調。

## 2026-12-22 Render POST 候選版

雲端 Linux CPU：VTK 9.7.3、EGL/Mesa llvmpipe（LLVM 19.1.7）。`ruff check src tests` 通過；`python -m pytest -q -rs` 88 項通過（5.48 秒）。暫時 Uvicorn loopback 實測 POST readiness、拒絕 GET、未授權回 401、GLB 原始 binary 及實際 PNG frame。未驗目標部署 OSMesa、長時間負載或正式上游。

## 2026-12-23 · Render V2.3 具體驗收（Windows）

- 本機分支 feat/workshop-production-v23、基線 bbe16413。Windows Python 3.12.14、VTK 9.7.3；本次機器 Intel Core i5-12400F (6 physical/12 logical cores), 31.82 GiB RAM，顯卡 NVIDIA RTX 4070 12282 MiB，driver 610.88（本次 CPU 壓測未使用 GPU）。測試命令 python -B -m pytest -q -p no:cacheprovider --tb=short（PYTHONPATH = repo src + 本次隔離依賴），python -B -m ruff check src tests。
- 97 項 regression（含 9 項 V2.3 新測試），最終 7.83 秒，lint 通過。新增 canonical path/GET health/demo gate、重複 JSON key／NaN／未知欄位、實際 body 超／少於 Content-Length、場景 aggregate 及多餘 asset、非對稱六方向。彩色標記透過實際 VTK PNG 像素重心驗證每個方向的投影排序。原有 88 項涵蓋 GLB/URDF/ZIP/7z、關節、量測、拖移局部軸、排程／取消／背壓等。Windows 獨立測試首次退出時有 WGL thread teardown crash，修正測試資源於 owning thread finalize 後完整 suite clean exit。
- 實際 Uvicorn localhost、RENDER_DEVICE=cpu，WORKER_MAX_INFLIGHT=1，LP_NUM_THREADS=1，VTK_SMP_MAX_THREADS=1。VTK readiness 實際回 llvmpipe。真實 HTTP 200 mm 兩點量測、六張 512×360 PNG、非 local demo 拒絕均通過。單次 synthetic dense GLB HTTP frame（不是多次採樣統計、不是正式集群容量）：

| 可見場景面數 | 唯一 GLB | 實例 | HTTP wall | worker CPU core-s | frame 後 RSS | process lifetime peak working set | 結果 |
|---:|---:|---:|---:|---:|---:|---:|---|
| 999,698 | 17.18 MiB | 1 | 1181.2 ms | 1.047 | 400.5 MiB | 502.8 MiB | code0 |
| 1,500,000 | 8.60 MiB | 3（同模型） | 695.2 ms | 0.719 | 356.2 MiB | 502.8 MiB | code0 |
| 1,999,396 | 17.18 MiB | 2（同模型） | 309.6 ms | 0.266 | 364.4 MiB | 502.8 MiB | code422，按場景限制拒絕 |

- 本輪未做新 GPU 實測、正式 K8s 4 Pod 限流/長時間 soak/RSS 上限、不同獨立重型模型並發、真實模型供應商完整資料、官網 SSO、正式 MinIO/PG、AI 供應端與瀏覽器整體聯調。因而不承諾 CPU 上線 SLA，保留正式整合及壓測門檻。本次未推送遠端。


### V2.3 Docker CPU 容器驗收（同日）

- 本機 Docker Desktop Linux engine，建置 Dockerfile 最終版本（source commit 96db224），Python 3.12 Bookworm slim base digest sha256:632b142d1919e68b62ff253ce73cec78dc0ea7ae7809f096f50e36311ac3d0b2；Mesa libosmesa6、VTK 9.7.3，直接 Python 依賴版本釘定。docker build --pull=false -t workshop-render:v2.3-local . 成功。
- 本機 image sha256:3fe2d9dd09d0b64701c10991c9dc08de526b04f89f83a0ee17bbc32d47625981，332,816,140 bytes，UID:GID=10001:10001。唯一臨時容器以 1 CPU / 1024 MiB、read-only root filesystem、256 MiB tmpfs /tmp、cap-drop ALL、no-new-privileges、127.0.0.1 動態埠與一次性測試 WORKER_TOKEN 啟動。
- GET /health 回 llvmpipe 且 ready=true；private Bearer 不正確回 401，production demo 回 404，實際 HTTP 兩點量測回 200 mm，六張 512×360 PNG 經 Pillow 解碼驗證。只停止此次測試啟動的容器；本機 image 保留，未推送遠端 registry。
- 這是容器啟動和決策性小場景 smoke，不是 1 CPU/1GiB 長壓完整性能上限。上線仍需批准 base digest、lock transitive hashes／掃描 SBOM/security、正式 K8s network policy 與 target capacity。

### Adaptive scene capacity, actual local CPU evidence (2026-12-23)

Initial default-three-inflight load at 4 RPS caused 3/4 Docker 1GiB containers OOM; changed default to one. Four actual 1 CPU/1GiB workers at 2 RPS 24/24, p95 1.108 s, 3 RPS 34/36 +2 controlled 503, 4 RPS 25/48 +23 controlled 503, no OOM/disconnect. These are local short runs, not target Kubernetes SLA. See benchmark report for environment and source hashes.

| Original scene / display | cold frame | warm frames | cgroup peak | exact |
|---|---:|---:|---:|---|
| 1,499,912 single / 750,000 | 6.308s | p95 0.933s | 607 MiB | 422 |
| 1,999,396 two distinct / <=1M | 7.414s | 1.076 / 1.097s | 521 MiB | 422 |
| 2,999,094 three shared / <=1M | 4.568s | 0.544 / 0.585s | 423 MiB | 422 |

Six-preview cold/warm: 1.5M source 6.543 / ~1.187s; 2 distinct 8.660 / 1.561 / 1.791s; 3 shared 5.134 / 1.093 / 1.319s. Actual benchmark image precedes final stable salience/error-message refinements; same test fixture class and resource guards. Warm locality is process-local, not 4-pod guarantee. 40,792,916-byte valid 1.28M textured GLB (2048² RGB PNG + UV) clean 422 production at 32MiB; disposable diagnostic override 48MiB cold 5.427s/warm 1.397s, cgroup552MiB/HWM752MiB. Does not prove safe for general 40MiB, multi-model or high-texture inputs; keep original cap.

Existing official public vendor archive exact native articulation/6 PNGs tested on Windows Intel i5-12400F/VTK9.7.3 CPU:

| Model | archive bytes | visible triangles | links | controls |
|---|---:|---:|---:|---:|
| AgileX Nero | 11767297 | 256485 | 9 | 7 |
| Unitree B1 quadruped | 11225274 | 787407 | 36 | 12 |
| Unitree G1 humanoid | 9134034 | 430059 | 41 | 31 |
| DOBOT ME6 | 6958233 | 368132 | 8 | 6 |
| AgileX gripper | 1663860 | 40928 | 4 | 1 |
| REVO2 left dexterous hand | 3642996 | 160700 | 22 | 6 |

All rendered exact (`approximate:false`). Five front images changed after first joint move; gripper front unchanged but prismatic 0→0.08 m changed three link transforms 0.04/0.04/0.08 m and left/right/top/bottom PNGs. Actual combined B1+G1 (1,217,466 visible triangles) returned explicit protected floor capacity error, without silently simplifying. Vendor sample not a complete catalog certification.
- Clean final Dockerfile base dependency installation succeeded after adding apt retries; final source-only rebuild image sha256:5fe11af510cd1d13888dce7fe58f49738716a2af278a4ceb92d2f5ae1c019de5 (336208892 bytes). Nonroot UID:GID 10001:10001 and default capacity 1 verified with 1CPU/1GiB read-only container. No registry push.


### V2.4 protected seven-view preview verification (2026-12-24)

Windows local Python 3.12.14 / VTK 9.7.3, synthetic assets, actual offscreen rasters and ASGI HTTP path: complete Render suite **158 passed in 7.68s**. Tested mathematically equal-axis orthographic projection and camera center/up/span; actual colored asymmetric marker pixel order in each of seven images; exact old six PNG byte equivalence for mixed multi-node articulated URDF+GLB scenes, seven distinct images with iso affected by joint movement; image dimensions/alpha, GLB protection, legacy editor size and iso camera; shared preview semaphore with independent pool capacity; private Bearer, POST-only, integrity assertions and retry marker, strict asset-reference membership, scoped proxy option and oversized response rejection. No Docker, Kubernetes load or production GPU test was run as part of this local verification. Do not interpret the earlier V2.3 capacity results as measured V2.4 seven-view capacity.

**Subsequent local Linux gate (2026-12-24)**: exact runtime source `772dd440c7ac073d7075c4863dde74170da33a5d`, read-only source bind into existing `workshop-render:v23-mixed-opt-local` image (ID 48247a7b1a3c), non-root, 1 CPU / 2 GiB, network disabled, bounded tmpfs, Mesa llvmpipe LLVM 15.0.6 / vtkOSOpenGLRenderWindow. Local pure-Python test dependencies (including pytest shim) copied into disposable tmpfs; full Linux suite **158 passed in 11.03s**, no skips.

Actual Uvicorn, localhost HTTP with strict per-part SHA-256/length assertions, asymmetric marker GLB and articulated arm ZIP + gripper URDF, scoped proxy: six response 29,331 bytes; seven 35,188 bytes, all old six PNGs exactly byte-equal; all seven distinct, genuine 512×360 RGBA PNGs with visible geometry. After joint changes seven response 35,604 bytes and iso PNG changed. Wrong manifest yielded HTTP 503 with integrity rejection marker; extra referenced payload yielded HTTP 200/code422; unauthenticated POST 401, GET 405, declared 69 MiB body 413. Same private image-only result and `Cache-Control: private, no-store`. Clean process termination and disposable container removal confirmed. Tiny synthetic smoke timings are not capacity certification; no release image build or target Kubernetes capacity test in this gate.

### V2.5 isolated GLB surface cut (2026-12-24)

Independent feature branch based on V2.4 main 1255c56. Actual Linux private HTTP capability, paired protected PNG preview, and deterministic exact derive passed on 1M-face textured planes, curved surfaces and 999,698-face synthetic machine under 1CPU/2GiB; edge cap and 1GiB gate fail closed. Required Windows 247/247, optional solid research 13/13 separately. See [current contract and evidence](../surface-cut.md). Default disabled; no main merge or claim of production qualification; closed-solid cavity remains research only.
