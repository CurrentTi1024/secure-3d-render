# 开发进度与交接

更新于 2026-12-16。编号对应[需求](requirements.md)。开发前查阅[设计](design.md)、[决策](decisions.md)和[验证记录](verification.md)。

## 当前开发入口 · 2026-12-16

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

## 下一批工作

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
| 暂无已登记开发任务 | — | — | — | 2026-12-16 | 认领时替换本行 |

完成时将结果和提交号移入上方对应项，测试证据追加到 verification.md。保留其他会话的进行中记录。
