# Robotic Workshop 复赛｜3D 场景与机器人装配平台

## 2026-12-17 · 三仓主线整合与目录重构

Render 使用 src/workshop_render，geometry 子包统一存放 GLB、URDF、网格解析、轻量化和装配。API 使用 src/workshop_api，分离认证、数据契约、资产处理、渲染客户端、生成与存储。两个服务分别以 workshop_render.main:app 和 workshop_api.main:app 启动，未安装包时指定 --app-dir src。前端 src/main.tsx 组合应用，生成与编辑按 features 分离，shared 承载请求、类型和共享组件。旧入口保留在 legacy，原型与生产构建分离。三个项目根目录均保留构建配置。HTTP 契约不变。

**设计基线 2026-12-16** · 75 组跨厂团队。复赛完成静态布局、尺寸核对、作品提交与资产沉淀。本期增加手动正向运动学调姿，交付当前姿态的装配结果。详见[业务需求](requirements.md)、[决策记录](decisions.md)、[进度](progress.md)及[验收](verification.md)。下文第 2 至 5 节以服务端路径为基线，部署与容量数字为规划假设。

页面架构与保存规则见 [需求 R11–R12](requirements.md)，三仓增量接口见第 6 节。旧版静态路径仅用于兼容。

## 1. 用户与验收

| 用户 | 路径 | 验收 |
|---|---|---|
| 参赛者 | 图片或视频选帧 → 正负点修正 SAM 3 Mask → 确认 → SAM 3D Objects | 分割绑定原帧。单帧与掩膜送入重建服务，验收产物为自包含 GLB。校验通过后暂存，用户确认才入库 |
| 参赛者 | Prompt → 内部 Text to CAD Agent | Agent 可直接返回 URDF、含依赖的 URDF ZIP 或自包含 GLB。URDF 是原始可编辑资产，保留关节树、限位、联动与网格。静态预览和姿态快照按需派生 GLB |
| 参赛者 | 上传自包含 GLB、独立 URDF 或一个 URDF 依赖 ZIP／7z，选择团队资产或 Robot Library | GLB 须自包含。库中所有模型尺寸锁定，允许移动和旋转，组合后仍禁止整体缩放绕过 |
| 参赛者 | 选中 → 校准 → 量测 → 组装 → 提交 | 同一资产可重复引用。不同实例独立位姿。提交快照与草稿分离 |
| 评委与展示页 | 经授权查看已发布作品的预生成图片 | 无编辑权，不占常驻渲染进程，浏览器不接收可复用模型 |

### 1.1 导入规则

每次调用 POST /api/assets/v1/import，multipart 表单包含 file、name、revision。每个模型使用一个文件。GLB 须自包含。仅使用内置几何的 URDF 可直接上传。引用外部网格时，选择一个未加密的 ZIP 或 7z，保留原目录层级、文件名大小写和 package:// 包名，包含一个已展开的 .urdf 及依赖。例：kit/urdf/arm.urdf 引用 ../meshes/base.stl 时，封装内应同时存在 kit/meshes/base.stl。单包上限 32 MiB。服务器不访问用户电脑的绝对路径或网络地址。缺失依赖时返回 code=422 并提示重新打包。

### 1.2 公共 API 返回协议

适用于浏览器访问的 /api JSON 响应。外层固定为 code（整数）、message（默认英文）、data（对象、数组或 null）。前端先判断 HTTP 状态，再判断 code。code 非零显示服务端 message，保留工作副本。正式前端和 API 同步发布。内部 Render、推理服务继续使用各自协议。成功的 PNG 响应保持 image/png。

| 情况 | HTTP | code | data |
|---|---:|---:|---|
| 查询、保存、创建任务成功 | 200 | 0 | 业务结果，异步任务返回任务 ID |
| 禁止缩放库件、业务操作不允许 | 200 | 403 | null |
| 已匹配接口，项目中无此模型或任务 | 200 | 404 | null |
| 版本冲突、重名、状态冲突 | 200 | 409 | null |
| 业务容量、格式、参数或依赖校验失败 | 200 | 413、415、422 | null |
| 业务层捕获的上游错误或服务不可用 | 200 | 502、503 | null |
| 身份或角色校验失败 | 401 | 401 | null |
| 路由不存在、方法不匹配 | 404、405 | 对应状态码 | null |
| 外层网关故障 | 例如 502 | 网关决定 | 可能没有 JSON |

