# 开发进度与交接

## 2026-12-22 · Robot Library 选型

Frontend 负责联动筛选、统一六视角、每页笔数、编輯器厂商层和管理员入口；API 负责项目内厂商维度、型号参考网址与分页选项；Render 无运行时逻辑变化。[原厂选型目录](robot-library-selection.md)、[官網整合指南](workshop-website-integration.md)与[管理员权限说明](library-admin.md)为共同交付口径。普通 Windows 演示不是管理员身份，不能用于正式上架。

## 2026-12-22 · R11 网页路由与发布入口

| 仓库 | 范围 |
|---|---|
| Frontend | 页面网址、历史、深链接、安全退出及正式静态托管契约。 |
| API | 任务深链接使用项目范围内的只读任务详情；资产、草稿和权限契约继续沿用。 |
| Render | 本机预览网关增加页面直接读取与刷新，独立保留 API 与静态资源的错误。 |

生产发布仍以[发布验收待办](release-todo.md)为准。实际官网页面、企业 SSO、目标资源配额、长稳与故障恢复不能以隔离环境测试替代。

## 2026-12-17 · 模块分层与编码检查

R01–R12 的模块职责与编码检查已调整。API 91b2b57 拆分路由和场景服务，前端 6f3d67c 拆分目录 Hook、关节与坐标控件，Render 从 da1eac3 拆出运行环境和场景计算。后续联调从三仓 main 开始。未改变授权、存储及发布契约。

## 2026-12-17 · 三仓主线整合与目录重构

三仓以 main 作为开发入口。Render 包含 beb667c 和轻量化分支，API 6b2fcdc，Frontend ae59c18（包含原型 8cf4da5）。下文分支号是历史记录。请使用同级目录，按 README 安装依赖。原型在前端 prototypes/prototype.html。后续验证企业网关、真实生成服务及并发容量。

更新于 2026-12-17。编号对应[需求](requirements.md)。开发前查阅[设计](design.md)、[决策](decisions.md)和[验证记录](verification.md)。

## 最新增量 · 2026-12-17 公共 API 与真实样例交付

