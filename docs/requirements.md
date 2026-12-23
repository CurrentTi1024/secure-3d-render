# 复赛 3D 装配业务需求

2026-12-16 · [技术设计](design.md) · [决策记录](decisions.md) · [开发进度](progress.md) · [验收记录](verification.md)

## 交付目标

75 组跨厂参赛团队在同一画布组合真实规格的机器人、生成的夹具、机台和环境。用户手动调姿、量测、校准并检查空间关系，最终提交一份整体装配成果。需要保留可重新编辑的草稿。评委和展示页按授权查看已发布作品。

业务目标是整体 CAD 档。现有导出为静态 GLB 网格快照。最终交换格式、是否需要可编辑实体及下载授权见 Q2，尚未完成 CAD 交付验收。

## 统一功能架构与入口

此处描述目标。当前可操作范围与缺口见 [progress.md](progress.md)。[前端评审分支](https://github.com/CurrentTi1024/secure-3d-render-frontend/tree/feat/workshop-ui-review) 提供独立 HTML 和浏览器测试。正式实现应遵循权限边界，不能把原型内嵌模型复制到受保护客户端。

```mermaid
flowchart TD
  Portal["官网身份 · 年度 / 团队 / 项目"] --> Home["工作台 · 继续组装 / 新建 / 最近任务"]
  Home --> Media["Image/Video to CAD"]
  Home --> Text["Text to CAD"]
  Home --> Mine["我的模型"]
  Home --> Library["Robot Library · 规格与预览"]
  Media --> Mask["图片或视频选帧 · SAM 3 正负点与掩膜确认"]
  Mask --> Rebuild["SAM 3D Objects 重建"]
  Text --> Agent["内部 Agent · 结构与尺寸"]
  Rebuild --> Jobs["任务中心 · 排队 / 执行 / 重试"]
  Agent --> Jobs
  Jobs --> Review{"结果校验与用户确认"}
  Review -->|废弃| Drop["保留记录 · 清理临时对象"]
  Review -->|保存| Single["单体模型 · GLB / URDF 包"]
  Mine --> Single
  Mine --> Assemblies["组装模型 · 可编辑版本"]
  Single -->|尺寸校准| Edit["统一 3D 编辑器"]
  Assemblies -->|重新打开| Edit
  Home -->|新建或继续| Edit
  Edit --> Search["编辑器内搜索 · 名称 / 预览 / 添加"]
  Library --> Search
  Single --> Search
  Assemblies --> Search
  Search --> Scene["工作副本 · 实例树 / 尺寸 / 位姿 / 关节 / 安装点"]
  Edit --> Scene
  Scene --> VTK["VTK 画面 / 拾取 / 两点量测"]
  VTK --> Edit
  Scene --> Save{"最终保存"}
  Save -->|单档覆盖| Single
  Save -->|组装覆盖或另存| Assemblies
  Assemblies -->|提交指定版本| Snapshot["冻结作品快照 · 评委只读预览"]
```

### R11 页面和导航

各主页面及可重新打开的任务、单体校准和组装须有稳定网址，支持直接进入、刷新及浏览器前进／后退。已保存的编辑目标按 URL 重新读取；未保存内容不得静默丢失。深链接仍走相同项目权限，网址不授予访问权。不存在页面显示明确的找不到页面，不将 API 或静态文件错误改为工作台。

| 入口 | 主要行为 | 验收标准 |
|---|---|---|
| 工作台 | 最近组装、三类来源、最近任务、待确认入口 | 继续编辑最近组装，新建从空场景开始。无历史时引导首次创建 |
| Image/Video to CAD | 上传、选定单帧、正负点修正、预览掩膜、确认提交 | 换帧后旧掩膜与标记失效。未确认目标不进入重建 |
| Text to CAD | 独立输入结构、约束、单位、名称 | 任务保存本次输入，生成结果先预览 |
| 任务中心 | 分状态筛选、进度、失败原因、重试、确认保存或废弃 | 重试创建新任务。进度未知时显示阶段，不编造百分比。返回保留筛选与页码。废弃二次确认，已废弃仅留记录 |
| Robot Library | 按名称查找、卡片规格、预览 | 关闭按钮、×、Esc、遮罩均可退出。外部列表不放加入装配按钮 |
| 我的模型 | 单体模型和组装模型两个标签 | 两类卡片按名称搜索。单体入口为尺寸校准，组装入口为编辑组装。组合档案没有独立主菜单 |
| 3D 编辑器 | 默认窄导航，应用全屏时隐藏，退出恢复 | 顶部返回与保存，左侧查找与场景树，中间画布，右侧选中项属性。未保存离开需确认 |

**分页**　Robot Library、任务中心、我的模型两个标签默认每页 9 项，可选 18 或 36。调整每页笔数重回第一页并保留筛选条件。只取当页元数据和小图，失败、排队、执行及废弃任务不取结果图。编辑器库存按分类与厂商延迟加载，不受浏览页每页笔数影响。

### R12 工作副本与保存

- 在编辑器跨单体模型、组装模型、Robot Library 搜索。点击名称只看二维预览，明确添加才创建实例。排除当前组装，导入已保存组装复制其实例并重映射 ID、父子与安装关系，保留相对位置，整体一次撤销。禁止循环和超出场景预算。
- 选中高亮联动场景树，左拖物件旋转，左拖空白环视，右拖移动所选可见物件，取消选择后右拖平移画布。量测与只读预览中右拖仅平移画布。Shift 加左拖为右键备用操作。滚轮缩放、适应画布和底部七视角仅影响相机。视角入口默认收起，点击展开，连续切换保持打开，再点入口收起。
- 尺寸、位置、旋转、关节、增删与撤销只更新工作副本。调节关节仅松开时请求一次精准帧。切换选中项、离开或预览不提交模型。未保存刷新应提示，放弃后以已保存版本重开。
- 单体最终保存更新同一资产 ID。组装编辑内直接调整允许缩放的实例 XYZ，既不影响同源其他实例，也不修改源文件。组装最终保存或汇出覆盖原组装 ID 及其派生结果，首次保存命名，明确另存才增加档案。重开恢复各实例和关节。旧引用需要固定版本或等价快照，不让上游单体改动悄悄改变已保存组装。
- 作品提交是独立操作。提交后继续编辑不改变已发布版本。可编辑清单与原始依赖必须保留。推荐静态 GLB 配合 JSON 清单、URDF 和 Mesh 依赖，不承诺 STEP 或可编辑实体精度。

## 业务流程与验收

| 编号 | 用户操作 | 可验证结果 |
|---|---|---|
| R01 资产生成 | 图片或视频选帧，正负点修正掩膜，确认后提交重建。图像或视频重建返回 GLB。文字生成可返回 GLB、URDF 或 URDF ZIP | 掩膜绑定原帧，任务可查进度与失败原因。成功结果先暂存，确认后才进入所属项目；废弃不建档，重复同步不新增副本 |
| R02 资产导入 | 上传自包含 GLB、无外部依赖的 URDF，或一个含单份已展开 URDF 与 STL、OBJ、静态 DAE、PLY 或静态自包含 GLB 视觉网格的未加密 ZIP 或 7z，选择团队资产或 Robot Library 模型 | 模型按正确单位和朝向加载。缺少依赖、格式不支持或含外链时给出原因，不静默丢件 |
| R03 同场编辑 | 添加、移除、重命名、重复引用模型，选中后调整位置和角度，撤销或重做场景操作 | 同一模型的不同实例可单独移动。视角环绕、平移、缩放和标准视图不改变实际尺寸 |
| R04 尺寸 | 按下表控制 XYZ 校准；界面可切换常用长度单位，保存与传输用毫米 | 显示当前尺寸。保存后重载、量测、预览及导出一致。服务端拒绝非法值及绕过锁定的请求 |
| R05 关节调姿 | 用滑杆调节手臂 J1–J6、机器狗等模型实际提供的可动关节 | 遵守关节轴和限位，固定关节不可调。上游关节带动下游连杆及已安装工具，底座不漂移 |
| R06 末端装配 | 选择法兰或安装点，绑定或拆卸夹爪，可微调局部 XYZ 偏移和安装角度 | 允许符合展示目的的少量错位。更换姿态或重载后仍保持相对安装关系。具备有效驱动定义时显示开合控件，联动指随动；静态几何只调安装姿态 |
| R07 空间检查 | 切换视角目视检查，在不同零件表面选择两点 | 显示同一场景版本下的三维直线距离。空白点、过期画面不返回误导值。标明未校准资产的量测局限 |
| R08 保存与提交 | 最终保存可编辑档，按指定版本提交作品，后续可继续编辑 | 可复原资产版本、尺寸、实例、关节和装配关系。已提交快照保持独立，授权预览与提交时一致 |
| R09 权限与展示 | 团队编辑自己的项目，评委只读已授权作品 | 跨团队访问及评委写入被拒绝。受保护模型的几何、源包和可还原模型的导出文件不向未授权用户下发 |
| R10 演示与容量 | 在另一台设备复现浏览器本地版和服务端版，按 75 组工作负载评估 | 仓库包含可移植样例、启动步骤和验证记录。比较交互时延、资源和浏览器实际收到的数据。明确测试环境与并发假设 |

## V2 工作台补充验收

- 四步引导覆盖建立场景、加入机械臂或末端、组装、前往复赛；每类可重复加入，不限制为一个模型。展示动画默认不自动播放，前后步恢复真实示范状态。
- Robot Library 依官方来源与授权清单上架；支持机械臂、夹爪、末端工具、灵巧手、四足、零件，旧记录无类别时显示未分类。编辑器只在展开分类后分页加载；厂商多选取并集，再与类型及名称取交集。库资产静态时没有关节滑杆，不把静态工具标成可动。
- Robot Library 管理员使用远端搜索单选厂商，可新建厂商与类别。上载由第一方 API 鉴权并写入私有 MinIO，路径按固定 ASCII 厂商 ID／类别 ID／资产 ID，和显示名称分离；详见[管理上传](library-admin.md)。本机示范只读，正式官网权限定标与素材再发布另验。
- 模型库浏览将分类、可见厂商与模型名称联动；搜索结果分页不影响可选厂商。模型统一用与「我的模型」相同的六向放大和滚轮换图。按模型保存的参考链接与原厂选型目录分开，外部目录不表示已上架；见[选型指引](robot-library-selection.md)。
- 任务中心按状态、来源（全部／Image/Video／Text）和模型名称进行服务端组合筛选；更改筛选后回到第 1 页。任务列表仅在可见且有未完成任务时每 60 秒自动同步；当前筛选隐藏进行中的任务时仍会同步。页面刷新、等待轮询与失败重试是不同动作，失败重试不得创建重复任务。
- 六视图默认 PNG；放大后仍可切换其他视角。挑选参赛后使用页内确认列，只传所选组装 ID／版本到同源报名地址，不自动报名。软删除不向新列表或选择者显示，保留已有组装固定的引用。
- Web 拖曳期间只移动服务端 PNG 的二维画层；放手时保持当前位置，直到匹配的新 PNG 解码后原子替换。离线 HTML 的 Canvas 2D 渲染是独立示范。详见[關鍵技術鏈路](technical-pipeline.md)和 [URDF XML／Mesh 示例](urdf-worked-example.md)。

## R04 尺寸规则

| 来源 | 尺寸权限 | 关节与安装 |
|---|---|---|
| Robot Library 的所有模型，包括手臂、机器狗、夹爪 | 实物尺寸永久锁定。组合、复制或父节点缩放均不得改变其尺寸 | 允许平移、旋转、安装及模型支持的关节调节 |
| 平台生成的机台、环境、工具等，包括 GLB、URDF 和带 Joint 的模型 | 默认勾选等比。改一轴按当前比例同步其余两轴。取消勾选后可单独输入 X、Y、Z | 校准后保持安装点、关节运动与显示一致。开合量和外形尺寸分别控制 |
| 用户直接上传的模型 | 沿用现有校准能力。若引用受锁定的库资产，保留来源限制 | 独立上传件的最终授权策略见 Q3 |

例如生成件原尺寸为 100 × 60 × 40 mm。将 X 改为 150 mm，等比后为 150 × 90 × 60 mm。取消等比后再将 Y 改为 80 mm，应为 150 × 80 × 60 mm。旋转镜头、机器人调姿或夹爪开合不得改写校准值。

## 本期范围与待确认项

- 仅手动调姿和静态装配。无需轨迹记录、播放、规划、验证、逆运动学、动力学或真实机器人控制。
- 以目视检查为主。自动碰撞提示不属于核心验收。不得将包围盒重叠直接判作真实碰撞，重建场景不能用于实机安全认证。
- Q1　厂商资产能否分发至浏览器，哪些模型必须留在服务端？确认前双模式演示使用合成或授权样例。
- Q2　下游 CAD 软件、目标文件格式、实体或网格要求、装配层级与允许下载的角色是什么？含受保护零件时需同步确认交付边界。
- Q3　外部上传件的尺寸权限、安装容差和目标精度需确认。未定项不得自行写成已验收规则。

## V2 定版：优先适用

产品交互基线为前端原型 54191bc，详见 [V2 生产契约](v2-production.md)。与旧表冲突时以 V2 为准：工作台指引不锁步骤和类别数量；Robot Library 可将标准件加入本次清单；待确认生成结果只提供六张正交图片。删除保留数据库记录和私有对象，已保存的固定版本可重开。带原生关节的生成件仅提供可一致处理的等比校准，普通静态资产继续支持独立 XYZ。

## V2.3 生產契約補遺（2026-12-23）

- R01–R12：跨倉正式規格由 API 倉庫的 Image2CAD_API_v2.3.md、workshop-platform-api-v2.3.md 與 workshop-pg-v2.3.md 定義；早期路徑和重試敘述僅保留歷史，不作新實作契約。Render 僅接受 API 服務的私有同步請求，不使用 PG Job 或 AI quota，也不替 AI 生成結果補作六視角。
- R02/R04/R05：Render 接收已授權、校驗過的 GLB／URDF／ZIP／7z，不接收使用者／瀏覽器的 Bearer、MinIO 路徑或外部 URL。尺寸、位置、測量、視窗跨度為 mm；旋轉度、關節弧度／米。軸向固定 X-right/Y-up/+Z-front，正交六視角 512×360 PNG；正、反、左右的相機 up=+Y，頂底均 up=-Z。
- R09：所有公開 API 拒絕模型幾何；Render 私有 binary 僅供受信 API 處理。生產禁用 demo，GET /health 僅為內部探針，不授權業務操作。標準庫尺寸鎖定由 API 授權、尺寸規則與保存交易強制，Render 不以客戶端自行宣稱的來源作信任依據。
- R10：容量預算仍為每個 GLB 最多 100 萬面、可見場景最多 150 萬面，實際併發需按 CPU/RSS/流量量測後定標；不可把單次本機實驗當作正式 75 組 SLA。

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

### V2.4 protected preview contract (2026-12-24)

New platform imports, Robot Library uploads and assembly preview generation use seven true rendered views: front, back, left, right, top, bottom and iso. Legacy six-view assets remain readable without regeneration. The seventh preview is an orthographic camera facing the same centered scene from positive X, Y and Z, with equal-axis foreshortening and projected positive Y up. The editor's historical interactive iso preset is unchanged. Browser clients receive PNGs and approved scalar metadata only; private geometry and render authorization do not reach browsers. AI-generated seven-view output comes from the generation services, not this renderer.