成功示例

```json
{"code":0,"message":"Success","data":{"id":"a01","version":2,"revision":4}}
```

业务失败示例（HTTP 200）

```json
{"code":409,"message":"This name is already in use in the project.","data":null}
```

## 2. 部署边界

Robot Library 厂商选项由 API 在当次项目、分类与名称条件下计算 `vendorFacets`，不受已勾选厂商或当前分页影响，既有全量 `vendors` 保持兼容。外部型號參考只作为经过格式校验的目录元数据保存与渲染，不由 Render 或 API 主动请求；管理员修改该字段不重算网格、不增几何版本。

工作台以独立站点或官网子路径运行。浏览器路径承载页面及已保存目标，应用外壳的 HTML 回退只用于页面导航；`/api/`、静态资源及其错误不得进入回退。动态任务详情以绑定当前项目的 `POST /api/tasks/v1/get`（`{id}`） 取回与任务列表同形的最小摘要，不触发同步。API 与 Render 的角色授权、模型存储和像素回传边界不变。本机测试网关不能用作企业 Ingress。

```mermaid
flowchart LR
  subgraph Browser[用户浏览器]
    UI["React · 生成 / 资产 / Canvas 2D"]
  end
  subgraph CPU[K8s CPU]
    API["FastAPI · 成员授权 / 任务 / 场景"]
    DB[(PostgreSQL)]
    OSS[(私有 MinIO)]
  end
  subgraph Compute[独立部署 · K8s CPU 或内部 GPU 区]
    R["Render · VTK / Trimesh"]
  end
  subgraph AI[既有内网服务]
    S["SAM 3 → SAM 3D Objects"]
    T["Text to CAD Agent"]
  end
  UI <-->|HTTPS 指令、图片、业务属性| API
  API <--> DB
  API <--> OSS
  API <-->|内部鉴权 HTTP| R
  API <-->|任务与状态| S
  API <-->|任务与状态| T
  S -->|GLB| OSS
  T -->|GLB 与源包| OSS
```

| 仓库 | 职责与选型 |
|---|---|
| secure-3d-render-frontend | React + TypeScript + Canvas。只合成二维图层，禁用 WebGL 仍可操作 |
| secure-3d-render-api | FastAPI 对接赛事 SSO、团队项目、对象存储和 AI。仅它对浏览器开放。数据库负责并发与唯一性 |
| secure-3d-render | VTK 正交离屏渲染及表面拾取，Trimesh 处理几何与导出。每进程一个图形上下文，跨区迁移只改内部服务地址 |

首版 HTTP 按需绘制，无持续视频流或每用户独占进程。CPU 用 Linux Mesa 软件栈，若压测失败换 EGL GPU。VTK 需验收实际 SAM 材质，尤其透明、贴图和扩展。URDF 静态预览可在入库前转换，保留运动树与完整源依赖，不依赖客户端 Blender。

## 3. 编辑协议与正确性

1. 视口统一正交投影，内部米、Y 向上，界面毫米。静态散件以底面中心定位。关节模型保留稳定基座和安装坐标系。按本地轴绝对校准，拒绝非正、非有限或超限值。平台生成件默认等比，取消后 XYZ 独立设置。单图推断缺少真实尺度，校准也不保证不可见结构准确。
2. 点击传归一化坐标、视图、场景 revision。VTK 取最近可见表面，返回实例 ID、最终画面、去除选中项的背景及透明选中层。同一资产多个实例必须能区分。
3. 右键拖动平移，未选中时移动整幅画面，选中后仅移动该实例的透明图层。拖动期间不发请求，松手后视图平移从相机中心减去位移，实例平移在原位置加上位移。位移为 (水平像素 × 相机右向量 − 垂直像素 × 相机上向量) × 视口高度毫米 / 画布高度像素。前视 XY、俯视 XZ、侧视 ZY。等轴测视图在相机平面移动，深度用正交视图或数值设置。拖动预览无法保证遮挡，松手后按真实深度重绘，失败回滚。
4. 滚轮始终缩放整个画布，150 ms 合并后回传。单击选中，点空白或 Esc 取消。未选中时左键拖动环视，选中后左键拖动只旋转该实例。量测模式下左键点选表面，右键平移视图。旋转按相机上轴和右轴计算。环视与旋转预览间隔至少 350 ms，同时最多一个预览请求。预览不写库，松手后环视只更新画面，旋转只提交一次位姿。实物尺寸在属性栏校准，标准件锁定。
5. 两点量测绑定同一视图和 revision，重新拾取两个表面点，返回欧氏距离。空白或过期视图拒绝，客户端不收交点、深度或网格。内部安装只能初筛，缺失内部几何时无法证明放得下。
6. 当前静态路径保存尺寸覆盖同一资产，更新校准状态及预览。场景移动只写实例变换。提交从固定 revision 导出独立 GLB 和来源清单，后续修改不改变已提交作品。原始 URDF 记录缩放差异，不能从 GLB 可靠恢复关节和惯性。