三仓使用 feat/workshop-scene。API [47be5d2](https://github.com/CurrentTi1024/secure-3d-render-api/commit/47be5d2b1f558cf31dd1ad671016ec1ad9bef60a) 和前端 [343ee21](https://github.com/CurrentTi1024/secure-3d-render-frontend/commit/343ee216efe6f324e7769edee40bd557483b7c90) 必须配套。Render 从 d82636d 继续。先读 design.md §1.1、§1.2 与 D14–D15。

- 评审原型及其回归脚本已放入[前端开发分支](https://github.com/CurrentTi1024/secure-3d-render-frontend/blob/feat/workshop-scene/prototype.html)，与 8cf4da5 内容相同。正式 React 入口使用新 JSON 协议。
- 8 个公开 ZIP、来源和许可已放入 [Render 开发分支](https://github.com/CurrentTi1024/secure-3d-render/tree/feat/workshop-scene/benchmarks/fixtures)，可从仓库离线复测。此记录替代早先的仅本机保存安排。
- 图像与视频产出 GLB，文字可产出 URDF 原档。用户上传依赖包时使用一个 ZIP。业务错误按 code 判断。企业 AI、网关、正式存储与容量仍按原计划验收。

## 早期增量 · 2026-12-17 真实 URDF 兼容

开发分支 feat/workshop-scene。Render 从 1fc06fa 继续，API 552be17，Frontend bb749be。先读本段和 [真实模型测试结果](verification.md)，下方首轮提交仅作历史基线。

- T02、T03、T04、T06 新增 8 个公开包、58 个独立关节、148 个源文件校验。浏览器操作、VTK 帧、量测、夹爪联动、组装保存重开通过。脚本在 Render 的 benchmarks/vendor_fixtures.py、vendor_models.py 和前端 vendor.test.mjs。
- 已放宽包含线、点、材质声明及多边形的 OBJ，支持静态 DAE 与 PLY 表面。右拖修正自动重居中，滑杆标出实际范围。PLY 与混合多边形用合成测试。厂内原始包、材质保真、计量精度、真实生成与跨环境容量仍待验证。

## 正式代码 · 2026-12-17

三仓开发分支均为 `feat/workshop-scene`。Render [分支](https://github.com/CurrentTi1024/secure-3d-render/tree/feat/workshop-scene) 以 main 85e99f2 为基线，包含 PR #1 的 7844d7d。API [1ccf74e](https://github.com/CurrentTi1024/secure-3d-render-api/commit/1ccf74e8537e6417ab59f58f1f69495bbf7e8e07)，Frontend [e472992](https://github.com/CurrentTi1024/secure-3d-render-frontend/commit/e472992b6cae0eb1cb2e6e8c5bca8d34c9bffc82)。三仓一起检出后按 [验证记录](verification.md) 复测。该记录对应合并前的开发阶段。原型 8cf4da5 只作交互参考。

| 任务 | 已交付到开发分支 | 继续开发与验收 |
|---|---|---|
| T01 | 合入轻量副本，旧链路覆盖损坏回退，量测和导出读完整件 | 真实 SAM 网格误差、材质和耗时。新工作副本目前松手获取完整帧，连续旋转预览和降面策略需联调 |
| T02 | URDF 树、实际轴、限位、fixed、continuous、prismatic、mimic，合成分支与基座验证 | 厂商手臂、机器狗全树、无有效限位的旧源包兼容性 |
| T03 | 按来源锁尺寸，实例独立等比或 XYZ，安装传刚体矩阵，旧资产版本固定 | 有偏置和复杂旋转的真实工具精度、旧扁平件恢复策略 |
| T04 | 版本化场景、安装点与偏移、手动关节、七视角、量测、静态导出；Chrome 关节松手单帧 | 多级装配实机样例、挂拆保持世界位姿、旋转拖动反馈、跨件量测与异常交互全矩阵 |
| T05 | 单体同 ID 校准，组装覆盖和另存，独立发布快照、评委只读，旧版引用回读 | Q2、正式导出授权与 CAD 回读、对象回收及故障恢复 |
| T06 | 合成 URDF、混合几何、Chrome 禁 WebGL 服务端回归 | Q1；独立浏览器本地渲染版和服务端版的同样例对照仍待纳入 |
| T07 | 本机 CPU llvmpipe、SQLite 和本地对象、最小 React 17 宿主 | 网关、企业 SSO、真实 AI、PostgreSQL、MinIO、K8s、75 组持续压力与故障演练均未验收 |
| T08 | React 18 工作台、图文生成、任务表、两类模型卡片、机器人库、编辑工作副本和退出保护 | 真实数据视觉走查、视频选帧和掩膜异常路径、任务轮询及 409 后跨版本恢复；旧编辑器以 ?legacy 兼容 |
| T09 | 暂存、预览、确认或废弃、重试、9 项分页、按版本鉴权小图、发布隔离 | 真正并发的幂等竞争、超时清理、缓存指标、正式存储迁移。任务更新目前由用户触发 |

Q1–Q3 仍以 requirements.md 为准。以下是上次交接原文，出现状态差异时以上表为准。

## 首轮开发入口 · 2026-12-16

先读 [AGENTS.md](../AGENTS.md) 和下列五份文档，核对最新远端与工作区，再在下方登记任务。需求是目标，评审原型演示用户交互，不能代替生产实现。

| 新会话 | 建议起点 | 首个交付与边界 |
|---|---|---|
| Render · P0/P1 | main，核对 [PR #1](https://github.com/CurrentTi1024/secure-3d-render/pull/1) | T01–T04。CPU VTK，先给可重复混合样例和场景协议测试，再做 URDF 树、安装、可动关节、拾取、校准、导出。保持旧 GLB 兼容 |
| Frontend · P2 | [dev](https://github.com/CurrentTi1024/secure-3d-render-frontend/tree/dev)，另取[原型与测试](https://github.com/CurrentTi1024/secure-3d-render-frontend/tree/8cf4da5c256d2c96a00b9f9c7a17a65655503035) | T04、T08。先以类型化适配层和模拟接口拆页面、编辑工作副本与手势，再接 Render 经 API 返回的帧。核对 React 18 目标与现有依赖、官网 React 17 宿主，验证隔离挂载和卸载 |
| API · P3/P4 | [dev](https://github.com/CurrentTi1024/secure-3d-render-api/tree/dev) | T05、T07、T09。先对齐契约、鉴权范围和测试替身。实际 MinIO 覆盖、生成服务与企业联调待阶段启动。不可把当前生成成功直接入库逻辑沿用为目标 |
| 联调 · P5 | 三仓固定提交 | T06、T07。跨项目越权、409、临时结果清理、失败恢复、真实素材与 75 组容量。区分在线团队数、活跃编辑数、请求速率 |

### 本次已完成与尚未完成

- 前端评审分支 [feat/workshop-ui-review](https://github.com/CurrentTi1024/secure-3d-render-frontend/tree/feat/workshop-ui-review) 基于 dev 的 3e0fe1b，已推送 8cf4da5，未合入 dev。运行 Chrome 打开 prototype.html。回归步骤见 [verification.md](verification.md)。正式代码不依赖本机 D 盘副本。
- 先按 [需求 R01–R12](requirements.md) 确定行为，再看 [design.md 第 6 节](design.md) 的数据契约和 [决策](decisions.md)。协议为草案，调整需同步上下游。三仓工作目录为 D:/Work/llxie 下的 secure-3d-render、secure-3d-render-api 和 secure-3d-render-frontend。旧检出可能落后，检查 git status、fetch、比较分支，保留未提交改动。
- 原型覆盖独立页面、任务确认、模型分类、分页、离线装配与本地保存。未交付正式 React 页面、生产混合协议、通用机器人挂载、数据库事务、AI 服务、评委发布或容量验收。临时工作区的实验补丁不作为代码基线。

## 已核对的仓库状态

| 仓库 | 文档建立前的代码基线 | 已有能力与边界 |
|---|---|---|
| Render | [main · 66de00b](https://github.com/CurrentTi1024/secure-3d-render/commit/66de00babc11886bdcde70cdebfbf60db2495220) | VTK 渲染、量测、静态 GLB 校准和组合、URDF 零位转换。轻量副本在 [PR #1](https://github.com/CurrentTi1024/secure-3d-render/pull/1)，建立本记录时未合并 |
| API | [dev · 31d0c76](https://github.com/CurrentTi1024/secure-3d-render-api/commit/31d0c765dbaba071974f6e7d1ef6c228a7d981a5) | 项目、资产、场景、提交、AI 适配及交互副本选择。正式环境联调未完成 |
| Frontend | [dev · 3e0fe1b](https://github.com/CurrentTi1024/secure-3d-render-frontend/commit/3e0fe1bd61e1aefef23f905a4f9312eab6ce1abd) | React 编辑器、量测、视角与模型操作、拖动轻量帧请求。官网只做过最小宿主验证 |

独立 Motion Lab 样例验证了两条渲染路径、手动六轴和夹爪联动。尚未集成到三个仓库。旧样例包含回放、包围盒提示和仅等比的工具缩放，均不能作为新版验收基线。

## 2026-12-16 原始任务拆分

| 任务 | 需求 | 主要仓库 | 状态与下一步 |
|---|---|---|---|
| T01 | R01–R02、R10 | Render / API / Frontend | 已有分支。复核 PR #1 与两个 dev 版本，补真实 SAM 网格的降面误差、贴图、耗时与回退验证 |
| T02 | R02、R05 | Render | 待开发。保留完整关节树，验证限位、联动、基座、机器狗分支结构和零位兼容 |
| T03 | R04 | API / Render / Frontend | 部分已有。补全库夹爪和机器狗锁定、父级绕过测试、生成关节件等比及独立 XYZ 校准 |
| T04 | R03、R05–R07 | Frontend / API / Render | 原型待集成。统一姿态协议，接入滑杆、法兰挂接、开合、偏移、量测及重载 |
| T05 | R08–R09 | API / Render | GLB 快照已有。待确认 Q2，补齐关节草稿持久化、整体验收与导出权限 |
| T06 | R09–R10 | 三仓 | 待确认 Q1。把合成样例、两版 Demo 和换机启动说明纳入仓库，按新版范围复测 |
| T07 | R01、R09–R10 | 三仓 | 待企业环境。联调网关、PostgreSQL、MinIO、真实 AI、官网和 K8s，补长测及异常恢复 |
| T08 | R01、R03、R11–R12 | Frontend | 待开发。页面与交互见原型，补真实列表分页、上传校验、编辑事务和未保存离开保护 |
| T09 | R01、R08–R09、R11–R12 | API | 待开发。临时任务确认、一次性入库、分页预览、单体和组装覆盖分离、发布版本隔离 |

建议先确定 T02–T04 共享的数据契约，再并行开发。Q1、Q2 不阻塞合成样例。未分配的任务不代表已有会话认领。

## 进行中登记

| 任务与子项 | 仓库 | 负责人或会话 | 分支 / PR | 更新日期 | 阻塞与下一步 |
|---|---|---|---|---|---|
| T02–T04、T06 真实 URDF 兼容与联调 | 三仓 | Codex | feat/workshop-scene | 2026-12-17 | 已补 DAE 三角带和三角扇，8 包与混合组装回归已通过，等待厂内样例 |
| 首轮本机开发已交接 | 三仓 | Codex | feat/workshop-scene | 2026-12-17 | 见顶部任务表，下一会话按子项登记 |

完成时将结果和提交号移入上方对应项，测试证据追加到 verification.md。保留其他会话的进行中记录。

## 2026-12-18：V2 三仓交付基线

本节覆盖上方仍标记为待开发的历史条目。原型冻结为 Frontend 的 `54191bc`。后续以三个仓库的本地 `main` 作为集成基线，独立部署的接口说明看 API 的 `docs/api-v2.md` 与本仓 `docs/v2-render-worker.md`；跨仓产品契约和发布门槛看 [V2 生产契约](v2-production.md)。

| 范围 | 已实现并联调 | 发布前待验证 |
|---|---|---|
| Frontend | 工作台三步工具入口、六向结果、上传、模型软删除、服务端帧的编辑及保存重开 | 正式官网会话与鉴权接入、目标现场浏览器和真实新手走查 |
| API | 同 ID 重试、暂存确认、幂等与版本冲突、历史依赖、PG 元数据、私有 MinIO、服务间身份 | 真实 AI 供应服务、SSO、正式数据库迁移/连接池、监控和恢复演练 |
| Render | 混合模型、多实例、原生 URDF 关节及安装、尺寸校准、拾取量测、六向 PNG、背压 | 目标 K8s 的冷/热缓存、并发会话、长稳、授权厂商资产兼容与容量定标 |

实际结果见 [本地验收记录](verification.md#2026-12-18v2-本地端到端与容量摸底)；本机数据不替代正式集群验收。历史工作区、未提交原型与厂商样例不随本次验收提交。

### 2026-12-21 · 全链路验收与发布资料

机械臂、夹爪、末端工具、灵巧手、四足模型按不同覆盖层级验证：真实包的转换／渲染、HTTP 上传／PNG／关节，以及代表性 Chrome 操作。分别记录旧版兼容、控制量存在但看不到移动、性能长尾、素材权利待确认，不把技术通过等同于正式上架。实测与限制见[验收](verification.md)，完整 Mermaid 图见[關鍵技術鏈路](technical-pipeline.md)。按顺序执行的上线事项统一维护在[交付待办](release-todo.md)。

### 2026-12-20 · Robot Library 离线兼容性验证（历史基线）

Render main 559a473，API main 29b8691。本地工作目录 D:\Work\llxie\RobotLibrary-20261220。运行 test.py、joints.py、api_test.py、api_last.py、Open.cmd --test。使用本机 Python 3.14、VTK 9.7.2、回环 API、临时 SQLite 和文件存储。87 个 ZIP 通过上传、关节调姿、单件保存、重开及像素输出一致性检查。518 个独立控制量验证上下限、越界拒绝与中间姿态变换。包数含同型号不同来源。UR16e 原始 DAE 有零顶点几何，移除空节点的派生包通过。单独 STL 及 URDF 引用 GLB 均被拒绝。未测公司私有包、正式网页、生产存储、实机或碰撞精度。样本、索引和独立查看器仅留在本机。后续需核实内部 GLB 引用方式及材料授权。

## 2026-12-22 Render POST 候選版

隔離分支 `feat/workshop-render-post-stage`，未推送或部署。統一私有 POST 路徑及錯誤 envelope；真實 HTTP 413／503 不轉為成功。維持同步互動與進程自有容量，不引入 PG 任務。需匹配新版 API caller 才可切換。

## 2026-12-23 · Render V2.3 本機實作

| 任務 | 倉庫／分支 | 結果與下一步 |
|---|---|---|
| R01–R12 私有 Render contract | secure-3d-render / feat/workshop-production-v23，基於 bbe16413 | 規格落地：canonical POST、內部 GET health、private bearer、demo gate、stream/scene limits，保留 VTK pin/背壓、URDF、編輯器語意。實際測試見 verification；API caller 及前端須同步改路徑與權限、整合後再做整體部署。未推送 main 或遠端分支。 |
| PG／AI Worker | API repo 同名分支 | Render 不參與 PG Job admission；AI 六圖仍由生成服務返還。配額、資產原子覆寫、正式 SSO、官方模型端由 API/Frontend 開發與驗收。 |

- 同日本機 CPU Docker image build 與 1CPU/1GiB read-only nonroot smoke 已過（僅 localhost 與小場景，詳見 verification.md），image 未推送。

### V2.3 adaptive display follow-up (2026-12-23)

Implemented dynamic original 3M / visible 1M triangle display budget, dense static source 1.5M preview-only, exact native articulation and precision operation separation; source/scene preflight, original bounds, topology/sample checks, bounded serialized LRU, stable geometry salience and one-slot admission. Verified in local actual CPU Docker and Windows fixtures (see verification/capacity reports). Pending cross-pod derived-cache prewarm, native per-link LOD for unusually heavy mixed rigs, target K8s soak/security acceptance and GPU if required; not a release claim of these pending items. Retain 32 MiB file limit until aligned larger-size validation across storage/API/Render.

- 2026-12-23: recovered interrupted 30m cold-soak evidence on the isolated long-soak branch: 300/300 at 0.5 RPS, 589/600 at 1 RPS, partial 141/185 at 2 RPS; no final audit or complete 30m verdict. Recovery cleanup separately verified. See [v23-long-soak.md](v23-long-soak.md) and [sanitized aggregate](performance/v23-cold30-recovered-partial.json).

- 2026-12-23: completed the 30m local warm schedule (12/12 warmup, 2,100 timed arrivals). 300/300 at 0.5 RPS, 597/600 at 1 RPS (3 business422), 1,085/1,200 at 2 RPS (114 controlled503, 1 business422). No timeout/drop/OOM/restart; max cgroup peak 1,458.27 MiB at 2 GiB limit. **Gate failed** (cache-audit RuntimeError, runner exit1, four unexpected 422); isolated cleanup verified. See [warm evidence](performance/v23-warm30-local.json) and [analysis](v23-long-soak.md#warm-30m-local-evidence-2026-12-23-complete-schedule-failed-gate). Root-cause investigation and corrected 30m retest required before 4h or PROD capacity claim.

- Corrected-source warm 30m retest (`de8d96a`, all 4 read-only source mounts independently fingerprinted): 300/300, 598/600, 1093/1200 successes at 0.5/1/2 RPS; no timeout/drop/OOM/restart, peak 1410.44 MiB. Gate still failed: one business422 with safe `BadZipFile` cause and strict audit 12 expected verified + 2 unexpected rejected, no missing. Full schedule completed, isolated cleanup verified; ingress integrity root-cause diagnosis remains required. See [aggregate](performance/v23-warm30-retest-local.json) and [details](v23-long-soak.md#corrected-source-warm-30m-retest-2026-12-23-full-schedule-gate-still-failed).

- Third instrumented warm diagnostic (`7f58c5f`, required source/body integrity): stopped at first observed raw-body hash mismatch with equal sender/receiver lengths 31,444,666 bytes, before any part decode or proxy compute. 300/300 at 0.5 RPS, partial 558/560 at 1 RPS (1 busy503 +1 integrity503), 2 RPS not offered; no OOM/restart/timeout/drop. 870 other body hashes and 2,320 part records verified, 870 exact proxy traces, strict cache audit 12/12 and zero extra/missing; isolated cleanup verified. [Evidence](performance/v23-warm30-ingress-diagnostic-local.json). Confirms ingress mismatch boundary, not origin; synthetic transport-only investigation needed; diagnostic, not production capacity acceptance.

- Actual Linux sibling direct warm run (`61b3c81`, required ingress, no Windows model-byte data plane) reproduced equal-length raw body hash mismatch at 0.5 RPS seq100165: 31,444,685 bytes, HTTP503 before part parse. Stopped at partial 165/166 successes; no busy503/429/OOM/restart/timeout/drop; 177 other bodies/472 file parts verified, strict cache audit12/12 zero extras, exact cleanup eight resources. Separate sender telemetry 10.657 core-s lifetime/119.67MiB. [Evidence](performance/v23-warm30-linux-direct-local.json). Windows published bridge is not necessary for this incident; underlying cause unresolved, no 0.5/1/2 RPS capacity acceptance.
