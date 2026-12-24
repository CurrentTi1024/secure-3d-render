# 纯 CPU 渲染容量实测 · 2026-12-16

**歷史測量／研究證據，非現行規格與放行狀態。** 請參閱 [V2.4 現行設計](design.md)、[最終驗收索引](verification.md)。
**建议先用 2 个单核 Render Pod 做试点，前提是使用轻量编辑模型并限制预览请求。** 先按整个渲染池持续 3 RPS、短峰 5 RPS 验证。轻量场景的 8 RPS 可作为扩容测试目标。暂缓申请渲染 GPU。本机编辑服务已切换为 llvmpipe。

## 本机单进程对照

i5-12400F，Windows，Python 3.14.2，VTK 9.7.2，1000×700。两个进程分别绑定同一个逻辑核。每次运行核验实际驱动，CPU 为 OSMesa 25.0.5 / llvmpipe LLVM 20.1.8，GPU 为 NVIDIA RTX 4070。各操作预热 2 次、采样 20 次，texture 采样 10 次。下表每格为纯 CPU / RTX 的中位毫秒数，包含读取内存 GLB、组装、绘制和 PNG 编码，不含 HTTP。

| 合成场景 | 总三角面 | 旋转预览 | 点击选中 | 松手重绘 |
|---|---:|---:|---:|---:|
| 2 个实例 | 2,484 | 86 / 62 | 111 / 76 | 112 / 85 |
| 5 个实例 | 5,280 | 137 / 126 | 155 / 156 | 165 / 206 |
| 10 个实例 | 12,420 | 229 / 223 | 300 / 266 | 247 / 244 |
| dense，5 个实例 | 86,888 | 192 / 200 | 214 / 176 | 225 / 214 |
| texture，5 个实例 | 332,648 | 622 / 612 | 660 / 632 | 734 / 470 |

预览只出一张图，选中和松手出整体、背景、选中层三张。15 对取样全图的前景轮廓 IoU 均为 1，前景 RGB 平均绝对误差最高 0.215 / 255。CPU 模式下 5 项渲染测试通过。GPU 在部分操作有帮助，但无法消除每次请求的解析、组装、贴图解码和编码开销。

## 两个单核 CPU Worker 的 HTTP 压测

本机回环 HTTP 轮询分发，每个进程固定一个不同逻辑核。均匀发包，从计划发送到读完 JSON 计时，含排队、GLB 上传和 PNG 返回。共 1104 次请求，均返回画面。不含业务 API、数据库、MinIO、跨厂网络、前端解码和 K8s 节流。每档 12 秒，texture 10 秒，proxy 混合 30 秒。部分测试组在独立核上同时运行，短测受冷启动和系统调度影响。

- edit 为选中和松手各半，preview 为纯旋转预览，mix 为两次预览配一次编辑。负载为固定到达率，浏览器自身的在途请求限制会影响真实流量。
- dense 用细分球替换一个实例。texture 使用约 19.8 MB 的细分球和随机 2048² 贴图。proxy 为单独合成的 86,888 面、512² 贴图对照，球体 GLB 约 2.6 MB。尚未实现真实资产自动减面。
- 延迟单位为毫秒。排空为发包窗口结束后的剩余等待秒数。内存为两进程中较高的累计工作集峰值，单位 MiB，包含同一组之前的档位。

| 场景 | 操作 | RPS | 请求 | P50 | P95 | 最大 | 排空 | 内存 |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| 10 | edit | 3 | 36 | 326 | 387 | 393 | 0.03 | 654 |
| 10 | edit | 8 | 96 | 5303 | **7530** | 7597 | 7.35 | 654 |
| 2 | edit | 8 | 96 | 123 | 190 | 212 | 0 | 285 |
| 5 | edit | 3 | 36 | 178 | 253 | 290 | 0 | 296 |
| 5 | edit | 8 | 96 | 176 | 220 | 313 | 0.03 | 315 |
| 5 | mix | 8 | 96 | 185 | 533 | 713 | 0.04 | 317 |
| 5 | preview | 5 | 60 | 157 | 184 | 229 | 0 | 298 |
| 5 | preview | 15 | 180 | 1542 | **2867** | 3102 | 2.97 | 654 |
| dense | edit | 3 | 36 | 246 | 314 | 373 | 0 | 475 |
| dense | edit | 8 | 96 | 468 | 1360 | 1767 | 0.98 | 654 |
| proxy | edit | 3 | 36 | 303 | 527 | 573 | 0 | 537 |
| proxy | edit | 5 | 60 | 279 | 325 | 402 | 0.05 | 671 |
| proxy | mix | 5 | 150 | 245 | 300 | 421 | 0.04 | 833 |
| texture | edit | 3 | 30 | 4896 | **9094** | 9745 | 7.14 | 1803 |

## 部署判断