## 4. 数据、安全与恢复

- MinIO 键为 robotic-workshop/{赛季年份}/{team_id}/{assets|assemblies}/{asset_id}/model.glb，同目录 previews/ 与可选的私有原件 source.zip 或 source.7z。名称不进路径。同项目 single- 与 assembly- 共用名称空间，去首尾空白、NFKC、大小写折叠后唯一。业务覆盖和桶历史版本分开管理。
- PostgreSQL 持久化项目、成员、资产、场景节点、revision、任务与提交清单。以服务端项目授权为准。并发写校验 revision，业务冲突 code=409，刷新后再改。正式发布需提交幂等键、对象校验和及失败补偿机制。
- 目标 AI 契约为 segment(mediaId,frame,points) → maskId + PNG，reconstruct(mediaId,frame,maskId) 和 generate(prompt) → jobId，查询任务返回状态和受控预览，确认保存后才返回 assetId。仅允许服务内传输模型，禁止把预签名 URL 转给浏览器。
- 网关校验身份、项目和角色，TLS、限流、审计、图片水印、no-store。Render 仅允许 API 访问，限制文件字节、展开面数、纹理、进程内存与运行时长，拒绝外链。浏览器仍可截图或多视角近似重建。生产禁止开发身份、开放桶和裸内部端口。
- 进程失效后从持久化场景恢复。满载返回 429/503，客户端保留最后画面。监控排队、P95、CPU 节流、RSS、失败率及跨区传输量。预览生成在低优先级队列，不挤占交互。

## 5. 75 组容量预算

[纯 CPU 与 RTX 4070 对照测试](capacity.md)支持两台单核 Worker 做轻量场景试点。建议先按持续 3、短峰 5 Render RPS 验证，8 RPS 作为压测目标。以下用户行为为假设。

一次操作周期含选择、拖动、松手。保守按两次 Render HTTP、每次最多三次绘制。模型平移途中零请求。环视和模型旋转预览另计，每位连续拖动者约增加最多 2.86 次单图请求/秒及松手帧。5 人同时环视或旋转就可能增加约 14.3 RPS，超过短峰目标。生产需测两种手势占比、限流和忙时仅松手刷新。复用选中层可进一步降载。普通图片访问走授权预览缓存。AI 推理、转换和导出另测。

| 场景 | 同时编辑 / 周期 | Render 请求每秒 | 最多绘制每秒 |
|---|---:|---:|---:|
| 日常 | 5 / 10 秒 | 1 | 3 |
| 常态 | 10 / 8 秒 | 2.5 | 7.5 |
| 高峰 | 20 / 5 秒 | 8 | 24 |
| 极端 | 75 / 5 秒 | 30 | 90 |

普通 API 以 75 人每 5 秒 1 次 × 2 倍余量估 30 RPS，另计编辑流量。目标持续 3、短峰 8 Render RPS，端到端 P95 ≤ 2 秒。仅为压测门槛。CPU 核需求 = 请求率 × 实测 CPU 秒/请求 ÷ 0.7，向上取整。2 核在 3 RPS 下每请求预算 467 ms CPU，在 8 RPS 下仅 175 ms。另校验串行 Worker 墙钟吞吐、网络及内存。

| 部署 | Pod | 单 Pod CPU request / limit | 内存 request / limit |
|---|---:|---:|---:|
| Web | 1 | 50m / 200m | 64 / 128 Mi |
| API | 2 | 100m / 500m | 256 / 512 Mi |
| Render | 2 | 500m / 1 核 | 1 / 2 Gi |

