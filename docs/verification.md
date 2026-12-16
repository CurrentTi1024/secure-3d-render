# 验证记录 · 2026-12-16

Windows，Python 3.14.2，VTK 9.7.2，NVIDIA RTX 4070 / OpenGL 4.5，Node 24。测试资产为代码生成的机台、标准手臂和尺寸基准块。未使用企业数据。

## 2026-12-16 · 原仓库联调与 75 组模拟

### P0 / P1 渲染与编辑

- Windows、Python 3.14、VTK 9.7.2、OSMesa llvmpipe，1000 × 700。单逻辑核复测预热 2 次、采样 4 次。5 件轻量场景旋转、选中、松手的中位数为 127、143、153 ms。5 件重贴图场景为 525、597、555 ms。小样本仅用于回归，完整基线见 [capacity.md](capacity.md)。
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

[新增纯 CPU 与 GPU 对照及并发测试](capacity.md)。下表是早期 RTX 4070 串行基线。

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
