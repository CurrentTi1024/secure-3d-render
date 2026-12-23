# 技术决策记录

2026-12-16 · 适用于三个仓库。业务范围见[需求](requirements.md)，落地情况见[进度](progress.md)。决策生效与功能验收分开记录。

## 已确认

| 编号 | 决策 | 原因与影响 |
|---|---|---|
| D01 | Render main 的五份文档为共享基线 | 各会话开发前读同一版本，完成后同步进度、测试和变化。按需求编号交接 |
| D02 | R02、R05 跨格式装配保留关节树，采用手动正向运动学 | 替代原先将全部运动学排除在复赛外的范围。静态转换会丢失可调关节信息。手臂、机器狗按实际关节驱动 |
| D03 | R04 按资产来源管尺寸 | Robotic Library 全部锁定。平台生成件含带关节模型默认等比，取消后可独立调 XYZ。替代早期夹爪仅等比方案 |
| D04 | R06 夹爪挂到末端安装点，允许姿态及位置微调 | 调整安装角度不改变实物尺寸。仅有效可动结构提供开合，静态 GLB 不凭外形推断开合 |
| D05 | R07 以目视和两点量测检查布局 | 包围盒对不规则外形会误报，不作为碰撞结论。精细碰撞检测暂不列入交付 |
| D06 | R08 提交当前装配姿态，保留可编辑草稿 | 不要求记录或播放运动轨迹，不做自动求解和路径验证。旧原型回放不纳入本期 |
| D07 | R09–R10 保留双模式演示 | 浏览器本地绘制使用可分发样例。保护路径采用服务端 VTK 与图像回传。生产选择仍需依据授权与实测 |
| D08 | 交互降面与最终精度分离 | 轻量副本加速预览，完整资产用于量测和导出。降面失败时回退，禁止覆盖完整模型 |

## 2026-12-16 · 交互与保存补充

| 编号 | 规则 | 理由与验证 |
|---|---|---|
| D09 · R01、R11 | 生成结果先暂存，保存或废弃互斥 | 替代生成即入库，API 与前端验证重复确认、废弃、重试和重名 |
| D10 · R11 | 三个列表每页 9 项，模型用卡片，任务用表。我的模型包含两个标签，编辑器按三库搜索 | 替代 6/8 分页及单独组合菜单。只在编辑器添加，前端与 API 核对分页和预览请求 |
| D11 · R03–R05、R12 | 工作副本仅最终保存。单档更新原资产，组装覆盖当前清单和派生结果，另存才新建。实例尺寸互不影响 | 明确 D03、D06 的作用域，替代同源同步缩放。三仓验证重复引用、冲突、重开、原件与已发布快照不变 |
| D12 · R03、R05、R07 | 右拖有选择时移动对象，否则平移画布，Shift 左拖备用。底部视角显式开关。关节松手请求一次 | 替代右键始终移动画布与关节连续请求。验证七视图、帧序号与请求数。D08 仅适用于轻量预览 |
| D13 · R02、R12 | 导入组装复制实例，保持相对位姿和安装，重新分配 ID | 避免来源修改连带改变新场景。校验不可自引，整批可撤销 |

## 2026-12-17 · 生成原档、导入与接口

- D14 · R01–R02。图像与视频重建交付 GLB。Text to CAD 可直接生成 URDF、URDF ZIP 或 GLB。带依赖的 URDF 使用一个 ZIP，保留完整原始定义和依赖，GLB 可作派生快照。
- D15 · 三仓。公共 JSON 采用 code、message、data。业务结果 HTTP 200，成功 code=0，失败按 HTTP 同义数字编码。权限 HTTP 401，外层错误保留原状态。具体例子见 design.md §1.2。

## 未决事项

Q1 厂商保密与分发范围、Q2 CAD 格式与交付权限、Q3 校准范围及精度，统一维护在 [requirements.md](requirements.md)。官网嵌入方式与生产 GPU 配置仍待联调和压测。不得将建议值作为采购或上线承诺。

## 变更规则

新增决策时记录日期、编号、关联需求、理由、被替代的旧结论、受影响仓库与验证方式。原有决策被替代时保留历史并标明新编号。

## D16–D19 · V2 定版

- D16：三行是推荐流程，不设必经状态或类型单选；允许重复型号实例，库页可放入组装准备清单。替代 D10 的「只在编辑器添加」。
- D17：标准库锁尺寸，原生关节生成件仅等比校准；静态资产的独立轴功能保留。替代 D03 对关节件独立轴的旧描述。
- D18：预览只发图片；软删除对新浏览与添加不可见，不删除源对象和已有草稿固定版本。
- D19：生产合并从远端 main 的现代目录合并已验证功能，保留 feat/workshop-scene 祖先关系；候选通过后本地 main 才快进。

## D20 · 2026-12-22：可寻址导航与错误隔离

正式 Web 的页面切换从 React 单一 tab 状态改为浏览器路径；开发演示仍与业务路由分离。已保存目标可重新读取，未保存编辑进入离开保护。预览网关明确区分页面、API 和静态档案，不接受把所有未命中路径都改成 HTTP 200 的兜底规则。

## D21 · V2.3 私有 Render contract（2026-12-23，替代舊路徑）

- 只用 canonical POST /api/v1/render/{action}，內部 GET /health 例外。Business 422 envelope 保持既有語意；401/404/405/408/413/503 保持 transport failure。服務 Bearer 與官網 Token 分開；demo 明確 local only。Render 無持久化任務、AI worker 或 PG 配額。
- 六視角統一為 GLB Y-up、front +Z、right +X，top/bottom up 均為 -Z，使用真實彩色三標記非對稱 fixture 檢查像素方向；不可用「六張 hash 不同」當成朝向正確的唯一證明。
- 上述範圍外的 GLB、URDF 原始載荷、六張預覽、資產 ID 及覆寫的資料庫事務由 API 統一處理；嚴格不把原始幾何給瀏覽器。暫不更改三角面數至未經測試的容量值。正式 API V2.3 與 PG V2.3 規格由 API 倉庫維護。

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
- 2026-12-23 candidate-only native visual LOD: prefer original exact native visuals whenever legacy static-only display allocation fits. For separate `URDF_DISPLAY_LOD=1` tests, allocate per native visual conservatively and retain source indices under bidirectional sampled geometry/attribute checks. Protect degenerate vendor visual in its entirety instead of removing faces from the original. Exact geometry and collision policy, production default and all existing limits remain unchanged until later formal target validation. [Evidence](native-link-lod-candidate.md).