合计 request 1.25 核、limit 3.2 核，内存约 2.56 / 5.13 Gi，复用存储和数据库。初测不申请渲染 GPU。以真实单机台与 5/10/20 实例场景做 Linux 容器 1/2/4 核冷暖压测，记录帧时、内存、峰值排队，另做 30 分钟峰值与 4 小时稳定性检查。超预算先降低预览分辨率，再评估 GPU。Windows RTX 数据不能代替 CPU 验收。

## 6. 关节装配目标设计（R04–R08，待集成）

- 入库保留 URDF 及依赖包，解析 link、joint、parent/child、origin、axis、limit 和 mimic。将各连杆的可视网格与局部坐标绑定。GLB 提供几何，关节树独立保存。缺失依赖、环、无效轴和联动引用须报告。现有零位转换仅能生成静态预览。
- 将 URDF 的 Z 向上转换到场景 Y 向上，统一在根节点处理一次。关节值内部用弧度或米，界面用度或毫米。子节点世界变换 = 父节点世界变换 × 关节原点变换 × 关节运动变换。夹爪根节点跟随法兰和局部安装偏移。切换姿态时不按新包围盒重新居中。
- API 根据可信来源校验尺寸权限和父级变换。校准基准取模型约定的参考姿态与局部轴，先校准再调姿。非等比校准需要分别处理网格、关节锚点、移动行程与安装框架，保持旋转轴有效，防止把剪切带入后续刚体运动。用含旋转子节点和双指联动的模型验证。
- 建议场景持久化资产 ID 和版本、实例 ID、父实例与安装坐标系、局部位姿、关节值和校准参数。拒绝父子循环。预览只修改临时状态，确认操作校验 revision。按提交版本从完整几何生成快照。目标 CAD 格式待 Q2 确认，禁止把受保护几何通过组合导出泄露。
- 降面副本仅供拖动预览，失效时回退完整模型。校准后重新生成，拾取、量测、正式渲染与导出使用完整模型。功能所在分支见进度表。

## 7. 双模式对照（R09–R10）

| 模式 | 几何和计算位置 | 验证重点 |
|---|---|---|
| 浏览器 WebGL | 浏览器持有模型，在本地计算姿态并绘制 | 仅用允许下发的资产。测首屏、拖动和浏览器资源 |
| 服务端 VTK | API 传递操作，Render 计算姿态与拾取，前端展示图像 | 验证模型不下发、往返时延、过期帧丢弃及并发隔离 |

两种模式用相同样例、视角和关节输入对照。先统一场景数据和单位，再联调 Render、API、前端。受保护路径不得在故障时切换为浏览器下载。最终生产模式待 Q1 确认。

## 6. 三仓实现契约草案（R01–R12）

以下是下一阶段建议协议，当前 dev 的 URL 和字段不能直接当成已实现。先确认字段及样例，再实现版本化适配。Render 的轻量交互路径应先核对 PR #1 与两个 dev 的兼容性。

### 职责与数据流

```mermaid
sequenceDiagram
  participant UI as Frontend
  participant A as API
  participant AI as 内部生成服务
  participant R as Render
  participant S as PostgreSQL 与 MinIO
  UI->>A: 项目与输入，确认掩膜或文字
  A->>AI: 创建任务，绑定项目与幂等键
  AI-->>A: 任务号与处理状态
  A->>S: 保存任务与临时结果
  A->>R: 校验格式、依赖和几何，生成小图
  UI->>A: 查询状态与预览
  alt 确认入库
    UI->>A: 确认名称和任务版本
    A->>S: 原子关联正式资产
  else 废弃
    UI->>A: 确认废弃
    A->>S: 标记终态，清理临时对象
  end
  UI->>A: 打开单体或组装
  A-->>UI: 授权属性、基线版本、实例树
  loop 临时编辑
    UI->>A: 工作副本变化、相机、请求序号
    A->>R: 服务端解析引用，生成帧或量测
    R-->>A: 帧或量测结果
    A-->>UI: PNG 与业务属性
  end
  UI->>A: 最终保存，携带预期版本与幂等键
  A->>R: 完整几何导出，生成预览
  A->>S: 写候选对象，条件更新清单与当前版本
  A-->>UI: ID、版本、预览版本或冲突
```