- 75 组按 10 人同时编辑、每 8 秒选中和松手各一次，基础负载 2.5 RPS。5 人持续拖动可能再增加约 14.3 RPS。每人最多 1 个在途预览，仍需服务端合并过期请求，忙时先停旋转预览，保留松手、量测和保存。平移继续使用前端透明层。
- 建议每个 Render Pod 一个进程，CPU request / limit 先用 500m / 1，内存 1 / 2 Gi。两 Pod 合计只预留 1 核，压测使用的是最多 2 核，繁忙集群若需保证峰值则每 Pod 预留 1 核。大资产单进程已接近 2 Gi，不宜按此配置直接开放原档编辑。
- 服务端保留原始资产，轻量副本用于交互。标定、最终量测和导出使用原模型，验证简化误差后再上线。先测试减少重复解析，再决定是否需要 GPU。真实 SAM 模型、生产环境端到端 P95、30 分钟峰值和 4 小时稳定性尚未验收。

## 复测

先按 [README](../README.md) 安装可编辑包与测试依赖。Windows 让测试进程能找到 osmesa.dll、zlib.dll、zstd.dll，Linux 需提供 libOSMesa。只在测试终端设置 VTK_DEFAULT_OPENGL_WINDOW=vtkOSOpenGLRenderWindow、GALLIUM_DRIVER=llvmpipe、LIBGL_ALWAYS_SOFTWARE=1，LP_NUM_THREADS、VTK_SMP_MAX_THREADS、OPENBLAS_NUM_THREADS、OMP_NUM_THREADS 均为 1。按实际允许的 CPU 编号替换参数。GPU 对照在干净终端运行，保留相同线程限制和 CPU 绑定，改用 --expect NVIDIA。

```shell
python -m benchmarks.bench_capacity --cpu 4 --expect llvmpipe
python -m benchmarks.bench_capacity --cpu 4 --expect llvmpipe --cases texture --samples 10
python -m benchmarks.bench_http --cpus 2 8 --plan 2:8:edit 5:3:edit 5:8:edit dense:3:edit dense:8:edit 5:15:preview 10:3:edit 10:8:edit
python -m benchmarks.bench_http --cpus 6 10 --seconds 10 --plan texture:3:edit
python -m benchmarks.bench_http --cpus 2 8 --plan proxy:3:edit proxy:5:edit
python -m benchmarks.bench_http --cpus 0 6 --plan 5:5:preview 5:8:mix
python -m benchmarks.bench_http --cpus 2 8 --seconds 30 --plan proxy:5:mix
```


## 2026-12-21：百万面 CPU / GPU 对照

75 组复赛的 4 Pod 估算、降面预算和试跑门槛见[复赛容量规划](competition-capacity.md)。

机器：Intel Core i5-12400F（6 核／12 线程），约 32 GB RAM（31.82 GiB 可见），RTX 4070 12 GB（驱动 610.88），Windows 11 Pro 10.0.26300，Python 3.14.2，VTK 9.7.2。CPU 实测是 VTK OSMesa / llvmpipe（LLVM 20.1.8，单线程）；GPU 是 VTK 原生 Win32 OpenGL，实际 renderer 标识为 NVIDIA RTX 4070。不是把「默认后端」当作 GPU。

| 合成输入 | 软件 CPU 帧耗时 | RTX 4070 帧耗时 |
|---|---:|---:|
| 99,458 三角面 | 142–221 ms | 115–130 ms |
| 500,000 三角面 | 537–552 ms | 442–462 ms |
| 999,698 三角面，实际 GLB 约 17.18 MiB | **1202–1534 ms** | **773–849 ms** |
| 3 × 500,000 面的共享网格实例 | 858–939 ms | 404–426 ms |
| 2 × 999,698 面 | 拒绝：场景超限 | 拒绝：场景超限 |

同一机器、每案例两次预热后的进程内采样；未锁定其它负载，区间不是置信区间或 p95。共享网格的结果不能外推到三个独立模型；几何空间分布、遮挡、纹理、缓存和编码都可能改变耗时。每模型 100 万面、整个场景 150 万面的上限独立于设备。基于不同构造的轻几何套件，实际 20 MiB／32 MiB 上传约 621／742 ms，40 MiB 声明长度在读取请求体前返回 HTTP 413；这只隔离验证上传字节限制（32 MiB），不是 40 MiB 百万面可渲染的证据。

**建议**：CPU 部署应有交互降面，先将约 10 万面作为画质／延迟评估的起点而非 SLA。私有保存原档，高模仍供正式预览、量测与精确拾取；只为交互生成低模。静态 GLB 优先简化且保住轮廓、材质分区和 UV，URDF 按 link 简化，保留坐标、原点、关节层级、独立控制与 mimic，量测仍读原网格。当前服务对符合条件的非 rig 静态模型有可选交互代理，正式 Web 拖曳仍可用已有的 2D 过渡，不能认为所有的 URDF 已自动降面。将正式 Image to CAD 输出按三角面、材质、纹理与文件体积分别取样，在目标 K8s CPU 配额再做冷、热、混合并发和长稳。先不要为了 40 MiB 单独调大请求上限。

复测入口（CPU 环境变量见本页上段；GPU 使用干净终端）：

```powershell
python -m benchmarks.bench_high_density --device cpu --samples 2 --output density-cpu.json
python -m benchmarks.bench_high_density --device auto --samples 2 --output density-gpu.json
python -m benchmarks.bench_upload_size --help
```
