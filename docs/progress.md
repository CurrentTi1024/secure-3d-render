# 开发进度与交接

更新于 2026-12-16。编号对应[需求](requirements.md)。开发前查阅[设计](design.md)、[决策](decisions.md)和[验证记录](verification.md)。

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

建议先确定 T02–T04 共享的数据契约，再并行开发。Q1、Q2 不阻塞合成样例。未分配的任务不代表已有会话认领。

## 进行中登记

| 任务与子项 | 仓库 | 负责人或会话 | 分支 / PR | 更新日期 | 阻塞与下一步 |
|---|---|---|---|---|---|
| 暂无已登记开发任务 | — | — | — | 2026-12-16 | 认领时替换本行 |

完成时将结果和提交号移入上方对应项，测试证据追加到 verification.md。保留其他会话的进行中记录。