| 能力 | 输入 | 输出及失败处理 |
|---|---|---|
| 分割与生成 | projectId、mediaId、frameId、归一化正负点，确认时附 maskId；文字用 prompt、单位与约束 | jobId、kind、status、updatedAt。掩膜与帧不一致拒绝。重复同步不得重复建档 |
| 任务与列表 | scope、query、status、page、pageSize=9、稳定排序 | items、total、page、pageSize、previewVersion。任务可选 queueAhead、progress、errorCode。未知值留空。小图按项目、角色和版本鉴权，服务端复用预生成图 |
| 结果确认 | jobId、action、name、expectedRevision、requestId | queued → running → ready → saved 或 discarded；失败进入 failed，重试新建任务。确认与废弃互斥，重复相同请求返回同一结果。临时对象不可加入场景 |
| 打开与编辑 | assetId 或 assemblyId、baseRevision、scene、camera、frameSeq、quality | 按角色给属性与受控帧。选中返回 instanceId、linkId；量测返回 distanceMm。相机或场景过期则重取，丢弃过期回包 |
| 保存与发布 | kind、id、expectedRevision、requestId、完整工作副本；另存为提供新名称 | 同档覆盖返回同 ID 与新版本。业务冲突 code=409 保留本地工作副本；禁止静默覆盖。正式提交另建只读 snapshotId，评委仅可读取已授权快照图 |

### 组装清单示例

```json
{
  "schemaVersion": 1,
  "assemblyId": "a01",
  "revision": 4,
  "instances": [
    {"id":"cell1","assetId":"m11","assetVersion":2,"positionMm":[-420,0,0],"rotationDeg":[0,0,0],"dimensionsMm":[950,1380,750]},
    {"id":"arm1","assetId":"r21","assetVersion":1,"positionMm":[520,0,0],"rotationDeg":[0,155,0],"joints":{"J2":0.52}},
    {"id":"tool1","assetId":"r22","assetVersion":3,"parentId":"arm1","linkId":"flange","positionMm":[0,0,12],"rotationDeg":[0,0,0],"joints":{"grip":0.035}}
  ]
}
```

- API 从受信元数据恢复来源、版本、尺寸锁和关节定义。示例 ID 仅用于说明。关节按类型用 rad 或 m，UI 转为度或 mm，固定关节不可写，mimic 由服务端解算。世界 Y 向上，网格内部 m，位置 mm，欧拉角按现有静态 XYZ 约定。
- 变换顺序为父实例世界矩阵、挂载 link、局部位姿、关节 origin 与运动、visual 偏移。静态件基于局部包围盒按轴校准。生成 URDF 的尺寸校准须同步局部几何、轴原点和安装点，验证非均匀缩放下关节无剪切与漂移。父级缩放不得传入锁定件。导入组装重新分配实例 ID 和父引用。拒绝缺版本、循环、无效 link、越界值与超预算场景。
- 原始 GLB、自包含 URDF 依赖、可编辑清单与派生 GLB 分开保存。业务 ID 固定，底层对象须先写候选版本并校验，再以数据库 revision 条件切换。冲突或失败回收未引用候选，旧引用仍可读。禁止在校验完成前覆盖唯一对象。历史扁平快照缺关节树时按静态件展示并说明限制。
- 前端维护临时状态与撤销栈。渲染请求不写业务版本。关节仅松开请求，限制一个在途帧，待发仅保留最新已提交姿态。服务端守住来源与授权；模型平移使用图层预览，关节不做二维拉伸。离开未保存场景应提示。
- 上线顺序为 Render 先兼容旧静态协议并增加关节与实例缩放能力，API 再支持清单版本与事务，Frontend 最后启用。可用契约样例并行开发。能力不匹配时禁用新写入并明确提示，不以静态快照覆盖动态档。生产 AI 和存储接入按阶段另行启用。

## 7. 2026-12-17 开发分支实际接口

`feat/workshop-scene` 延续第 6 节。浏览器只访问 /api。使用 X-Workshop: 1 和既有网关身份。正式合入顺序为 Render、API、Frontend。上线前三仓一起验证，禁止把旧服务当作可写新版组装的后端。

| 路径 | 实际字段与行为 |
|---|---|
| GET /access、/catalog、/catalog/{id} | role；scope 为 single、assembly、library、all、published。query、exclude、page，固定 9 项。all 用于编辑器，仅返回名称和 ID。评委只访问 published 和已发布预览 |
| GET /thumb/{id}?v=版本、/preview/{id}/iso | 当前版本小图最多 320×224，按需从缓存或完整图生成。首访缺图仍需 VTK，后续读取私有缓存 |
| GET /tasks、POST /jobs/{id}/sync、GET /jobs/{id}/preview | page、status；pending 有 queued/running 阶段，ready 才可看临时图。旧 jobs 路径保留 |
| POST /jobs/{id}/decide、/retry | action 为 save 或 discard，带 expectedRevision、requestId 和可选 name。候选 ID 不进入目录，确认后可见。失败重试生成新任务 |
| GET /drafts/{id} | revision、asset、scene、sources。scene 含 schemaVersion=1 与 instances；实例 assetVersion 固定。缺少原始树的历史快照作为锁定静态件 |
| POST /drafts/frame | revision、frameSeq、scene、selected、view、center、span、azimuth、elevation、points。单点返回 selected 和可用的 linkId，双点返回 distance（mm）。关节值 rad/m，UI 使用度和 mm。已安装实例按安装坐标系转换拖动轴 |
| POST /drafts/save | kind 为 single、assembly、publish，附 id、name、expectedRevision、requestId、scene。首次组装或另存 id 为空，提交引用已保存组装及一致清单。返回 id、version、revision |

当前 revision 沿用项目文档版本，任务变化也可能引发编辑冲突 code=409，前端保留当前修改。业务 ID 与不可变的对象目录 ID 分离，更新先归档旧引用，再登记新对象。事务提交前失败清理候选，提交结果不确定时保留对象待核对。生产环境仍需对账、超时重试与清理作业。

Render 的 /api/render/v1/rig 返回 link 名称与可调关节。/api/render/v1/frame 和 /api/render/v1/export 新增 rigs 文件键列表与实例 scale、joints、parentId、linkId，旧静态节点继续受支持。URDF 由私有源包构建，零位局部轴缩放分别作用于几何、关节原点和位移，安装矩阵只携带旋转与平移。手动关节每次松手排入最新一帧，旧 frameSeq 丢弃。

## 8. R02 外部 URDF 网格与关节边界

- 导入独立 URDF 或仅含一份已展开 URDF 的未加密 ZIP 或 7z。mesh 依赖按相对路径或 package:// 在包内解析。支持 STL、OBJ、静态 COLLADA DAE、PLY，以及 URDF 档案包内的静态自包含 GLB 2.0 视觉网格。GLB 保留本地节点变换，不走单体 GLB 的自动置中。仍要求有可渲染表面和有效三维范围。点和线不参与量测，纯线框、纯点云、缺失或歧义依赖、未展开 Xacro、DAE 骨骼控制器与带孔多边形不在当前支持范围。
- OBJ 忽略辅助点、线、材质指令和无引用顶点。面支持相对索引和简单凹多边形。DAE 解析本地几何引用、单位、上轴、节点变换、triangles、polylist、polygons、tristrips、trifans，跳过辅助线。多边形每面最多 4096 个顶点。源包保留，材质缺失时允许默认外观，不读取外部纹理。OBJ/DAE 外部材质与贴图保真未验收。
- 单包 32 MiB，展开共 64 MiB，256 个封装条目，URDF XML 2 MiB。每个 Worker 在内存中按扩展名和 SHA-256 缓存原始网格，顶点与面数组预算 64 MiB、最多 128 条，实际进程开销另计。每个 visual 按副本变换，授权、文件校验继续由 API 执行。
- revolute、prismatic 从 limit 读取。mimic 通过 multiplier 和 offset 反推独立关节可用区间并求交集，锁定关节隐藏。continuous 界面给出单圈范围。无有效关节限位不得猜测。界面度与毫米仅作显示，接口沿用弧度和米。
- 相机自动适应后首次编辑固定画面中心及比例，避免单件平移时被重新居中。拾取帧直接用于高亮。

## 代码组织与依赖方向

- React 页面组合业务功能。目录请求由自定义 Hook 管理防抖、依赖更新和过期响应。关节滑杆与坐标输入单独维护提交时机。共享客户端检查 HTTP 和业务码，泛型只约束编译期，不代替逐字段响应校验。
- FastAPI 入口负责应用装配与全局错误策略。目录、草稿和兼容接口按 APIRouter 分组，场景版本与装配数据由 scenes 模块解析。生成任务保留依赖注入入口。
- Render 的 main 负责内部鉴权和请求解析，runtime 负责设备生命周期，scene 负责场景计算与输出，geometry 负责文件格式与运动学。沿用原有服务地址和 HTTP 契约。

参考 [React 自定义 Hook](https://react.dev/learn/reusing-logic-with-custom-hooks)、[FastAPI 多模块应用](https://fastapi.tiangolo.com/tutorial/bigger-applications/)、[PEP 8](https://peps.python.org/pep-0008/) 与 [Ruff 配置](https://docs.astral.sh/ruff/configuration/)。具体目录按本项目职责划分。

## V2 跨仓交付设计

最新浏览器 API、私有渲染和发布边界见 [V2 生产契约](v2-production.md) 与 [V2 Worker](v2-render-worker.md)。API 仓库的 docs/api-v2.md 为可调用契约；正式前端从版本化真实 API 获取状态，仅以图像显示受保护几何。历史章节中的阶段评估和成本不能代替此次验收。

## V2.3 Render 同步私有邊界（2026-12-23）

- 私有路徑為 POST /api/v1/render/{inspect,urdf,rig,resize,export,preview-six,frame,demo}；舊 /api/render/v1/*、/internal/* 不再掛載。GET /health 僅為服務探針，未完成 VTK warm-up 回 503。API 與 Render 必須協同切換，前端不得將官方 Token 交給 Render。
- WORKER_TOKEN 是獨立服務憑證，所有 business POST 嚴格 Bearer 比對；LOCAL_DEMO=1 才開放 demo。multipart 32 MiB/每件、64 MiB/實際有效檔案、68 MiB/完整 request、24 件/實例、256 KiB/JSON options；JSON demo 8 KiB。拒絕重複欄位、無限數、陌生 options、重複 asset alias、未被場景引用的檔案。Content-Length 必須唯一，實際讀取不得多於或少於聲明量；不接受壓縮與 chunked body，完成 body deadline 30 秒。未授權或滿載在讀取 body 前拒絕。
- JSON envelope code/message/data；商業驗證 HTTP 200/code422（No surface 可讓 API 單點映射為 hit:null，雙點回業務422），原始 GLB binary 僅私有交換。401/404/405/408/413/503 保留非200；503 overload Retry-After:1。JSON response 上限 frame 12 MiB、preview-six 8 MiB、inspect 43 MiB（可選 private proxy）、rig 8 MiB；GLB 32 MiB。API 驗證並白名單轉換，禁止 geometry/私人 key 回瀏覽器。記錄 action、HTTP status 和 latency，不記錄 payload/憑證；正式 CPU/RSS/Pod 指標由部署監控收集。
- GLB world 使用米，Y-up，front=+Z、right=+X；URDF 原始 (x,y,z) 轉為 (x,z,-y)；camera up 對 top/bottom 均為 -Z。輸入/output 的 position、span、center、dimensions、distance 已為 mm，API 只改稱 *Mm 而不重複乘除 1000。實例回傳選中局部 drag basis 供 Canvas 2D 過渡；不改變原始幾何。
- 每 Render process 維持一個 pinned native executor，WORKER_MAX_INFLIGHT 本地 semaphore 1–16（預設3），preview semaphore 1；取消請求直到 native compute 結束才釋放 permit。沒有 PG worker、job queue、MinIO 連線、AI 生成 API。新增 schema 與物件原子覆寫只屬 API，Render 回傳同步 artifact。正式平台／PG 契約和資料遷移見 API repo 本次 V2.3 文件；舊章節為歷史。

## V2.3 adaptive display geometry (2026-12-23, supersedes fixed display cap)

| Scope | Hard limit / behaviour |
|---|---|
| Original upload | 32 MiB per file, 64 MiB aggregate private request; no change to archive/security limits |
| Static GLB exact | 1,000,000 visible triangles per original; exact scene 1,500,000; exact merged GLB remains optional and <=32 MiB |
| Static GLB explicit display | 1,500,000 source triangles, 3,000,000 original scene occurrences; rendered scene <=1,000,000; >1M source derivative <=750,000 |
| GLB decoded budgets | 7M total accessor elements, each <=3 times source triangle limit; 4 MiB JSON, 512 meshes, 1,000 nodes, depth <=64; image dimensions <=4096, combined visible pixels <=32M |
| Native URDF | Exact geometry, link transforms, mimic controls and attachments; never silently decimate or modify source; protected floor must fit display budget |
| Render scheduling | One inflight render per 1 CPU/1 GiB container, controlled 503 under contention; no job queue or AI generation call |

Display requests `frame` / `preview-six` opt in via `interactionProxy:true`. `approximate`, `originalTriangles`, `renderedTriangles` describe the actual response; six previews add pre-reduction conservative original-space AABB envelope `dimensionsMm`. Exact pick/measurement/export reject approximate requests; a source above exact capacity cannot be picked/measured in isolation until precision capacity is separately increased. For scenes above exact cap users can isolate smaller assets. The authoritative assembly is JSON with original pinned dependencies; a merged GLB is a disposable derived artifact, not required when proxy display is needed.

Allocation: let `n_i` be source faces, `r_i` visible instances, `d_i²` scaled bounding-box diagonal squared (stable area bound independent of camera/object rotation), and `B=1M`. Reserve exact native/small sources and at least `max(4096,ceil(0.1*n_i))` for reduced static sources (bounded by their source ceiling). Allocate remaining budget by `sqrt(n_i)*sqrt(clamp(d_i²/median(d²),1/16,16))`, accounting for r_i; sum(r_i*cap_i)<=B. Static >1M uses ceiling 750k. Unequal reduced multi-source budgets are rounded down to 32,768-triangle bins where safe; sole/equal/protected sources remain unchanged. Each source independently decoded, simplified with VTK DecimatePro topology/boundary preservation, sampled original-to-proxy surface error and AABB drift <=0.5% of diagonal; reject rather than silently lose excessive shape. Sampling is not certified Hausdorff error. Original source bytes untouched. Native collision meshes are not changed. The camera uses original per-geometry AABB corners and resolved pose, not proxy-derived extents. For rotated irregular shapes this envelope may overestimate actual vertex extrema; it is not an exact surface measurement.

A bounded process-local LRU stores only serialized derived GLBs keyed by source SHA256 + cap (24 MiB/6 entries, decodes without recentering) plus 32 metadata entries. Cross-pod/worker restart cache miss remains a known latency limitation; shared derived-only MinIO cache with source SHA, cap bin, simplifier version, validated descriptor/TTL and asynchronous prewarm at import/editor-open is a follow-up. Never add such processing to AI generation workers or alter stored user source/version semantics. Native-heavy scenes that exceed protected floor need future per-link display-only visual LOD preserving joint and collision data, not silently approximate geometry for exact picks.

### V2.4 seven-view private operation (2026-12-24)

- POST `/api/v1/render/preview-views`: same private Bearer authentication, bounded multipart (options JSON + referenced uploaded GLB/URDF payloads), integrity assertions and optional scoped interaction proxy as `preview-six`. Response `{code,message,data:{views:{front,back,left,right,top,bottom,iso},...}}`, each value is one 512×360 RGBA base64 PNG; existing optional proxy metadata unchanged. No public Render endpoint; the API relays allowed images.
- A single geometry/actor graph and authoritative bounds are shared across all seven captures. Iso unit viewing direction `(1,1,1)/sqrt(3)`, right `(1,0,-1)/sqrt(2)`, up `(-1,2,-1)/sqrt(6)`. Parallel projection; focal point at the same bounds center; vertical span `max(1.12 * ||extent||, 0.01 m)`; the same clipping and 512×360 output as the axial views. Interactive `frame` view iso remains its existing oblique preset `(1,0.7,1.4)`.
- Both preview actions share the same preview admission permit and existing pinned executor; JSON response cap remains 8 MiB (seven uncompressed RGBA rasters with base64 overhead are approximately 6.56 MiB, leaving margin for normal PNG overhead and metadata). The same scene node, per-asset, total multipart, triangle and texture budgets apply. The six-view route remains unchanged for older integrations.
- The API integration must be upgraded after Render has deployed the new action. Do not switch callers to seven views before that. No changes to feature-flag settings, native LOD algorithms, asset source files, or existing editor interactions.
