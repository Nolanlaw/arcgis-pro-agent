# `Nolanlaw/arcgis-pro-agent` 终极能力法医审计、多学科系统重构与全网 SOTA（v2.1 `GeoOS / Spatial ACI`）架构及实施计划书

> **文档版本**：`v2.1`（已纳入 Codex CLI `0.172.0 / gpt-6.2-sol max` 异构交叉只读严审、源码/官方一手文档纠偏与反保守辩证综合）  
> **审计基线**：GitHub 私有仓库 [`Nolanlaw/arcgis-pro-agent`](https://github.com/Nolanlaw/arcgis-pro-agent)（实查远端 `main == v0.9.1 == 5925442695a9010272177f5bf3203ae5c0f8dcee`，发布于 `2026-11-02`）、本机源码 [`deliverables/github-source-0.9.1`](file:///e:/临时文件（processing）/三维建模/arcgis-pro-agent/deliverables/github-source-0.9.1/README.md)、本机安装运行时 `installed-0.9.0`（内含应用 `0.9.1` / Add-in `0.9.0`）及本机 ArcGIS Pro `3.7.0.1901`（`E:/ArcGIS/Pro37`，自带 `arcgis 2.4.3`、`python-duckdb 1.3.2`、`PyArrow 22`）二进制与 DAML 元数据  
> **目标函数**：突破当前“强工程纪律的单机地学工作台（TRL 6–7）”，打造全网在**专业能力完备度、空间语义零失真、Agent 交互效率（ACI）、百 GB 生产规模、系统安全韧性、视觉制图闭环、企业云端贯通与可复现同场评测**八个维度全面登顶的 **ArcGIS Pro Agentic Operating Environment**。

---

## 执行摘要：正面、严谨、不粉饰的终极回答

### 核心问题：它现在能不能做到「专业人士用 ArcGIS 的所有事情」？

| 评估维度 | 当前 `v0.9.1` 量化评估 | 证据口径 | 关键事实依据 |
| :--- | :---: | :--- | :--- |
| **冻结 126 项业务覆盖率** | **106 / 126（84.1%）** | **已核实硬指标** | `coverage-current.json` 实算：106 `VERIFIED_CASE`、14 `NEEDS_RESOURCE`、2 `PARTIAL_VERIFIED`、2 `DEFERRED_BY_USER`、1 `ROUTE_ONLY`、1 `NOT_VERIFIED` |
| **单机桌面理论可达率** | **~85% – 90%** | 架构先验估计（待同场基准校准） | 拥有 2,028 个已发现 GP 工具（外层目录缓存）、79 份 DAML 文件、原生 CIM 读写、编辑/草图/布局/体素/动画/宗地/知识图谱、`worker.script` 及独立进程 UIA/WGC 逃生舱 |
| **全生态 ArcGIS 理论可达率**（含 Enterprise/Portal/Web/Mobile） | **~58% – 65%** | 架构先验估计（待同场基准校准） | 未验 20 项中 **12+ 项集中于 Enterprise/Portal/Web Layer/Branch Versioning/Field Maps/Web Apps**，且无 `arcgis` Python API (`GIS("pro")`) 一等集成 |
| **专业人士级自主工程胜任度**（高速、流畅、大规模、低错交付） | **~60% – 68%（TRL 6–7）** | 架构先验估计（待 Week 1–2 三组实测标定） | 受制于下文实证解剖的 **17 处源码级硬伤**（含 Codex 交叉审出的 3 项高危并发/持久状态缺陷：未知结果资源锁穿透、`restore_operation` TOCTOU 窗口、安装根强耦合管道/历史库） |

> **先肯定真实含金量**：与全网同类项目（`Knight60/ArcGIS-Pro-MCP`、`joshisman0925/arcgis-pro-mcp`、`muend/arcgis-mcp-bridge`、`nicogis`、`qgis_mcp`、`blender-mcp`）横向对比，你的 `v0.9.1` 在**分布式故障语义（`operationKey` 幂等、SQLite WAL、`outcome_unknown` 禁重放）、空间基准门禁（禁裸 `Project_management`、强制显式基准变换）、原生产物可编辑性（APRX/PAGX/LYRX/`.atbx`）与地学深水区独立读回验真（106/126、146 个生产/控制/验证脚本）**上，已建立极具辨识度的工程护城河（具体领先幅度须由第七章同场基准实测确立，不以估算代替实证）。  
> **再直指天花板**：它目前是一座**“强防御单机精密工作台”**，但同时存在**两类必须同时攻克的结构问题**：一方面是在优势交界处仍暗藏 **3 个高危并发/持久窗口**（`outcome_unknown` 后的同资源写穿透、非原子提交与取消竞态、`restore_operation` TOCTOU）；另一方面是过度保守带来了**高昂的交互往返税、读写队头阻塞、大数据全量哈希瓶颈与企业/视觉/代码合成能力缺口**。本计划书的核心思想是：**“以 Codex 级严密性堵死所有底线漏洞，以 GeoOS 级野心突破全部能力与体验天花板”**。

---

## 第一章：现状全量法医级审计（源码 × 专业能力 × Pro 3.7 二进制实证）

### 1.1 仓库、运行时与配置漂移实证盘点

对本机工程与 GitHub 远端逐项核验后的完整资产快照：

- **配置管理漂移与运行耦合（高优先级治理项）**：
  - 仓库根目录 [`package.json`](file:///e:/临时文件（processing）/三维建模/arcgis-pro-agent/package.json) 仍滞留在早期版本 `0.3.0`；
  - GitHub 远端 `main` 与最新 Release `v0.9.1` 实测为 `identical`（提交 `5925442695a9010272177f5bf3203ae5c0f8dcee`），对应本机导出目录 [`deliverables/github-source-0.9.1`](file:///e:/临时文件（processing）/三维建模/arcgis-pro-agent/deliverables/github-source-0.9.1/package.json)（含 36 个顶层测试相关文件、146 个 `examples/local-workflows/*.py` 生产/控制/验证脚本、**20 个 Add-in `.cs` 源文件** + `.csproj` + `Config.daml` 共 22 项、27 个顶层 Node/Python 核心模块）；
  - 全局 MCP 配置 [`mcp_config.json`](file:///C:/Users/zhipe/.gemini/config/mcp_config.json#L64-L72) 中 `arcgis_pro_geoscience` 指向目录名 `installed-0.9.0`（内含应用 `0.9.1` / Add-in `0.9.0`）。**关键架构注意（Codex 复核命中）**：[`src/client.mjs:8-9`](file:///e:/临时文件（processing）/三维建模/arcgis-pro-agent/deliverables/github-source-0.9.1/src/client.mjs#L8-L9) 直接以安装根路径哈希派生 Named Pipe 名且把 `state/jobs.sqlite` 放在安装根下，因此**绝不能为“改名好看”直接重命名 `installed-0.9.0`**，必须先解耦 `installRoot` 与 `stateDir/dataDir`！
- **C# Add-in 代码结构画像（20 个 `.cs` 文件，约 2,400 行）**：
  - 核心入口：[`ConnectorModule.cs`](file:///e:/临时文件（processing）/三维建模/arcgis-pro-agent/deliverables/github-source-0.9.1/vendor/arcgis-pro-mcp/addin/ConnectorModule.cs)（82L）、[`ProTools.cs`](file:///e:/临时文件（processing）/三维建模/arcgis-pro-agent/deliverables/github-source-0.9.1/vendor/arcgis-pro-mcp/addin/ProTools.cs)（286L，19 次 `QueuedTask.Run` / 11 次 `UI()`）、[`AgentTools.cs`](file:///e:/临时文件（processing）/三维建模/arcgis-pro-agent/deliverables/github-source-0.9.1/vendor/arcgis-pro-mcp/addin/AgentTools.cs)（297L）、[`DataTools.cs`](file:///e:/临时文件（processing）/三维建模/arcgis-pro-agent/deliverables/github-source-0.9.1/vendor/arcgis-pro-mcp/addin/DataTools.cs)（200L）、[`ProjectObjectTools.cs`](file:///e:/临时文件（processing）/三维建模/arcgis-pro-agent/deliverables/github-source-0.9.1/vendor/arcgis-pro-mcp/addin/ProjectObjectTools.cs)（190L）、[`GpProgressTools.cs`](file:///e:/临时文件（processing）/三维建模/arcgis-pro-agent/deliverables/github-source-0.9.1/vendor/arcgis-pro-mcp/addin/GpProgressTools.cs)（164L）、[`GeometryTools.cs`](file:///e:/临时文件（processing）/三维建模/arcgis-pro-agent/deliverables/github-source-0.9.1/vendor/arcgis-pro-mcp/addin/GeometryTools.cs)（134L）、[`LayerTools.cs`](file:///e:/临时文件（processing）/三维建模/arcgis-pro-agent/deliverables/github-source-0.9.1/vendor/arcgis-pro-mcp/addin/LayerTools.cs)（133L）、[`LayoutAuthoringTools.cs`](file:///e:/临时文件（processing）/三维建模/arcgis-pro-agent/deliverables/github-source-0.9.1/vendor/arcgis-pro-mcp/addin/LayoutAuthoringTools.cs)（126L）、[`ArcadeBatchTools.cs`](file:///e:/临时文件（processing）/三维建模/arcgis-pro-agent/deliverables/github-source-0.9.1/vendor/arcgis-pro-mcp/addin/ArcadeBatchTools.cs)（121L）等。
- **`coverage-current.json` 126 项真实分布**：
  - `VERIFIED_CASE`：**106**（覆盖 A001–A084 大多数单机核心与 B001–B042 几乎全部地质/矿业/水文/遥感地学场景）；
  - `NEEDS_RESOURCE`：**14**（A013 企业版本编辑冲突、A052 企业 UN、A058 企业 KG、A065 Indoors 定位设备、A071 企业栅格/要素分析、A073 GeoAnalytics Server 遗留停用、A075 门户 Web Layer/Map/Scene 发布、A076 Workflow Manager/复制、A078 GNSS 串口采集、A079 Field Maps/Survey123 同步、A080 Dashboards/StoryMaps/ExB、A081 Web Tool/Locator/Server 发布、A083 StreetMap Premium 商业包、B039 野外离线地质调查回传）；
  - `PARTIAL_VERIFIED`：**2**（A061 Publisher 移动端闭环、A068 S-57/纸海图与 IHO 语义认证）；
  - `DEFERRED_BY_USER`：**2**（A062 Data Interoperability/FME、A063 Arc Hydro）；
  - `ROUTE_ONLY`：**1**（A047 Sentinel-1 原始复数 SLC 原生 DInSAR 整链）；
  - `NOT_VERIFIED`：**1**（A032 第二台独立物理机/不同 Pro 版本/多宿主验收）。

### 1.2 超越 126 项矩阵：ArcGIS Pro 专业人士 16 维全景能力审计（含「未知盲区」）

要回答“能否做到专业人士用 ArcGIS 的所有事情”，不能只看自己定义的 126 项检查表，必须对照 **ArcGIS Pro 3.7 全部 37 个原生扩展目录**与全球 GIS 专业岗位的真实日常工作流进行全景扫描：

| # | 专业领域 | `v0.9.1` 原生一等能力 | 仅靠 `worker.script` / 原始 CIM / UIA 勉强可达 | **真正缺失或严重不足的专业核心能力（含 126 项外盲区）** |
| :---: | :--- | :--- | :--- | :--- |
| 1 | **工程、目录与数据源连接** | 工程打开/另存、地图/场景/布局/独立表管理 | 文件夹/DB/云存储连接配置 | **多工作区外部卷挂载**（无须拷盘）；`.sde`/云存储/OGC WMS-WMTS-WFS-OGC API Features 连接管理；断链批量自动修复（`updateConnectionProperties`） |
| 2 | **矢量属性查询与 SQL** | `query_features` / `select_features`（仅 `AND` 标量） | `worker.gp` / `worker.script` | `DataTools.cs` **缺 `OR`/`LIKE`/`IN`/`BETWEEN`/日期比较、`SpatialQueryFilter`（相交/包含/缓冲查询）、`GROUP BY` 聚合统计、Cursor Keyset 分页** |
| 3 | **矢量几何与测绘编辑** | modify/split/reshape/merge/delete、真圆弧、草图、捕捉 | COGO 平差、3D 要素编辑 | **Annotation 注记要素类与 Dimension 尺寸要素类**；COGO 导线平差与宗地闭合差控制；**>100 要素批量流式事务编辑**；**Map Topology 临时拓扑联动编辑** |
| 4 | **地理数据库与数据工程** | 域/子类型/拓扑/属性规则/PostGIS 查询图层 | 关系类/附件/归档/索引 | **Contingent Values（条件值）**；**Data Engineering 字段分布/偏度/异常值/相关性矩阵**（Pro 3.7 有原生 `ArcGIS.Desktop.DataEngineering.dll`）；**Schema Lock 进程级溯源与自动解除辅助** |
| 5 | **高级制图与符号系统** | Simple / 2 色线性 Graduated、整树 `get/set_cim` | 其余全部渲染与标注 | **缺 90% 专业制图原语**：UniqueValue、自定义分级、比例/分级符号、点密度、热力图、Bivariate、Dictionary、栅格拉伸/RGB/分类渲染、**Maplex 标注引擎调优（弯曲河流/避让权重/注记转 Annotation）**、`.stylx` 样式库检索与应用、比例尺显示范围、Popup Arcade 卡片、Display Filter |
| 6 | **出版级布局与图册** | 新建布局、地图框、Arial 黑字文本框、基础图例 | 地图系列、CMYK/表框脚本 | `LayoutAuthoringTools.cs` **缺指北针、比例尺、地图格网/经纬网（Graticule）、表框、图表框、图片/Logo、动态文本（`<dyn>`）、鹰眼范围指示框（Extent Indicator）、辅助线/页边距、字体/颜色/光晕/对齐配置**；`ViewTools.cs` **缺 GeoPDF、嵌入字体开关、CMYK 色彩配置、AIX（Adobe Illustrator 交换）、SVG、GeoTIFF 导出** |
| 7 | **2,000+ GP 与 ModelBuilder** | `run_gp_generic`/`worker.gp`/DAG/部分 `.atbx` | 复杂多值 `.atbx` | **语义+中文+I/O 类型检索**；**命名参数调用**（当前仍靠易错位的位置数组）；`.atbx` 中 `Intersect`/`Union`/`Append`/`MosaicToNewRaster` 多值连接与文件/图层中间变量被硬阻断；**Batch Geoprocessing 与 Scheduled GP** |
| 8 | **影像、遥感与栅格函数** | 块统计、单点分类/DSM/SBAS/DLPK 配方 | 镶嵌数据集、正射校正 | **Raster Function Chain (`.rft.xml`) 一等动态无落盘处理**（Pro 3.6/3.7 遥感最核心生产力）；**Mosaic Dataset 接边线（Seamlines）与匀色平衡**；**Georeferencing（影像/CAD 控制点配准与 RMS 误差迭代优化）**；原始复数 SLC 原生 DInSAR 整链（A047） |
| 9 | **三维场景、点云与 BIM** | 相机、体素剖切/等值面、3D 探索、动画 MP4 | LAS 分类脚本、Multipatch | **Pro 3.7 新增 LAS 点云交互选择与剖面图联动**；**BIM/Revit/IFC 建筑分层/楼层过滤/语义属性查询**；**Integrated Mesh / I3S Scene Layer Package (`.slpk`) / 3D Tiles 生产与验收**；场景光照/大气/水体/阴影/地面透明控制 |
| 10 | **交互图表与时空统计** | 无原生图表能力 | Python 脚本生成静态图 | **原生 Pro `CIMChart` 10 大图表**（散点、柱状、箱线、直方、折线、矩阵热图、日历热图、Data Clock、剖面图、QQ 图——Pro 3.7 有 3.1 MB `ArcGIS.Desktop.Charts.dll`）；**Space-Time Cube 时空立方体与新兴热点分析**一等工作流 |
| 11 | **网络、宗地、LRS 与行业扩展** | 单机 Trace/UN/Parcel/LRS/KG/BIS/S-101 | Data Reviewer/LocateXT/GeMS | **Business Analyst / Territory Design / GeoEnrichment**；企业多用户 UN 子网更新与逻辑图模板管理；生产级 S-57/S-101 IHO 语义校验；Indoors 室内路网；无 FME 时的开源高保真 ETL（DuckDB/GDAL/GeoParquet） |
| 12 | **Portal / Enterprise / Web GIS** | 仅 `add_layer` 加载只读 HTTPS 服务 | 几乎空白 | **`arcgis` Python API (`GIS("pro")` 复用活跃门户凭据)**；**Web Layer / Web Map / Web Scene / Vector Tile / `.sd` 打包与发布**；**Branch/Traditional Versioning 建版本/协调/冲突审查/提交**；Enterprise 栅格/要素分析；Field Maps/Survey123 离线包与同步；Dashboards/Experience Builder/StoryMaps |
| 13 | **Pro 内 Notebook 与实时 `CURRENT` Python** | 外部 `worker.script`（声明不支持 `CURRENT`） | 无 | **受治理的会话内 `CURRENT` Python / Notebook (`.ipynb`) 执行与 `arcpy.mp`/`arcpy.ia`/`arcpy.sa`/`arcpy.nax` 实时协同**；Conda/Python 环境探测与隔离依赖管理 |
| 14 | **地学/地质/矿业/水文垂直纵深** | **全网最强**：钻孔/测斜/剖面/隐式 3D/PRB/GeMS | 146 个脚本散落于 `examples/` | 缺乏将 146 个脚本抽象为**版本化、可发现、可参数组合、带独立契约的 Recipe Plugin Registry** |
| 15 | **大数据规模与高并发性能** | 仅适合 MB 级合成/小样本工程 | 无 | **GB–TB 级外部数据零拷读取**、百图层工程 $O(1)$ 上下文感知、暖 Python 池消除冷启动、读写并发解耦 |
| 16 | **多模态视觉感知与人机混合协同** | WGC 窗口截图（仅限 UI 操控） | 人工肉眼看导出的 PNG/PDF | **自动制图美学与几何审图闭环（CartoCritic）**；**Pro 内 WPF Agent Companion DockPane**；MCP Apps 交互式地图/Diff 预览卡片 |

---

### 1.3 源码级 17 处核心硬伤精确解剖（逐行取证，含 Codex 复核新增 3 项高危并发缺陷）

以下全部来自对 [`deliverables/github-source-0.9.1`](file:///e:/临时文件（processing）/三维建模/arcgis-pro-agent/deliverables/github-source-0.9.1) 的双模型逐文件交叉代码审计：

| 编号 | 精确源码位置 | 代码级病理描述 | 真实生产后果（区分实证与估算） |
| :---: | :--- | :--- | :--- |
| **D01** | [`src/mcp.mjs:10-23`](file:///e:/临时文件（processing）/三维建模/arcgis-pro-agent/deliverables/github-source-0.9.1/src/mcp.mjs#L10-L23), [`src/engine.mjs:453-463`](file:///e:/临时文件（processing）/三维建模/arcgis-pro-agent/deliverables/github-source-0.9.1/src/engine.mjs#L453-L463) | **普通能力 3 轮以上往返税**：虽 `discover_instances`/`inspect_context`/搜索/描述已直通，但所有 40+ 普通只读能力（`get_fields`/`query_features`/`get_cim`/`worker.describe`/`evaluate_arcade` 等）仍强制走 `prepare → start_job(必返 queued) → get_job` | 常规多步探索任务产生大量无意义轮询与上下文开销（精确 Token/延迟降幅将在 Week 1–2 同场基准实测标定） |
| **D02** | [`src/engine.mjs:287-307,452,487`](file:///e:/临时文件（processing）/三维建模/arcgis-pro-agent/deliverables/github-source-0.9.1/src/engine.mjs#L287-L307), [`src/gp_contract.mjs:52,91-108`](file:///e:/临时文件（processing）/三维建模/arcgis-pro-agent/deliverables/github-source-0.9.1/src/gp_contract.mjs#L91-L108) | **大数据规模悬崖**：`inside()` 为词法根限制（强迫外部数据暂存进安装根）；进入 `.gdb` 后递归对**全部非 `.lock` 清单文件**做两次流式全量 SHA-256（`prepare` 一次、`execute` 一次），且未覆盖执行间隙的新增文件与跨文件一致性 | 几十 GB 生产地理数据库/影像面临高昂搬运成本与分钟级重复哈希耗时 |
| **D03** | [`AgentTools.cs:22,82-94`](file:///e:/临时文件（processing）/三维建模/arcgis-pro-agent/deliverables/github-source-0.9.1/vendor/arcgis-pro-mcp/addin/AgentTools.cs#L82-L94) | **粗粒度全局上下文指纹**：每次 `Context()` 在主 CIM 线程（MCT）上序列化**活动地图全部扁平图层 + 工程全部布局的完整 CIM JSON** 拼成单一 `fingerprint`，并在 `prepare` 与 `Guard` 执行两次 | $O(N_{\text{active\_layers}}+N_{\text{layouts}})$ MCT 开销；百图层工程延迟飙升且极易因无关图层变更触发误报 `STALE_CONTEXT` |
| **D04** | [`engine.mjs:464-479`](file:///e:/临时文件（processing）/三维建模/arcgis-pro-agent/deliverables/github-source-0.9.1/src/engine.mjs#L464-L479), [`bridge.mjs:5-13`](file:///e:/临时文件（processing）/三维建模/arcgis-pro-agent/deliverables/github-source-0.9.1/vendor/arcgis-pro-mcp/bridge.mjs#L5-L13), [`ConnectorModule.cs:14,63-71`](file:///e:/临时文件（processing）/三维建模/arcgis-pro-agent/deliverables/github-source-0.9.1/vendor/arcgis-pro-mcp/addin/ConnectorModule.cs#L63-L71) | **三层串联队头阻塞**：`engine.mjs` 给普通作业加全局 `pro:<pid>` 资源锁、`bridge.mjs` 按 PID 串联 Promise、`ConnectorModule.cs` 在整个 `ExecuteAsync` 期间独占信号量。尽管 `AgentTools.cs:248` 已把长 GP 放上 `GPThread`，三层外围锁仍把全部只读查询卡死 | 长耗时 GP/导出运行期间，所有常规只读观测（`get_map`/`query_features`/`get_cim`）被迫无限等待 |
| **D05** | [`src/engine.mjs:571-587`](file:///e:/临时文件（processing）/三维建模/arcgis-pro-agent/deliverables/github-source-0.9.1/src/engine.mjs#L571-L587), [`src/arcpy_worker.py:19-33`](file:///e:/临时文件（processing）/三维建模/arcgis-pro-agent/deliverables/github-source-0.9.1/src/arcpy_worker.py#L19-L33) | **单次调用冷启动 `import arcpy`**：虽 `model_create`/`model_inspect` 跳过导入且单个 `worker.workflow` 共享进程，但跨工具调用（如 `describe` → `gp` → `verify`）每次重启 Python 重载 Esri C++ DLL 与许可检查 | 多步非 DAG 探索链路反复支付冷启动延迟（实测分位数纳入 Week 1–2 基线） |
| **D06** | [`src/engine.mjs`](file:///e:/临时文件（processing）/三维建模/arcgis-pro-agent/deliverables/github-source-0.9.1/src/engine.mjs)（589L / 65 KB）, [`ProTools.cs:52-87`](file:///e:/临时文件（processing）/三维建模/arcgis-pro-agent/deliverables/github-source-0.9.1/vendor/arcgis-pro-mcp/addin/ProTools.cs#L52-L87) | **单体高耦合与样板重复**：65 KB 压缩式 `engine.mjs` 混杂持久层/调度/校验/80+ 能力分支/恢复；`ProTools.cs` 复制 5 遍 `UiResults[key]` 包装；146 个脚本散落 `examples/` | 高演化阶段改动爆炸半径大，应按行为边界以 Strangler Fig 渐进拆解 |
| **D07** | [`src/engine.mjs:226-236`](file:///e:/临时文件（processing）/三维建模/arcgis-pro-agent/deliverables/github-source-0.9.1/src/engine.mjs#L226-L236), [`runtime_tools.py:79-99`](file:///e:/临时文件（processing）/三维建模/arcgis-pro-agent/deliverables/github-source-0.9.1/src/runtime_tools.py#L79-L99) | **子串匹配与位置数组传参**：2,028 GP 仅支持英文子串匹配；`worker.gp` 与 `run_gp_generic` 外部仍依赖易错位的位置数组（虽 `runtime_tools.py` 已读 `GetParameterInfo` 跳过派生输出） | 中文需求、专业同义词、I/O 类型反查失灵；长参数 GP 极易错位 |
| **D08** | [`DataTools.cs:15-37,66-100`](file:///e:/临时文件（processing）/三维建模/arcgis-pro-agent/deliverables/github-source-0.9.1/vendor/arcgis-pro-mcp/addin/DataTools.cs#L15-L100), [`ArcadeBatchTools.cs:75-117`](file:///e:/临时文件（processing）/三维建模/arcgis-pro-agent/deliverables/github-source-0.9.1/vendor/arcgis-pro-mcp/addin/ArcadeBatchTools.cs#L75-L117) | **查询谓词/分页弱 + 批改 2N 游标查询**：`Where()` 缺 `OR/LIKE/IN/Date/SpatialQueryFilter`；分页是 $O(\text{offset})$ 无序线性跳过且缺快照契约；`EditFeatureBatch` 对每行做**修改前与修改后**两次独立 `layer.Search`（2N 次查询），单批硬顶 100 行 | 无法胜任复杂空间过滤、稳定大表分页与千行级高效属性批改 |
| **D09** | [`LayerTools.cs:14,93-114`](file:///e:/临时文件（processing）/三维建模/arcgis-pro-agent/deliverables/github-source-0.9.1/vendor/arcgis-pro-mcp/addin/LayerTools.cs#L93-L114), [`LayoutAuthoringTools.cs:109-123`](file:///e:/临时文件（processing）/三维建模/arcgis-pro-agent/deliverables/github-source-0.9.1/vendor/arcgis-pro-mcp/addin/LayoutAuthoringTools.cs#L109-L123), [`ViewTools.cs:51-68`](file:///e:/临时文件（processing）/三维建模/arcgis-pro-agent/deliverables/github-source-0.9.1/vendor/arcgis-pro-mcp/addin/ViewTools.cs#L51-L68) | **一等制图/导出 SDK 入口过窄**：虽已有 A015 Maplex / A050 图表 / 地图系列脚本案例，但原生一等工具仅覆盖 2 种渲染器、默认 Arial 黑字文本与极简 PNG/PDF 参数（缺 `DoEmbedFonts`/`DoCompressVectorGraphics`/`HasGeoRefInfo`/AIX/SVG/CMYK 与比例尺/指北针/格网/表框/图表框）；`Renderers` 恢复令牌仅存活于单进程内存 | 专业制图被迫退回手写 4 MB 原始 CIM 或散落脚本，易误覆写人工编辑 |
| **D10** | [`src/modelbuilder_reuse/modelbuilder.py:404-427`](file:///e:/临时文件（processing）/三维建模/arcgis-pro-agent/deliverables/github-source-0.9.1/src/modelbuilder_reuse/modelbuilder.py#L404-L427) | **ModelBuilder `.atbx` 特定多值变量连接未闭环**：拒绝 `Intersect`/`Union`/`PairwiseIntersect`/`Append`/`MosaicToNewRaster`/`CompositeBands` 等工具由变量引用连接的特定多值输入与未证实中间类型（虽 `Merge`/`CollectValues` 与部分字面参数已通） | 复杂分支叠置与多波段镶嵌无法直接产出原生可编辑 `.atbx` |
| **D11** | [`ProTools.cs:18`](file:///e:/临时文件（processing）/三维建模/arcgis-pro-agent/deliverables/github-source-0.9.1/vendor/arcgis-pro-mcp/addin/ProTools.cs#L18), [`distribution/manager.mjs:40-55`](file:///e:/临时文件（processing）/三维建模/arcgis-pro-agent/deliverables/github-source-0.9.1/distribution/manager.mjs#L40-L55), [`Config.daml:3`](file:///e:/临时文件（processing）/三维建模/arcgis-pro-agent/deliverables/github-source-0.9.1/vendor/arcgis-pro-mcp/addin/Config.daml#L3), [`src/uia_client.mjs:17`](file:///e:/临时文件（processing）/三维建模/arcgis-pro-agent/deliverables/github-source-0.9.1/src/uia_client.mjs#L17) | **单版本 Pro 3.7 / .NET 10 强耦合**：虽 `ping` 已有 `actions`/`features` 位图，但安装器 `manager.mjs`、`Config.daml`、两份 `.csproj` 与 UIA probe 均硬锁 Pro 3.7 + .NET 10 | 无法兼容 Pro 3.3 LTS–3.6（.NET 8）及未来 Pro 3.8 升级 |
| **D12** | [`src/mcp.mjs:24`](file:///e:/临时文件（processing）/三维建模/arcgis-pro-agent/deliverables/github-source-0.9.1/src/mcp.mjs#L24), [`package-lock.json:525`](file:///e:/临时文件（processing）/三维建模/arcgis-pro-agent/deliverables/github-source-0.9.1/package-lock.json#L525) | **已锁 SDK 能力闲置与现代原语未接线**：依赖 `@modelcontextprotocol/server 2.3.1` 声明中**已内置** `registerResource`/`registerPrompt`/`createMcpHandler`/`ctx.mcpReq.notify`/`inputRequired`，但应用层只用了 tools+stdio；`ext-tasks`/`ext-apps` 仅在 dev 树未接入 | 进度无法在请求期内推流，无法利用 Resources/Prompts/MRTR/Tasks 扩展与现代宿主协同 |
| **D13** | [`src/arcpy_worker.py:181-189`](file:///e:/临时文件（processing）/三维建模/arcgis-pro-agent/deliverables/github-source-0.9.1/src/arcpy_worker.py#L181-L189), [`src/mcp_result.mjs:16-20`](file:///e:/临时文件（processing）/三维建模/arcgis-pro-agent/deliverables/github-source-0.9.1/src/mcp_result.mjs#L16-L20) | **脚本信任边界与载荷直出缺口**：`worker.script` 仅校验入口脚本字节（未覆盖 import/工具箱依赖与副作用），以同用户全权运行；`authorizationScope` 仅为非空说明文本；`mcp_result.mjs` 虽拼了截断摘要，却仍把**完整未缩减 JSON** 塞进文本与 `structuredContent`，既撑爆上下文又无信息流隔离 | 间接提示注入与上下文污染双风险并存 |
| **D14** | 跨全部模块 | **缺前置代价预估、制图美学硬+视觉 Critic、统一追踪与故障仿真 CI**：虽已有 SQLite 事件、`jobs.test.mjs` 基础故障单测与独立读回，但缺跨进程时间线、成本上下界拦截、视觉审图闭环与随机故障交错仿真 | 难提前阻断灾难性大计算与带病图件，回归依赖真机人工 |
| **D15 (Codex 新抓高危)** | [`src/engine.mjs:131-138,206-209,453-479,553`](file:///e:/临时文件（processing）/三维建模/arcgis-pro-agent/deliverables/github-source-0.9.1/src/engine.mjs#L131-L138) | **`outcome_unknown` 穿透资源调度 + 非原子提交 + 取消竞态**：① `this.resources` 仅存进程内存 `Set`，崩溃/重启后释放，允许**新 `operationKey` 继续写入结果尚未知的同一资源**；② `change()` 的 `UPDATE jobs` 与 `INSERT events` 分离，JSON 回执在终态落库前写出，存在撕裂窗口；③ `cancel_operation` 若早于原生取消对象登记返回 `false`，取消意图丢失 | **真实数据损坏风险**：未明副作用被并发覆写，崩溃瞬间日志与状态不一致，取消竞态失效 |
| **D16 (Codex 新抓高危)** | [`src/engine.mjs:434-450`](file:///e:/临时文件（processing）/三维建模/arcgis-pro-agent/deliverables/github-source-0.9.1/src/engine.mjs#L434-L450), [`ProTools.cs:188-196`](file:///e:/临时文件（processing）/三维建模/arcgis-pro-agent/deliverables/github-source-0.9.1/vendor/arcgis-pro-mcp/addin/ProTools.cs#L188-L196) | **比较式恢复 TOCTOU 竞态窗口**：`restore_operation` 先比对旧作业的 `after` 值，再单独调用 `this.prepare()`——两者间隙内的人工修改会被静默吸收为新基线；`save_edits` 先在 MCT 校验再切 UI 线程保存**全部**待保存编辑 | 人机并发操作时仍存在窄窗口静默覆盖或连带提交人工未审核编辑 |
| **D17 (Codex 新抓中危)** | [`src/client.mjs:8-9`](file:///e:/临时文件（processing）/三维建模/arcgis-pro-agent/deliverables/github-source-0.9.1/src/client.mjs#L8-L9) | **软件安装目录与运行态强耦合**：Named Pipe 名与 `state/jobs.sqlite` 全部从安装根派生，未拆分 `installRoot` / `stateDir` / `dataMounts` | 升级或规范化安装目录名（如 `installed-0.9.0` → `installed-1.0.0`）会直接切走活实例与历史对账库 |

---

### 1.4 本机 ArcGIS Pro 3.7 二进制静态取证新发现 & `rea` + IDA Pro 9.1 精准赋能方案

我们已实际对本机 `E:\ArcGIS\Pro37\bin\Extensions\` 进行了零执行只读元数据探查，并确认本机 `E:\IDAPro91\ida.exe` 与 `E:\AI\agent-capabilities\runtimes\rea-6.7.0\node_modules\rea-agents\scripts\rea.mjs` 均已就绪（注：`E:\IDAPro91\idat64.exe` 不存在，需沿用 `ida.exe` / REA 配置；`patch-control.mjs` 旧路径不存在，使用前需按 [`rea/SKILL.md`](file:///C:/Users/zhipe/.gemini/config/plugins/user-skills/skills/rea/SKILL.md) 先核对 REA provider 就绪状态）。

**本次只读探查已拿到 5 项极具战略价值的 Pro 3.7 实证发现**：
1. **`Assistant.daml` + `AIAssistantExtension` / `AIAssistantFunctionAttribute`（实存于 `ArcGIS.Desktop.GeoProcessing.dll`、`ArcGIS.Desktop.Charts.dll` 等模块中）**：Pro 3.7 已内建官方 AI 扩展注册体系，包含 `esri_core_ai_assistant_extension_category`、`esri_ai_sessions_category`（`<!-- addin sesions -->`）与 `AIChartUtilities`！我们可以只读扫描 Pro 3.7 全部 37 个扩展 DLL 中的 `AIAssistantFunctionAttribute`，直接提取 **Esri 官方认为最具价值的 AI 函数语义清单与参数约定**，用于反向校核我们的能力覆盖！
2. **`GPCodeGen.dll`（351 KB）+ `ArcGIS.Desktop.GeoProcessing.dll`（2.91 MB）**：实测包含原生符号 `ModelToPyConverter`、`ExportModelToPython`、`PythonStringFromGPValue`、`IGPModelTool`、`IGPPersistPython`、`MPModel`、`MPSubModel`、`AddModelToolBatch`、`MBFeedbackLink`。配合 IDA Pro 9.1 静态分析，可精确解出 `Intersect`/`Union`/`MosaicToNewRaster` 等多值参数与 Feedback Link 在 `.atbx` 中的序列化格式，**彻底消灭 `modelbuilder.py` 的已知盲区**！
3. **`PythonService.dll`（105 KB）+ `libxeus-python.dll` + `GpPythonCore.dll` + `arrow_python.dll`**：Pro 3.7 原生托管 **Xeus-Python 内核集合（`AfKernelCollection`）与 Apache Arrow Python**！这为评估安全、可中断、流式 stdout 的会话内 `CURRENT` Python 通道（对比 `Knight60` 粗糙的 `Calculate Value` 注入）提供了严谨的一手工程靶点。
4. **`ArcGIS.Desktop.Sharing.dll`（4.67 MB）**：实测包含 `SharingSession`、`AnalyzeSession`、`ShowStageAsOfflineSDToPortal` 与 **`AnalyzePerformanceDrawMetricsViewModel`**（Pro 地图绘制性能诊断器——可帮 Agent 自动定位“为什么这张地图渲染奇慢”！）。
5. **`ArcGIS.Desktop.Charts.dll`（3.13 MB）+ `ArcGIS.Desktop.DataEngineering.dll`（511 KB）**：包含全部 10 种专业图表类型与 `BackgroundGetStatisticsAsync` 数据工程剖析接口。

> **IDA / REA 工程治理铁律**（遵循 Cousot & Cousot 1977 抽象解释理论与 Rice 定理静态分析边界）：
> 1. **公开 API 永远第一**：凡 ArcGIS Pro SDK / ArcPy / CIM / `arcgis` Python API 已公开的能力，绝不走私有未公开入口；
> 2. **只产出“纯数据格式/公开接口适配器”**：优先用 IDA 解读数据格式（如 `.atbx` 多值 JSON、`.rft.xml` 栅格函数 schema、DAML `CanExecute` 前提条件图、错误码映射），这类产出零二进制耦合、零法律/EULA 冲突且跨版本稳健；
> 3. **严禁修改 Esri 原生二进制**：若必须探测内部接口，全部封装在带启动期特征自检（Probe）+ 自动降级开关的独立隔离适配器中，确保 Pro 3.7 → 3.8 升级永不崩溃。

---

## 第二章：全球公开生态深度对标、高手绝招与社区血坑免疫图谱

### 2.1 全球 GIS + 跨行业顶级桌面 MCP 生态深度横评

| 对标对象 | 架构路线 | 标志性绝招（必借鉴） | 真实局限与教训（必规避） |
| :--- | :--- | :--- | :--- |
| **`Nolanlaw/arcgis-pro-agent v0.9.1`** | Node MCP + SQLite WAL Daemon + C# Pro Add-in + 独立 ArcPy + 独立 UIA/WGC | **全网最强事务可靠底座**：`operationKey` 幂等、`outcome_unknown` 禁重放、CRS 强门禁、可编辑 `.atbx`、106/126 实测与地学深水区 | 5 轮交互税、大数据拷盘/双哈希、单写锁阻塞读、冷启动慢、缺 CodeAct/语义检索/制图视觉闭环/Enterprise Portal |
| **`Knight60/ArcGIS-Pro-MCP`** | Pro 内 C# Add-in 直连本地端口 + 三层梯度路由 | **三层速度梯度**：Layer 1 C# ~9 ms、Layer 2 **命名参数** GP、Layer 3 会话内 `CURRENT` Python；Ribbon 面板一键开关；无损 Unicode | 112 工具直灌上下文致工具爆炸；无持久化作业/崩溃恢复/乐观锁/CRS 防线；裸 `execute_arcpy_code` 安全风险极高 |
| **Esri 官方生态（Pro 3.7 Assistant / Enterprise 12.2 MCP / Location Services MCP / Agentic Dev Toolkit）** | Pro 原生 Assistant 扩展框架 + Enterprise Java MCP + 云定位 MCP + 官方文档 MCP | Pro 3.7 SDK 原生 `AIAssistantExtension`；Enterprise 12.2 权限/OAuth 治理；官方 SQL/openCypher 辅助；官方文档/Skill 检索 | 封闭绑定 Esri 商业云与有限模型；对深度 `arcpy.mp`/复杂制图/多步编排与定制科研支持弱 |
| **`qgis_mcp`（`jjsantos01` / `nkarasiak`）** | QGIS Python 插件 + FastMCP | 用 `QgsProcessingAlgRunnerTask` 实现真正的**非阻塞后台空间任务**，长分析绝不冻结 UI 线程 | 缺乏崩溃对账、乐观并发与独立读回验真 |
| **CARTO Agentic GIS** | Cloud Data Warehouse MCP + CLI + Agent Skills | 原生直连 BigQuery/Snowflake/Databricks/DuckDB，大规模云端空间聚合后再下发轻量结果渲染 | 依赖云数仓，无法替代 Pro 本地高精度编辑与出版级制图 |
| **`blender-mcp` / `unreal-mcp` / `unity-mcp`** | 引擎无关本地侧车（`gamedev-mcp-server`）+ 引擎内插件 + 离屏渲染帧抓取 | **强多模态视口闭环**（修改→离屏渲染缩略图→VLM 视觉自检→迭代）；轻量空间包围盒查询替代吐出巨型几何文件 | 工具数膨胀（200+）导致上下文腐化；缺严格事务对账 |
| **`revit-mcp`（`mcp-servers-for-revit`）** | TS MCP Server + C# Add-in + `IExternalEventHandler` | **原子 `Transaction` + 组合 `TransactionGroup`**：整个多步 AI 任务打成一组，人类在软件内按一次 `Ctrl+Z` 即可整组撤回！ | 缺外部大数据处理管线与异步长任务进度流 |
| **Anthropic「Code Execution with MCP」& Cloudflare「Code Mode」** | 极简 `search()` + 强类型 SDK `execute()` 沙箱 | **将 2,500+ API 压至 ~1,000 tokens（省 98% token）**；利用 LLM 最擅长的写代码能力做循环/并行/本地过滤汇总；凭据永不进沙箱 | 裸沙箱若无 AST/网络/文件系统策略易受间接提示注入攻击 |

### 2.2 全网顶级高手的 12 项必吸收架构绝招

1. **Cloudflare Code Mode / Anthropic Code Execution**：提供强类型 `gis` SDK + 受治理沙箱，把 15 轮 JSON 往返压为 1 轮组合脚本，上下文消耗降 85%+。
2. **SWE-agent 风格 ACI**：把 MCP 打造为面向 LLM 的空间 IDE——1 轮快读、分窗分页、前置静态 Linter、结构化自愈报错（错误码 → 根因 → 精确修复指令）。
3. **Manus Context Engineering 三原则**：保持 MCP 工具前缀稳定以最大化 **KV-Cache 命中率**；工具输出实行**双态制（紧凑摘要直返上下文 + 完整载荷句柄落盘）**；重型任务交由隔离上下文的子工作流避免 **Context Rot（上下文腐化）**。
4. **Revit MCP 的组合事务 `TransactionGroup`**：在 Pro 内将同一逻辑任务的多步 `EditOperation` 聚合为清晰命名的单次用户可见 Undo 单元（同时保留字段级比对恢复）。
5. **Blender/Unreal MCP 的离屏视口多模态感知**：制图与三维变更后自动输出低字节 JPEG/WebP 预览 + 几何碰撞报告，形成真视觉闭环。
6. **Knight60 的三层路由与命名参数**：保留我们的安全门禁，补齐毫秒级只读通道、GP 命名参数（终结位置参数错位）与受治理会话内 `CURRENT` 执行。
7. **QGIS MCP 的读写车道物理隔离**：长 GP 绝不阻塞只读上下文、地图查询和 UI 响应。
8. **CARTO / DuckDB-Spatial 云原生协处理**：把百万级 GeoParquet/COG 筛选卸载给 DuckDB-Spatial（秒级），再把结果无缝注入 Pro 3.7 原生 GeoParquet 图层。
9. **Esri `GIS("pro")` 无密凭据桥**：直接复用 Pro 当前已登录 Portal/Enterprise 令牌，零明文密码打通 Web GIS 与企业发布。
10. **MCP `2026-07-28` 现代原语全接入**：无状态 `_meta`、`Tasks`（`tasks/get`/`cancel`）、`notifications/progress` 实时推流、`Elicitation`（表单/URL 模式人机澄清）、可缓存 `Resources`、`Prompts` 与 `MCP Apps`。
11. **Anthropic Eval-Driven Tool Engineering**：用真实 LLM 在标准化 Benchmark 上的失败轨迹反向打磨工具名称、描述、参数和错误文案。
12. **FoundationDB 风格免许可确定性仿真 CI**：通过协议级 Pro 仿真器 + 随机故障注入，在 GitHub Actions 无 Pro 许可下覆盖 90% 并发与恢复测试。

### 2.3 Reddit `r/gis` / Esri Community / OWASP MCP 社区 12 大血坑免疫矩阵

| 社区真实血坑（经检索证实） | 根因机制 | 本项目 v2.0 结构性免疫设计 |
| :--- | :--- | :--- |
| **1. GP 参数与模块幻觉（`r/gis` #1 痛点）** | LLM 混用栅格/矢量工具、错填位置参数、编造枚举值 | 混合语义检索 + **命名参数 Schema 强校验** + 执行前 `Validate()` 预检 |
| **2. 无限排错死循环（Infinite Debugging Loop）** | 遇到 `000464` 锁冲突或模糊 `HRESULT`，Agent 反复微调同一行代码死循环 | **Top-300 Esri 错误码诊断知识库** + **重复根因熔断器**（连续 2 次同根因强制切换策略或触发 Elicitation） |
| **3. Schema Lock 黑洞（`r/gis` 全民公敌）** | 看不清哪个地图/窗格/Python 进程锁死了 `.gdbtable` | 新增 **`diagnose_locks` 探针**：扫描 `.lock` 文件 PID/主机名、活跃地图引用与后台 Worker，精准定位锁主并给出安全释放方案 |
| **4. Maplex 弯曲要素注记畸形（Esri Community 热帖）** | 河流/等高线高曲率处自动标注挤压或重叠，被迫手工转注记破坏动态性 | 制图 DSL 内置经过验证的 Maplex 最佳实践模板（曲率/字距/冲突权重），并在 CartoCritic 中检测标注压盖率与越界 |
| **5. `.lyrx` / `.stylx` 样式混乱与随机粉彩配色** | 新建/导入图层被 Pro 赋予丑陋随机配色，团队缺乏统一符号治理 | 建立**项目/行业 `.stylx` 符号索引 + 感知均匀/色盲安全配色预设（Okabe-Ito / Viridis / ColorBrewer / GB/T 958）** |
| **6. 坐标基准静默偏移与经纬度误算米制** | 忽略基准变换或直接在 EPSG:4326/4490 下做缓冲/面积 | 升级现有 `worker.reproject` 为**全局 CRS 飞行包线门禁**，拦截所有地理坐标系下的欧氏测量/缓冲工具 |
| **7. 企业版本化（Branch/Traditional）冲突恐慌** | 生产库多人编辑协调/提交报错晦涩，误覆写他人成果 | 企业库强制走**“独立子版本 → 编辑 → Reconcile 冲突结构化展示 → Elicitation 人工裁决 → Post”**安全状态机 |
| **8. Layout 动态元素在不同比例尺下错位漂移** | 地图系列批量换页后图例膨胀盖住主图或动态文本溢出 | **Layout 几何边界与溢出自动检测器**（计算全部元素包围盒交集与页边距留白）+ 视觉缩略图复审 |
| **9. 大型影像/CAD 配准（Georeferencing）卡顿失准** | 控制点 RMS 误差未控、变换阶数乱选、重采样撑爆磁盘 | 封装受控 Georeferencing 流程：逐点计算留一法（LOO）残差、检查控制点空间分布均匀度、默认先用 `.rft.xml` 虚拟配准预览再落盘 |
| **10. 一次性 AI 脚本黑箱技术债** | 大量散落 `.py` 脚本无版本无单测，Pro 升级即崩 | 将 146 个脚本收编进**带 Manifest/Schema/单测/版本声明的 Recipe Registry** |
| **11. OWASP MCP Top 10 / CVE-2025-6514 供应链与命令注入** | 工具描述投毒、Rug Pull 静默重定义、路径穿越、未脱敏凭据泄露 | **工具 Manifest 哈希锁定** + Win32 保留名/ADS/重解析点路径防护 + 凭据红线脱敏器 + 依赖锁文件与 SBOM 审计 |
| **12. 「致命三要素」（Lethal Trifecta）引发间接提示注入** | 外部不可信 GIS 数据 + 本地私有数据访问 + 任意代码/网络执行三者同时具备 | 基于 **Google DeepMind CaMeL (2025)** 架构，物理隔断数据流与控制流，CodeAct 默认无外网权限、写权限严格限定在 Task Mount |

---

## 第三章：计算机科学、软件工程与 Autonomous GIS 专业理论深度重构

本章不是名词罗列，而是直接用成熟的计算机专业核心课程理论与 2024–2026 前沿顶会成果，推导出 v2.0 不可动摇的底层工程机制。

### 3.1 操作系统与并发控制理论

1. **打破死锁（Coffman 四条件）与消除队头阻塞（尊重 MCT 单线程现实的四车道模型）**：
   - `v0.9.1` 的队头阻塞来自三层叠加锁（`engine.mjs` 的 `pro:<pid>` 资源键、`bridge.mjs` 按 PID 串联、`ConnectorModule.cs` 在整个 `ExecuteAsync` 期间独占 `SemaphoreSlim(1,1)`）。**关键 .NET / Pro SDK 约束修正（Codex 复核命中）**：`ReaderWriterLockSlim` 具有线程亲和性，**严禁跨 `await` 持有**；且 ArcGIS Pro 的主 CIM 线程（MCT）本质上是单线程顺序调度队列，任何同步锁都不会让两个 `QueuedTask.Run` 并行。
   - **v2.1 正确的高性能四车道并发架构**：
     - **Lane C（Control & Telemetry，无锁内存读）**：`ping`、`cancel`、`progress` 游标、心跳、锁诊断、当前 ETag 版本读取——不碰 MCT、不经队列，任何时刻 P99 < 5 ms；
     - **Lane R（Fast Read + 不可变快照缓存 + 短 MCT 读）**：常规上下文先从带时间戳/版本号的**不可变内存快照**无锁返回（标明 `freshness/observedAt`）；需强新鲜读时走短时限、限字段/行数的异步 `QueuedTask` 读通道，**彻底脱离长 GP 桥接锁**；
     - **Lane G（Async Geoprocessing，解耦 `GPThread` + 持久化数据源级锁）**：仅在参数解析（<20 ms）短暂进入 MCT，随即将 `Geoprocessing.ExecuteToolAsync` 释放至 Pro `GPThread` 异步执行并**立即释放桥接写锁**；冲突隔离改由 SQLite 持久化的**物理输入/输出数据源级锁**承担（不冲突的只读与其他图层操作继续畅通，同时实测并观测底层数据锁与刷新争用）；
     - **Lane E（Serialized Write/Edit/UI，异步互斥 + 单段比较提交）**：`EditOperation`（支持多步短操作通过 **`EditOperation.CreateChainedOperation()`** 聚合为单次本机 Undo）、`patch_cim`、Layout 修改、`save_edits`/`save_project`——在同一个 `QueuedTask` 执行段内原子完成“预期值比较 + 应用修改”（消除 `restore_operation` 与编辑的 TOCTOU 窗口），并严禁在持锁期间跨网络/用户确认/UI Dispatcher 等待。
2. **进程隔离、Conda 正确激活与 OS 级资源沙箱（Windows Job Objects）**：
   - 每个 Warm ArcPy / CodeAct / UIA 子进程在**先挂入独立 Windows Job Object 后再放行执行**，限额覆盖整个子进程树（`JOB_OBJECT_LIMIT_PROCESS_MEMORY`、`JOB_OBJECT_LIMIT_ACTIVE_PROCESS`、`JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE` + 硬墙钟超时），且明确区分软取消、强制终止与底层数据仍在提交的 `outcome_unknown` 状态。
   - **Conda 环境修正**：绝不粗暴清空 `PATH`（会破坏 Esri 本机 DLL 加载），而是复用 Pro 官方 `propy` / 已验证 Conda 环境生成最小确定性启动环境，仅精准剥离外部不可信的 `PYTHONPATH`/`PROJ_LIB`/`GDAL_DATA` 注入。

### 3.2 数据库系统与分布式事务理论

1. **资源级 MVCC / 细粒度乐观并发控制（OCC, Kung & Robinson 1981）**：
   - 废除每次全工程序列化活动地图全部图层 + 工程全部布局的 $O(N)$ 全局 `fingerprint`。
   - C# 插件订阅经官方核实的 Pro SDK 公开事件（`LayersAddedEvent`、`LayersRemovedEvent`、`MapMemberPropertiesChangedEvent`、`MapSelectionChangedEvent`、`EditCompletedEvent`、`ProjectItemsChangedEvent`、`LayoutEvent`、`LayoutViewEvent`、`ElementEvent`——修正初稿中不存在的 `LayoutChangedEvent`），将资源版本向量标记为脏（Dirty），并对读写集执行定点精确比较（外部写入、事件漏报、Undo/Redo、重连数据源或工程重开均强制失效缓存）：
     - `project:{pathHash}:gen{n}` / `map:{mapUri}:v{m}` / `layer:{layerUri}:def_v{a}:sel_v{b}:edit_v{c}` / `layout:{layoutUri}:el:{name}:v{k}`
   - 符号修改仅比对目标图层与依赖字段；导出则明确要求相机与图面达到稳定收敛条件后再快照。
2. **大数据集外部挂载 + 三级诚实证据模型（替代“抽样冒充完整校验”）**：
   - 吸收 Codex 对 FileGDB 头尾抽样盲区的严格指正：**头尾 64 KB 抽样会漏掉同大小 `.gdbtable` 的中段字节篡改，不能宣称等价于完整内容完整性！** 因此，v2.1 明确提供**三档透明可声明的输入证据等级**（结合统一物理资源身份表，归并图层 URI、本地路径与外部挂载句柄，并按 Windows `GetFinalPathNameByHandleW` 防护 junction/硬链接/ADS/路径拼写绕过）：
     - **Level 1 · 快速变化探测（默认用于预检与缓存失效，< 300 ms）**：基于文件清单、大小、时间戳、修订号及逻辑元数据（要素数/Extent/Schema），明确标注 `evidenceLevel: "fast_change_probe"`；
     - **Level 2 · 可重跑一致输入（推荐用于生产大数据流水线）**：基于不可变代次目录、数据源快照/版本（Branch Version / 历史时点）或不可变分块容器级 Merkle 缓存；
     - **Level 3 · 严格内容完整性（法定/审计级作业显式启用）**：在一致只读输入上执行并行流式全量 SHA-256（小文件 `<= 32 MiB` 默认走此档），如实记录字节数与耗时。
   - 同步建立 **跨后端数据语义契约（Cross-Backend Data Semantics Contract）**：跨 Pro SDK ↔ ArcPy ↔ DuckDB ↔ Portal 传递数据时，显式登记并校验 `definitionQuery`、`selectionSet`、`joins/relates`、`editVisibility`、`version`、`XY/Z/M resolution`、`domains/subtypes`、`attachments` 与 `relationshipClasses`，明确声明结果保留或损失了哪些语义。
3. **单事务 ARIES WAL、未知结果资源隔离锁、取消交接与 Saga 补偿**：
   - **修复 D15 全部 3 项高危窗口**：① 在**单次 SQLite `BEGIN IMMEDIATE` 事务**中原子提交作业意图、状态流转、事件日志与**持久化物理资源占用表**；② 崩溃/重启后自动从 `outcome_unknown` 作业重建**待对账资源隔离锁（Quarantine Lock）**——在人工或独立传感器完成对账前，硬禁止任何新 `operationKey` 写入同一重叠物理资源（不重叠资源仍可并行）；③ 取消意图持久落库并在后端准入点复检，彻底消灭取消登记竞态；④ 回执文件与 SQLite 终态两阶段对齐。
   - **修复 D16 恢复竞态**：`restore_operation` 取消“先查再另行 `prepare`”的两步拆离，直接绑定经过验证的精确目标 ETag 与观测值一次性原子提交，保留后续人工对其他字段的修改。

```mermaid
stateDiagram-v2
    [*] --> Planned: explain_plan / prepare
    Planned --> Queued: execute_operation (SQLite 单事务锁资源)
    Queued --> Cancelled: cancel_job (零副作用释放锁)
    Queued --> Running: Lane 调度分配 (复检取消标志)
    Running --> WaitingUser: MRTR input_required (缺CRS/高风险确认)
    WaitingUser --> Running: 用户确认 + 重验资源修订
    WaitingUser --> Rejected: 用户拒绝/超时
    Running --> CancelRequested: cancel_job (协作取消持久化)
    CancelRequested --> Cancelled: 后端确认停止 + 残留核验
    Running --> OutcomeUnknown: 崩溃/超时/断管 (保持资源隔离锁, 禁重放)
    OutcomeUnknown --> Reconciled: 独立读回传感器对账 + 释放隔离锁
    Running --> ExecutedUnverified: 执行返回成功
    ExecutedUnverified --> VerifiedPassed: 后验传感器 + Critic 通过
    ExecutedUnverified --> VerifiedPartial: 部分跳过/含警告/待修
    ExecutedUnverified --> VerifiedFailed: 断言或视觉检查失败
    VerifiedPassed --> Compensated: restore_operation (原子ETag比对Saga逆操作)
```
4. **数据库 System R 风格空间成本估算器（`explain_plan`，提前至 v1.0–v1.5 落地）**：
   - 借鉴 Selinger (1979) 代价优化器，在重型空间分析执行前计算**成本上下界**（而非单一拍脑袋点估）：
     - 矢量叠置/空间连接代价区间：$C_{\text{vec}} \in [C_{\min}, C_{\max}]$（基于要素数、空间索引、平均顶点数、包围盒重叠率与输出模式）；
     - 栅格**未压缩字节量**与临时空间上界：$B_{\text{raw}} = \lceil \frac{X_{\max}-X_{\min}}{\Delta x} \rceil \times \lceil \frac{Y_{\max}-Y_{\min}}{\Delta y} \rceil \times N_{\text{bands}} \times S_{\text{dtype}}$，叠加分块/金字塔/中间产物系数 $k_{\text{tmp}} \in [2.0, 3.5]$ 校验剩余磁盘空间；方差大的任务自动先采样试算再定限额。
   - 超越安全包线阈值时，通过 **MCP MRTR (`input_required`)** 展示成本区间请求用户放行或建议降采样/裁剪 AOI。

### 3.3 编程语言（PL）、编译器与真·CaMeL 权限分离安全理论

1. **演进式可执行工作流核心（`GeoIR` + 按需多后端导出，反过度设计）**：
   - 吸收 Codex 的务实架构收敛建议：不在 v1.0 凭空大改一套重型四端全通用编译器，而是**以现有 `worker.workflow` 为可执行核心 IR**，先补齐**参数名绑定、数据语义身份、单位/CRS/栅格网格契约、可观测副作用与版本能力声明**，再挂接三个按算子能力矩阵显式声明（`exact / degraded / unsupported`）的专用导出/加速后端：
     1. **Warm ArcPy 执行器**（全量 2,028 GP 通用后端）；
     2. **ArcGIS Raster Function Template (`.rft.json` / `.rft.xml`)**（基于已有 A034 `linear.rft.json` 闭环扩展，仅对像元网格、掩膜、重采样与 NoData 约定严格一致的相邻局部栅格算子做零落盘融合）；
     3. **原生可编辑 ModelBuilder (`.atbx`)**（**Pro 原生最小对照模型差分优先，IDA 静态取证定向兜底**——先攻克 `Intersect` 与 `MosaicToNewRaster` 两个典型多值语义，再推广全族）；
     4. **DuckDB-Spatial / GeoParquet 协处理器**（专攻大表属性聚合、列裁剪与包围盒预筛，再交回 Pro 3.7 精确空间计算与渲染）。
2. **真·CaMeL（Google DeepMind & ETH Zurich, `arXiv:2503.18813`, 2025）分权安全架构**：
   - 吸收 Codex 的精准纠偏：**Python AST 静态检查只是程序形状审查与日志审计层，绝不是 OS 级安全边界！**
   - **v2.1 分权纵深防御设计**：
     - **边界一（纯计算 CodeAct 沙箱进程）**：运行于受限 OS 身份 + Windows Job Object + 无外网权限 + 仅暴露受控数据句柄的隔离进程，**永不直接持有 `.sde` 密码、Portal Token 或无限制 `arcpy`/文件系统写权限**；
     - **边界二（受信类型化 GIS 代理）**：持有真实 ArcPy/Pro SDK/Portal 凭据，只接受来自沙箱的强类型操作请求并逐条执行 Mount ACL、空间包线与人工审批门禁；
     - **边界三（不可信数据污点隔离）**：所有来自要素属性、图层元数据、GP 日志、Portal 描述的值强制打上 `UNTRUSTED_DATA` 标签——确保不可信数据**绝对无法自行提升授权、篡改目标写入路径或绕过高影响审批**，同时 `mcp_result.mjs` 对超预算载荷严格外置为带权限与 TTL 的 Artifact Handle（不再把完整巨型 JSON 与摘要重复塞入上下文！）。
   - **精准空间飞行包线（Operator × CRS × Measurement-Method 三维判定）**：
     - 修正初稿“对地理坐标系下所有缓冲区一刀切拦截”的误伤（Esri `Buffer` 在特定地理坐标系 + 线性单位下会自动执行正确的**测地线缓冲**）：包线按**（具体算子 × 输入 CRS × 测量方法 Planar/Geodesic × 垂向基准 × 轴序/单位）**精准放行合法测地线计算、硬拦非法平面欧氏误算。

### 3.4 分布式容错、确定性仿真测试（DST）与空间蜕变测试

1. **Erlang/OTP 监督树（Warm ArcPy Worker Pool — 对照渐进落地）**：
   - 先把目录、工具描述、许可探测结果按 `(Pro版本, ArcPy路径, Conda环境, 工具箱签名)` 持久化缓存，先消灭 80% 元数据冷启动；
   - 暖进程池遵循 **“单进程先验对照 → 分池扩容”**：按解释器、许可上下文与可信级别分池；初期仅承接经验证的只读与新产出工具族（一进程一任务），每任务独立 `EnvManager` + 独立 `scratch/TEMP/TMP/ARCTMPDIR`（延续 `arcpy_worker.py:19-26` 已验证隔离）+ 显式释放游标后执行 `ClearWorkspaceCache()`；清理失败、状态不可核验、RSS > 4 GB、执行满 50 次或异常即销毁重建；第三方 `.pyt`、重型 C 扩展（MintPy/LoopStructural/PyTorch）与改变工作空间状态的任务强制走一次性隔离进程。
2. **FoundationDB 风格确定性仿真测试（DST）——提前至 Phase 1 落地**：
   - 构建薄协议替身 `MockProKernel` + 虚拟时钟 + 显式故障注入点，专打本次审出的全部真实高危窗口：**“登记后未派发”“副作用后未确认”“回执落盘后 DB 未终结”“`outcome_unknown` 后同资源再写”“取消与完成同时到达”“人改穿过 `restore_operation` 比较窗口”**。清晰界定边界：免许可 CI 证明状态机与协议零缺陷，真机 Pro 矩阵负责原生几何、锁、许可、保存重开与导出真值！
3. **6 类带严格前提条件的空间蜕变测试（Metamorphic Testing, Chen et al.）**：
   - 修正初稿“标称 8 类实列 6 类”并补齐每类算子级前提条件（避免数学误判）：
     - **MR1 平移不变性**（限平面投影、一致网格对齐且远离投影带边界）：平移 $(\Delta x, \Delta y)$ 后面积/长度/坡度/体素体积不变（$\le \epsilon$）；
     - **MR2 投影往返一致性**（限双方变换适用域内且指定逆变换）：`ProjA → ProjB → ProjA` 顶点漂移满足严格容差；
     - **MR3 要素顺序无关性**（扣除文档定义的并列优先级/顺序规则影响）：打乱 OID/行序后叠置/融合/统计集合等价；
     - **MR4 尺度和单位等价性**：等效米制与英尺参数结果在量化精度内一致；
     - **MR5 集合单调性与守恒性**：`Area(Clip(A, B)) <= min(Area(A), Area(B))`、分割面积守恒、$r_1 < r_2 \Rightarrow \text{Buffer}(r_1) \subseteq \text{Buffer}(r_2)$；
     - **MR6 NoData 语义保真**：局部置 NoData 不得按 0 值参与统计/坡度运算。

### 3.5 AI Agent 前沿与 Autonomous GIS（L3 → L4 跃迁）

- 对照 **Li & Ning (2023–2026) Autonomous GIS 五级自主度**：从当前 `L3`（多步编排与独立读回）稳步迈向 **`L4`（自主规划、分权代码合成、双引擎制图闭环与受控技能沉淀）**。
- **受控技能沉淀（Voyager + 晋级门禁）与 Reflexion 错题记忆**：
  - 自动生成的新配方绝不直接污染可执行目录，必须通过**固定样例回归 + 独立校验器 + 人工/预授权晋级门禁**后才进入正式 Recipe Registry；
  - 错误诊断以**“可观测信号 → 探针核查 → 精确可执行修复动作”**组织（而非仅按原始错误码+次数盲熔断，防止把同码异因混为一谈）。
- **双引擎 CartoCritic（消除拍脑袋比例，用盲测集标定）**：
  - 废除初稿借 MapEval 67% 推导的“70/30 拍脑袋权重”：改为 **确定性规格/几何硬审（零误杀前提：显式豁免图框/遮罩/底图/鹰眼等合法叠放；比例尺按图幅用途与地图框策略判定而非一刀切否定 `1:43,729`；PDF 矢量与栅格分开检查）** + **视觉层（整页 + 缺陷局部裁剪图，以原生渲染和最终 PDF 渲染为准输出受限候选 Patch）**，用含**正常复杂专业版面 + 负例缺陷版面**的盲测集同时考核**漏检率与误改率**！


---

## 第四章：系统科学（Systems Science）与工程管理（Engineering Management）高维俯视

如果只用程序员的视角看 `arcgis-pro-agent`，容易陷入“修一个 Bug、补一个工具”的局部最优；必须用**控制论、系统动力学、系统安全工程与现代工程管理**俯视整个“人类专家—大模型—MCP 平台—ArcGIS Pro—空间数据—企业云端”构成的复杂社会技术系统（Socio-Technical System）。

### 4.1 控制论：Stafford Beer 生存系统模型（VSM）与 Ashby 必要多样性定律

**Ashby 必要多样性定律（Law of Requisite Variety, 1956）**给出一条铁律：$V_{\text{controller}} \ge V_{\text{system}}$（控制器的调节多样性必须大于等于被控系统的扰动多样性）。
- ArcGIS Pro 的有效状态空间 $V_{\text{Pro}}$ 是天文数字：2,028 个 GP 工具 × 数千个 CIM 节点 × 无限空间几何与投影组合 × 并发 GUI/锁状态；
- 而 LLM 上下文窗口的有效注意力带宽 $V_{\text{LLM}}$ 是强受限的（暴露 150 个扁平工具就会发生严重注意力稀释与幻觉）。
- **唯一满足 Ashby 定律的数学解法**：构建 **双向多样性变换器（Variety Attenuator & Amplifier）**——向上（Pro → LLM）做**信息衰减**（World Model 摘要、ETag、错误归因、视觉标注提示），向下（LLM → Pro）做**控制放大**（1 行 CodeAct / 1 份 GeoIR / 1 条制图 DSL 放大为数百条底层精确 SDK/CIM/ArcPy 调用）。

按 **Stafford Beer 生存系统模型（VSM, *Brain of the Firm*, 1972）**，完整健康的 `GeoOS` 必须同时具备 **S1–S5 五大子系统 + Algedonic（痛觉紧急通道）**：

```mermaid
flowchart TD
    Human["人类 GIS 专家 / 责任主体"]

    S5["System 5 · 政策与身份层: 空间科学公理 / POLA 权限红线 / 诚实拒答 / 发布门禁"]
    S4["System 4 · 智能与演化层: 语义知识图谱 / GeoIR 编译 / EXPLAIN / CartoCritic / 技能自沉淀"]
    S3["System 3 · 内部管控层: JobOrchestrator / SQLite WAL / Saga 补偿 / Job Object 限额"]
    S3star["System 3* · 独立审计通道: CheckGeometry / Merkle 抽检 / 渲染像素直审 / 蜕变测试"]
    S2["System 2 · 防震荡协调层: 四车道并发 / 资源级 ETag MVCC / 锁诊断 / Pro 内 DockPane"]

    subgraph S1["System 1 · 自主作业单元群 (Operations)"]
        direction LR
        O1["Live Pro SDK (C# 四车道)"]
        O2["Warm ArcPy Pool (OTP 监督池)"]
        O3["Governed CodeAct (CaMeL AST 沙箱)"]
        O4["Portal & Cloud (GIS-pro / DuckDB)"]
        O5["UIA / WGC 兜底 (独立像素交互)"]
    end

    Human <--> S5
    Human -. "Algedonic 痛觉通道 (Elicitation / DockPane 急停 / 熔断)" .-> S3
    Human -. "Algedonic 紧急接管" .-> S1
    S5 <--> S4
    S5 <--> S3
    S4 <--> S3
    S3 <--> S2
    S2 <--> S1
    S3 --> S3star
    S3star -. "绕过执行器自报，直接独立读回物理证据" .-> S1
```

> **对 `v0.9.1` 的 VSM 诊断**：`v0.9.1` 拥有极强的 **S3** 和 **S3***（独立读回审计），但 **S2（防震荡协调）** 因全局写锁与粗粒度指纹显得僵硬，**S4（智能规划、成本预估、技能自生长、视觉自审）** 几乎空白，且缺少 **Algedonic 通道**（遇到高风险或疑难时只能硬报错中止，无法通过 MCP Elicitation 或 Pro DockPane 优雅请人类拍板！）。

---

### 4.2 系统动力学（Donella Meadows）：反馈回路与 12 杠杆点精准投资

用 **Donella Meadows (*Thinking in Systems*, 2008)** 的存量-流量与反馈回路视角审视项目长期演进：

- **必须激活的两条正反馈飞轮（Reinforcing Loops）**：
  - **R1 · 技能资产飞轮**：解决复杂空间问题 → `verify_artifacts` 独立验收通过 → 自动抽象沉淀为标准化 Recipe + 测试样例 → 入库混合语义索引 → 下次解决同类问题从 20 轮降为 1 轮且成功率跃升。
  - **R2 · 评测驱动演化飞轮**：`ArcGIS-Agent-Bench` 暴露 Agent 真实失败轨迹 → 定位 ACI 摩擦点或错误码盲区 → 优化工具描述/Linter/语义索引 → 基准通过率单调递增。
- **必须压制的两条负向阻尼回路（Balancing / Pathology Loops）**：
  - **B1 · 上下文腐化陷阱（Context Rot）**：工具越加越多 / 返回 JSON 越来越胖 → 上下文信噪比骤降 → 模型选错工具、反复重试 → 产生更多报错垃圾进一步污染上下文。**对策**：死守 ≤14 顶层正交工具 + 双态摘要/句柄落盘 + CodeAct 沙箱本地过滤。
  - **B2 · 单体耦合技术债回路**：在 `engine.mjs` 里每硬塞一个新能力 → 文件更乱、改动影响面更大 → 开发与回归成本指数级上升 → 系统僵化停滞。**对策**：P1-1 微内核 + Manifest 插件化一次性断根。
- **Meadows 十二杠杆点投资排序**（为什么不要先写 50 个新业务脚本，而要先重构内核）：
  - **Level 2（范式）**：从“API 包装器”跃迁为“空间智能体操作系统（Spatial ACI + World Model）”；
  - **Level 4（自组织）**：Recipe Plugin Registry + 语义检索 + 评测自迭代；
  - **Level 5（规则）**：CaMeL 信息流隔离 + 空间飞行包线 + Capability Mount ACL；
  - **Level 6（信息流）**：MCP Progress 实时推流 + 资源级 ETag + 制图视觉闭环 Critic；
  - **Level 8（负反馈调节）**：错误码自愈 + 无限排错熔断器 + Elicitation 人机协同；
  - **Level 10（结构）**：四车道并发 + Warm ArcPy 池 + GeoIR 多后端编译。

---

### 4.3 系统安全工程：INCOSE + Nancy Leveson STAMP / STPA 完整形式化推演

遵循 MIT **Nancy Leveson (*Engineering a Safer World*, 2011)** 的 STPA 四步法进行完整安全建档：

#### Step 1：定义系统不可接受损失（System Losses, L1–L6）
- **L1（科学/工程决策失真）**：产出含隐蔽坐标系偏移、单位错误、假插值或错误拓扑的地图/储量/工程成果，误导真实地勘、工程或规划决策；
- **L2（原始/生产数据损毁或污染）**：覆盖、破坏或静默篡改只读原始观测数据、生产地理数据库或企业 SDE 主版本；
- **L3（机密与凭据泄露）**：泄露 `.sde` 数据库密码、Enterprise Portal Token、私有地质/矿权涉密资料；
- **L4（主机稳定性/业务中断）**：拖死用户正在使用的 ArcGIS Pro 进程、撑爆内存/磁盘、引发未保存人工编辑丢失或遗留僵尸锁；
- **L5（静默假交付）**：工具报告完成，但图件空白/标注严重重叠/像元全 NoData/数据断链；
- **L6（失控自主执行/越权）**：因间接提示注入或幻觉死循环在无授权情况下执行外网传输、删库或发布公开服务。

#### Step 2：定义系统级危害（System Hazards, H1–H8）
- `H1`：空间参考/垂直基准/单位不匹配状态下执行几何或栅格分析（→ L1）
- `H2`：超出内存/磁盘/计算包线的大规模作业未经预审直接启动（→ L4）
- `H3`：外部进程并发修改 GUI 已打开 `.aprx` 或只读源数据集（→ L2, L4）
- `H4`：不可信外部 GIS 数据内容注入并劫持 Agent 控制流或代码执行（→ L3, L6）
- `H5`：Agent 覆盖人类刚刚在 Pro 中完成的交错手动编辑或未保存成果（→ L2, L4）
- `H6`：未获独立内容与视觉证据即向用户宣告交付完成（→ L1, L5）
- `H7`：向 Enterprise/Portal 主版本或公开组织直接写入未经审核的脏数据/服务（→ L2, L3, L6）
- `H8`：故障/超时后盲目重放不确定写入操作（→ L2, L1）

#### Step 3 & 4：完整不安全控制动作（UCA-1 至 UCA-10）与内核强制安全约束

| UCA 编号 | 不安全控制动作（UCA） | 关联危害 | 控制器过程模型缺陷 | 硬编码系统安全约束（Controller Constraints） |
| :---: | :--- | :---: | :--- | :--- |
| **UCA-1** | 对地理坐标系（如 EPSG:4326/4490）调用**平面欧氏**距离/面积/缓冲区算子 | H1 | 未区分平面欧氏与测地线算法 | 按（算子 × CRS × 测量方法）三维校验：放行合法测地线缓冲，拦截非法平面欧氏误算并推荐合适投影 |
| **UCA-2** | 跨基准投影未指定已安装基准变换或静默丢弃垂向基准 Z | H1 | 依赖 Pro 静默默认路径 | 保持并推广 `worker.reproject` 强校验至全部 GP/CodeAct/GeoIR 入口 |
| **UCA-3** | 无 `EXPLAIN` 预估即启动产生 >10 亿像元或 $O(N^2)$ 千万级笛卡尔积的作业 | H2 | 缺乏对数据体量与分辨率的感知 | `explain_plan` 超阈值强制挂起并通过 MCP MRTR (`input_required`) 请求人类审批；Job Object 硬限内存 |
| **UCA-4** | 对未声明 `read_write` 权限的外部原始数据路径发起写入或原地修改 | H3 | 误把源数据当工作副本 | Capability Mount ACL 在 Node + Python + C# 三层按句柄最终路径（`GetFinalPathNameByHandleW`）强验，只读卷硬拒写/删 |
| **UCA-5** | 外部 ArcPy 直接写入/保存当前已在 Pro GUI 打开的 `.aprx` 或锁住的要素类 | H3 | 不感知活跃 Pro 文件锁表 | 活跃工程锁表拦截并发 `.aprx` 写；涉及已开工程自动路由 Pro SDK 或提示先另存副本 |
| **UCA-6** | 受属性表/元数据内嵌提示词诱导，在 CodeAct 中执行外连/删除/读凭据代码 | H4 | 数据与指令未隔离（缺真·CaMeL） | 分权架构（受限计算沙箱 + 受信类型化 GIS 代理）+ 污点标签 + AST 审查 + Job Object + 凭据永不进沙箱 |
| **UCA-7** | 人类在 Pro 中手动修改了某图层后，Agent 用整树 `set_cim` 覆盖或借 `restore_operation` TOCTOU 窗口吞掉人工编辑 | H5 | 粗粒度替换 + 校验与提交分离 | 目标对象语义差分（RFC 6902 子集）+ 单 MCT 段原子比较提交 + Pro DockPane 冲突可视化 |
| **UCA-8** | GP 进程返回码为 0 后直接汇报“制图/分析圆满完成”，忽略全 NoData 或标注压盖 | H6 | 以退出码代替物理与视觉真值 | 三元分离状态 + 自动后验传感器（计数/空值率/有效像元率/拓扑/CartoCritic） |
| **UCA-9** | 直接向 Enterprise SDE Default 主版本或公开 AGOL 组织发布/覆盖生产图层 | H7 | 缺乏企业发布与版本隔离意识 | 企业库强制先建隔离 Branch/子版本；向 Default 提交或公开分享强制走 MRTR 人工确认 |
| **UCA-10** | 管道超时或 Pro 崩溃后换一个 `operationKey` 重新提交同一写入，或向 `outcome_unknown` 重叠资源继续派发新写入 | H8 | 误判超时等于未执行 + 内存锁重启丢失 | **SQLite 持久化物理资源隔离锁（Quarantine Lock）**：未完成独立对账前硬阻断重叠资源的一切新写入 |

---

### 4.4 先验 FMEA（失效模式与影响分析：团队先验 RPN 排序 vs v2.1 目标控制面）

> **方法论声明（采纳 Codex 严谨口径）**：下表采用 INCOSE 1–10 分制 $\text{RPN} = S \times O \times D$ 作为**工程立项与资源投放的先验风险排序**；改造后的真实发生率（O）与检出率（D）须在 Week 1–2 基线与各里程碑故障注入实测中用实测数据持续校准，不把先验目标值冒充为已测结论。

| 失效模式（Failure Mode） | `v0.9.1` 先验 $(S \times O \times D = \text{RPN})$ | v2.1 工程根治措施 | 目标控制 $(S \times O \times D = \text{RPN})$ |
| :--- | :---: | :--- | :---: |
| **F0. `outcome_unknown` 重启丢锁致新键覆写未明资源 / `restore` TOCTOU（新增最高危）** | $10 \times 5 \times 8 = \mathbf{400}$ | SQLite 单事务持久化资源隔离锁 + 取消意图落库 + 单段原子恢复提交 | $8 \times 1 \times 2 = \mathbf{16}$ |
| **F1. 20 GB+ 生产 GDB 准备阶段重复哈希耗时/暂存搬运过重** | $9 \times 9 \times 4 = \mathbf{324}$ | 外部只读挂载 ACL + 三级诚实证据模型（快速探测 / 不可变代次 / 严格全量） | $6 \times 2 \times 2 = \mathbf{24}$ |
| **F2. 百图层工程全量 CIM 哈希慢且频发误报 `STALE_CONTEXT`** | $7 \times 8 \times 5 = \mathbf{280}$ | Pro SDK 公开事件驱动资源修订号 + 读写集定点比较 + 语义差分 Patch | $5 \times 2 \times 2 = \mathbf{20}$ |
| **F3. 长 GP 执行期间只读查询全被三层外围锁阻塞致超时失败** | $7 \times 8 \times 5 = \mathbf{280}$ | 四车道解耦（无锁快照快读 + 短 MCT 读 + 释放 `GPThread` 桥锁 + 持久化数据源锁） | $5 \times 1 \times 2 = \mathbf{10}$ |
| **F4. 复杂 GP 名称/参数幻觉或中文需求搜不到工具** | $7 \times 8 \times 6 = \mathbf{336}$ | 版本化双语元数据 + FTS5/向量混合检索 + 命名参数强校验 | $6 \times 2 \times 2 = \mathbf{24}$ |
| **F5. 遇 `000464` 锁冲突或未知报错陷入无限排错死循环** | $6 \times 7 \times 7 = \mathbf{294}$ | 信号→探针→动作鉴别诊断库 + `diagnose_locks` (`TestSchemaLock`) + 智能熔断 | $5 \times 2 \times 2 = \mathbf{20}$ |
| **F6. 制图输出存在标注压盖、图例裁切、字体异常但自报成功** | $8 \times 7 \times 7 = \mathbf{392}$ | 双样板抽取制图 DSL + CartoCritic（零误杀硬审 + 盲测标定视觉层） | $6 \times 2 \times 2 = \mathbf{24}$ |
| **F7. 间接提示注入借脚本执行越权操作或泄密** | $10 \times 4 \times 8 = \mathbf{320}$ | 真·CaMeL 分权架构（受限计算沙箱 + 受信代理）+ Job Object + 凭据脱敏 | $8 \times 1 \times 2 = \mathbf{16}$ |
| **F8. 普通能力 3 轮往返税 + 跨工具冷启动 `import arcpy` 迟缓** | $6 \times 9 \times 4 = \mathbf{216}$ | 快读直通 + `execute_operation(waitMs)` + 分池暖 ArcPy + CodeAct | $4 \times 2 \times 2 = \mathbf{16}$ |
| **F9. Pro 升级或换 Pro 3.3–3.6（.NET 8）致插件硬断裂** | $8 \times 6 \times 5 = \mathbf{240}$ | SemVer 能力位图协商 + .NET 8/10 双目标构建 + Mock DST CI + 跨机验收 | $6 \times 2 \times 2 = \mathbf{24}$ |
| **F10. 企业库/Portal/Web Layer 链路缺失致现代 GIS 工作流中断** | $7 \times 8 \times 3 = \mathbf{168}$ | `GIS("pro")` 只读→暂存→受控发布 + Branch Versioning (`sessionId` 锁状态机) | $5 \times 2 \times 2 = \mathbf{20}$ |

---

### 4.5 战略与工程管理俯视：Wardley Map、Cynefin、TRL 与约束理论（TOC）

#### 1. Wardley Map（战略演化边界：绝不重复造低价值轮子，把火力压在差异化创新上）
- **Commodity（商品化，直接复用，严禁自研）**：Node 24 + 官方 `@modelcontextprotocol/server`、SQLite WAL、Zod v4、OpenTelemetry、GDAL/OGR、DuckDB-Spatial、GeoParquet/COG 标准。
- **Product（成熟产品，薄封装适配）**：ArcGIS Pro SDK (.NET)、ArcPy 2,028 GP、`arcgis` Python API (`GIS("pro")`)、LoopStructural、MintPy、wellpathpy、WgcSharp。
- **Custom-Built（核心工程护城河，重点精研）**：四车道 C# Add-in、Erlang 监督 Warm ArcPy 池、资源级 ETag MVCC、Merkle 分层指纹、GeoIR 四后端编译器、RFC 6902 CIM Patcher 与制图 DSL、Top-300 Esri 错误自愈库、Pro 内混合主动 DockPane。
- **Genesis（定义全网新标杆的前沿创新区）**：**空间飞行包线（Spatial Flight Envelope）**、**GIS-CaMeL 防注入架构**、**CartoCritic 确定性+VLM 双引擎审图闭环**、**`ArcGIS-Agent-Bench` 公开权威评测集与 DST 确定性仿真器**。

#### 2. Cynefin 复杂度四域智能路由模型
把所有 GIS 用户任务按 **Dave Snowden Cynefin 框架**动态分诊，杜绝“简单事过度仪式化、复杂事盲目开环跑飞”：

| Cynefin 域 | 典型 ArcGIS 任务 | 决策法则 | 本系统自动路由策略 |
| :--- | :--- | :--- | :--- |
| **Clear（明确域）** | 查图层/字段/范围、开关可见性、改名、简单缓冲区/裁剪、单要素查询 | Sense → Categorize → Respond | **Tier 0/1 确定性直通**（1 轮完成，毫秒级，零多余仪式） |
| **Complicated（繁杂域）** | 10 步水文/适宜性/钻孔建模、多表清洗、批量地图系列、数据库建模、PostGIS SQL | Sense → Analyze → Respond | **Tier 2 `GeoIR` / `CodeAct` + `explain_plan`**（先算代价与契约，再编排/编译执行 + 自动断言读回） |
| **Complex（复杂域）** | 出版级地质图审美排版、Maplex 密集注记调优、未知矿区三维断层构造解释、遥感多因子调参 | Probe → Sense → Respond | **安全可逆探测循环（Safe-to-Fail Probe）**：`Draft → Render → CartoCritic / 留出点验证 → 多轮迭代`，必要时经 DockPane/Elicitation 协同人类专家 |
| **Chaotic（混乱域）** | 崩溃后 `outcome_unknown`、多人企业库复杂版本冲突、严重损坏几何/未知未知坐标系、疑似提示注入攻击 | Act → Sense → Respond | **立即止血冻结**：阻断自动重放与写操作，拉起 **Algedonic 紧急通道**，输出法证对账单交由人类专家决策 |

#### 3. 逐子系统技术成熟度（TRL 1–9）与 Goldratt 约束理论（TOC）演进
- **当前 TRL 现状**：事务作业引擎（TRL 7）、单机地学算法（TRL 7）、Pro SDK 交互（TRL 6）、大数据扩展性（TRL 3）、ACI 交互体验（TRL 4）、语义检索与自愈（TRL 2）、制图视觉闭环（TRL 3）、Enterprise/Portal 集成（TRL 2）、跨版本/跨机分发与 CI（TRL 4）。
- **TOC 第一阶段约束（Phase 1 优先打破）**：性能/规模/交互摩擦三角（暖池 + 四车道 + 外部挂载/Merkle + 1 轮快读/混合同步）；
- **TOC 第二阶段约束（Phase 2 打破）**：Agent 认知与审美带宽（CodeAct + 混合语义检索 + 制图 DSL/CartoCritic + `.atbx`/RFT）；
- **TOC 第三阶段约束（Phase 3 打破）**：现代 GIS 生态半壁江山与人机协同（Portal/Enterprise + DuckDB/GeoParquet + Pro DockPane）；
- **TOC 第四阶段约束（Phase 4 打破）**：跨机/跨版本工业化交付与全网公信力（Mock DST CI + `ArcGIS-Agent-Bench` + OpenTelemetry + 多宿主一键安装）。

---

## 第五章：六大跨领域高维思想范式迁移（具体到模块落地）

| 源领域 | 成熟高维范式 | 在 `ArcGIS Pro Agent v2.0` 中的具体工程化落地 |
| :--- | :--- | :--- |
| **1. 数据库与编译器** | System R `EXPLAIN` 代价优化 + 多后端 IR + ARIES WAL + Merkle 增量校验 | `explain_plan` 空间成本估算器；`GeoIR` 编译至 Warm ArcPy / `.rft.xml` / `.atbx` / DuckDB；表级 Merkle 摘要解决 20 GB `.gdb` 瓶颈 |
| **2. 航空电传飞控与黑匣子** | **飞行包线保护（Flight Envelope Protection）** + 无菌驾驶舱（反告警疲劳）+ **黑匣子（FDR）** | 无论模型指令多离谱，内核飞控死守 CRS/单位/内存/只读卷包线；按严重度分级压缩 GP 噪音日志防上下文污染；每次作业生成可确定性重放的 JSONL 黑匣子轨迹 |
| **3. 机器人与自动驾驶** | **World Model 状态图** + **多传感器融合** + **Sim-to-Real 数字孪生测试** | `WorldModelCache` 融合 SDK 矢量/栅格/CIM/锁状态 + 离屏渲染像素；`MockProKernel` 数字孪生仿真器在无真实 Pro 环境下高频压测并发故障 |
| **4. 影视 DCC 与游戏引擎（Houdini / Blender / Pixar USD）** | **非破坏性程序化节点图 + 分层覆盖（Layered Overrides）** | 绝不直接破坏源数据或整树覆写 CIM；一切制图/布局修改表达为可叠加、可预览、可单层撤回的 **CIM Override Patch Stack**，并支持一键“烘焙（Bake）”为原生 `.atbx` |
| **5. 云原生 DevOps（Terraform / Kubernetes）** | **声明式期望状态收敛（`plan`/`apply`/Drift Detection）+ Admission Webhook** | `.aprx` 图层/符号/布局规范可声明为 JSON/YAML Spec；`gis_plan` 预览增删改差异并检测人类手动修改造成的 Drift；空间政策引擎以可插拔 Admission Hook 形态在执行前统一拦截 |
| **6. 循证医学与法证科学** | **鉴别诊断树（Differential Diagnosis）+ ISO/IEC 27037 电子证据保管链** | Top-300 Esri 错误码按症状→探针→根因→处方组织为鉴别诊断引擎；所有法定地勘/宗地/制图交付自动签发含源数据 Merkle 根、算法版本、坐标参数、核验结果的 **不可篡改溯源清单（Provenance Manifest）** |

---

## 第六章：`v2.0 GeoOS / Spatial ACI` 终极架构详细设计规范

### 6.1 六边形微内核全景架构（取代 65 KB `engine.mjs` 单体）

```mermaid
flowchart TB
    subgraph Clients["多宿主 MCP 客户端"]
        C1["Antigravity / Claude Code / Codex / Cursor / VS Code / 自定义 Agent"]
        C2["ArcGIS Pro 内 WPF Agent Companion DockPane (人机协同)"]
    end

    subgraph Gateway["1. ProtocolGateway (MCP 2026-07-28)"]
        G1["stdio & Streamable HTTP + OAuth 2.1"]
        G2["<=14 正交 Tools + Resources + Prompts + Tasks + Progress + Elicitation + MCP Apps"]
        G3["Token 预算器 + 双态摘要/句柄落盘 + CaMeL 不可信数据信封"]
    end

    subgraph Kernel["微内核核心层 (Node 24 + TypeScript/ESM)"]
        K1["2. CapabilityRegistry: Manifest 插件化 + 混合语义检索 (FTS5+向量+I/O图)"]
        K2["3. WorldModel & ETag Cache: O(1) 资源级版本向量 + 活跃工程锁表"]
        K3["4. Planner, GeoIR & Policy: EXPLAIN 成本 + STPA 包线 + AST 审计 + Mount ACL"]
        K4["5. Durable JobOrchestrator: SQLite WAL + 幂等键 + Saga 回滚 + 错误码自愈 + 熔断"]
        K5["6. Verification & CartoCritic: 几何/拓扑/像元硬审 + 布局碰撞/CVD + VLM 终审"]
        K6["7. Observability & Replay: OpenTelemetry Traces + JSONL 黑匣子 + DST Mock"]
    end

    subgraph Backends["ExecutionBackends (防腐层 Adapters)"]
        B1["C# Pro Add-in v2: 四车道 (C/R/G/E) / CIM Patcher / 制图DSL / Charts / Sharing"]
        B2["Warm ArcPy Pool: Erlang OTP 监督树 / Job Object 沙箱 / 2028 GP"]
        B3["Governed CodeAct: Typed gis SDK / Warm Worker & Live Session"]
        B4["Cloud & Open Geo: arcgis GIS-pro Portal / DuckDB-Spatial / GeoParquet / COG"]
        B5["Isolated UIA / WGC: 独立进程像素兜底 / DPI-焦点-模态护栏"]
    end

    C1 <--> Gateway
    C2 <--> B1
    Gateway <--> Kernel
    K1 & K2 & K3 & K4 & K5 <--> Backends
```

### 6.2 核心模块接口控制文档（ICD 关键契约定义）

#### 1. 统一能力描述符（`CapabilityManifest` — 消灭硬编码巨型 `if-else`）
```ts
export interface CapabilityManifest {
  id: string;                             // e.g. "cartography.apply_symbology", "gp.execute", "portal.publish_web_layer"
  version: string;                        // SemVer
  family: "project" | "data" | "edit" | "cartography" | "layout" | "gp" | "model" | "raster" | "3d" | "portal" | "geoscience" | "ui";
  executionLane: "C" | "R" | "G" | "E" | "worker_warm" | "worker_isolated" | "codeact" | "portal" | "uia";
  cynefinHint: "clear" | "complicated" | "complex";
  idempotent: boolean;
  readOnly: boolean;
  requiredFeatures?: string[];            // Pro Add-in 能力位图协商（取代硬编码 0.4.2！）
  requiredExtensions?: string[];          // e.g. ["3D", "Spatial"]
  inputSchema: JSONSchema;
  semanticTags: string[];                 // 中英文同义词、领域概念、典型问法
  ioSignature?: { inputs: SpatialType[]; outputs: SpatialType[] };
  envelopeChecks: ("crs_metric" | "datum_explicit" | "disk_budget" | "mount_acl" | "schema_lock" | "branch_version")[];
  costModel?: (args: unknown, world: WorldModel) => CostEstimate;
  postVerifiers: ("exists" | "count_nonzero" | "crs_match" | "check_geometry" | "raster_valid_ratio" | "carto_critic")[];
  compensation: "none" | "etag_cim_patch" | "edit_undo_group" | "staged_artifact_cleanup" | "manual_reconcile";
}
```

#### 2. 外部工作区能力挂载表（`mounts.json` — 彻底解封 100 GB 生产数据）
```json
{
  "schemaVersion": 2,
  "mounts": [
    { "id": "raw_mine_data", "path": "D:/Projects/MineX/RawData", "mode": "read_only", "allowSymlinks": false },
    { "id": "task_work",     "path": "E:/Work/ArcGIS_Runs",       "mode": "read_write", "maxWriteBytes": 107374182400 },
    { "id": "enterprise_sde","path": "E:/Config/Connections",     "mode": "read_only", "redactSecrets": true }
  ],
  "fingerprintPolicy": {
    "exactHashMaxBytes": 33554432,
    "largeDatasetMode": "merkle_tiered",
    "hashCacheTtlSeconds": 86400
  }
}
```

#### 3. 混合同步/异步执行与 MCP `2026-07-28` 规范严格对齐（修正进度推流与 MRTR 生命周期）
```mermaid
sequenceDiagram
    autonumber
    participant LLM as Agent
    participant GW as MCP 2026 Gateway (SDK 2.3.1+)
    participant Core as GeoOS Microkernel (SQLite Single-Tx)
    participant Addin as Pro Add-in (4 Lanes) / Warm Pool
    participant Critic as Post-Verifier & CartoCritic

    rect rgb(232, 245, 255)
        Note over LLM,Addin: Tier 0 · 快读直通 (1 轮完成, 带 freshness 与资源 ETag)
        LLM->>GW: read_capability("query_features", {layerUri, predicateAst, spatialFilter, cursor})
        GW->>Core: 校验只读 + 命中不可变快照或走短 MCT 读
        Core->>Addin: Lane R 独立读通道 (不被长 GP 桥锁阻塞)
        Addin-->>GW: 有界结果 + observedAt + Resource ETag
        GW-->>LLM: CaMeL 数据信封 + 双态摘要 (超预算外置带权 Artifact Handle)
    end

    rect rgb(234, 252, 238)
        Note over LLM,Critic: Tier 1 · 混合同步/异步执行 (严格遵守 2026-07-28 进度与 Tasks 语义)
        LLM->>GW: execute_operation({capId, args, idempotencyKey, expectedEtags, waitMs: 3000})
        GW->>Core: SQLite 单事务锁定物理资源 + STPA 包线 + Cost EXPLAIN
        alt 越界/高风险/缺参数
            Core-->>LLM: MRTR resultType="input_required" (绑定操作/修订/有效期)
        end
        Core->>Addin: 派发 Lane E / Lane G / Warm Pool (准入点复检取消标志)
        loop 请求尚未返回前的 waitMs 窗口内
            Addin-->>GW: OnProgressPos / OnProgressMessage
            GW-->>LLM: notifications/progress (仅限请求在途期内推送)
        end
        alt <= waitMs 内完成
            Addin-->>Critic: 自动跑后验传感器
            Critic-->>LLM: 1 轮直接返回最终结果 + 证据 + Saga 句柄 (停止 progress)
        else > waitMs 长任务
            Core-->>LLM: 返回稳定作业/Task 句柄并结束本请求 (按规范 MUST 停止原请求 progress!)
            Note over LLM,GW: 后续状态由无扩展宿主按序号查询，或双方支持 Tasks 扩展时走 tasks/get & notifications/tasks
            Addin-->>Critic: 完成后自动验真 + 落盘回执 + 释放物理资源锁
        end
    end

    rect rgb(255, 247, 230)
        Note over LLM,Critic: Tier 2 · 真·CaMeL 分权 CodeAct (10-20 步压缩为 1 轮)
        LLM->>GW: execute_gis_code({code, mode:"isolated_sandbox"|"warm_compute", mounts, outputs})
        GW->>Core: AST 形状审计 + Job Object 启动受限计算沙箱 (无凭据/无外网)
        Core->>Addin: 沙箱仅通过受信类型化 GIS 代理发起受检数据操作
        Addin-->>Critic: 独立校验声明产物与语义契约
        Critic-->>LLM: 紧凑摘要 + 产物句柄 + 可晋级 Recipe 草稿
    end
```

### 6.3 制图 DSL、目标对象语义差分与 CartoCritic 双引擎审图规格

1. **从两条真生产样板抽取高层制图 DSL（而非凭空堆砌）**：
   - **样板一（地质图与剖面图册）**：FGDC/GB 产状/断层/岩性花纹符号、Maplex 标注、比例尺、指北针、图例、交叉索引与 CJK 嵌入式字体；
   - **样板二（专题统计与出版图册）**：分级/唯一值/比例符号、原生 `CIMChart` 图表框、地图系列（Spatial/Bookmark）与出版级导出；
   - **优先复用既有原生产物**：优先驱动 `.lyrx`、`.stylx`、`.pagx` 与原生元素工厂；完整补齐 `LayoutAuthoringTools.cs`（字体/颜色/字重/对齐/动态文本 `<dyn>`、比例尺、指北针、格网、表框、图表框、图片、鹰眼框）与 `ViewTools.cs`（使用经核实的 Pro SDK `PDFFormat` 属性 **`DoEmbedFonts`**、**`DoCompressVectorGraphics`**、**`HasGeoRefInfo`**，并扩展 `PNG`/`SVG`/`AIX`/`GeoTIFF`/CMYK 支持；各 SDK 与 ArcPy 入口分别声明可兑现选项）。
2. **CIM 目标对象语义差分（取代粗暴整树覆盖）**：
   - 按稳定 URI 或具名元素定位 → 读当前定义并验证预期字段 → 以 RFC 6902 受限子集应用增量变更（显式处理数组索引、默认值/省略值规范化与 `SetDefinition` 整对象提交语义）→ 读回校验并记录精确逆向值。用户改动不同字段时自动合并，改动同一字段时显式报告冲突而非覆盖。
3. **CartoCritic 零误杀双引擎审图器**：
   - **确定性规格与几何硬审**：检查页幅、超出页面、字体嵌入、矢量与栅格分别测绘质量（避免单一 DPI 误判混合 PDF）、NoData、符号与图例一致、必要坐标声明与 CVD 对比度；几何相交检测**显式豁免图框/遮罩/底图/鹰眼/指北针等合法叠放**；比例尺按**地图用途策略**（出版整比例 vs 地图框自适应拟合，不再一刀切否定 `1:43,729`）校验；
   - **多模态视觉层**：输入整页 + 缺陷局部裁剪图（以原生渲染和最终导出 PDF 渲染为依据），仅输出受限候选 Patch；必须用含**正常复杂专业版面 + 人造缺陷版面**的盲测集同时考核**漏检率与误改率**！

### 6.4 混合语义能力检索与 Top-300 Esri 错误码鉴别诊断引擎

- **渐进演进的离线检索引擎（内置 SQLite）**：
  - 先把 2,028 GP 的版本化元数据、中英文别名、`GetParameterInfo` 命名参数表（统一 `worker.gp` / `run_gp_generic` / `worker.workflow` 的命名参数绑定）、79 份 DAML 与 Recipe Manifest 建成 **SQLite FTS5 BM25 索引**；再按真实检索失败轨迹增量叠加本地轻量向量重排与 I/O 数据类型图谱路径推荐。
- **鉴别诊断库（信号 → 探针 → 动作）与智能熔断**：
  - 针对 `000464`（Schema Lock，结合 `TestSchemaLock()` + 活跃引用定位而非盲删 `.lock`）、`000732`、`000210`、`000824`、`000816`、`000539`、`001156`、`002041`、`999999` 等高频故障，按**可观测信号 + 诊断探针结果**精准分流根因（避免同码异因被粗糙熔断误杀），仅在确认同根因重复失败时熔断并经 MRTR 求助人类。

### 6.5 Enterprise / Portal 与云原生空间协处理器双引擎

1. **Portal / Enterprise 桥（`backend: portal`，严格区分于 Pro 内 `CURRENT`）**：
   - 已核实本机 `arcgispro-py3` **已预装 `arcgis 2.4.3`**，其 `GIS("pro")` 通过 `arcpy.GetActivePortalURL()` + `GetSigninToken()` 在符合条件的外部脚本中复用门户身份（需实测自动登录/Named User 会话条件并提供显式 Portal 回退）；**它与依赖应用内宿主的 `ArcGISProject("CURRENT")` 属于两项完全独立的机制，绝不混为一谈**；
   - **先只读与本地暂存，再受控企业写**：`portal.whoami_and_status` / `portal.search_content` → `arcpy.sharing`（`FeatureSharingDraft` 支持 `offline`/`offlineTarget`）+ `exportToSDDraft` + `StageService` 本地预审与暂存（A075/A081）→ 确认数据注册、共享范围与覆盖目标后再发布；
   - **Branch Versioning 状态机（A013）**：显式维护服务端 `sessionId`、读写锁与版本身份，动态发现 ArcGIS Enterprise 11.5 vs 12.0+ 锁行为差异；冲突集绑定 GlobalID 审批，超时先查服务端状态禁止换键重发；目标部署已启官方 Enterprise MCP 时优先复用其服务能力。
2. **云原生空间协处理器（`backend: open_geo`）**：
   - 已核实本机 Pro Conda 环境**已预装 `python-duckdb 1.3.2` 与 `PyArrow 22`**（Spatial 扩展实际加载待实测）；先用于带列裁剪的 Parquet/GeoParquet 属性聚合、covering/bbox 包围盒预筛与分区导出，再交由 Pro 3.7 原生 GeoParquet / 多文件要素连接做精确空间运算与渲染（显式遵守 Esri Parquet 几何列/压缩约束，并分开计测扫描、导出、Pro 首开缓存与绘制耗时，记录轴序/CRS/Z/M 往返损益）。

---

## 第七章：严谨的 4 阶段 / 20 个工作包实施路线图、同场评测体系与风险治理

### 7.1 关键路径依赖图（CPM — 精确 20 个工作包：`P1-0..5` + `P2-1..5` + `P3-1..5` + `P4-1..4`）

```mermaid
flowchart LR
    P1_0["P1-0: 修复3项高危事务缺陷+解耦状态目录+3组实证标定+最小DST"] --> P1_1["P1-1: Monorepo归一与微内核渐进拆分"]
    P1_0 --> P1_2["P1-2: 四车道快照解耦+资源修订ETag+锁诊断"]
    P1_1 --> P1_3["P1-3: Warm ArcPy分池对照+JobObject"]
    P1_1 --> P1_4["P1-4: 外部挂载ACL+三级诚实证据+跨后端契约"]
    P1_2 & P1_3 & P1_4 --> P1_5["P1-5: 快读/waitMs+MCP 2026原语+早验A032"]

    P1_5 --> P2_1["P2-1: 真CaMeL分权CodeAct+受控CURRENT探索"]
    P1_5 --> P2_2["P2-2: 双语FTS5/向量检索+命名GP+诊断熔断"]
    P1_2 --> P2_3["P2-3: 双样板制图DSL+语义CIM差分+Layout/Export"]
    P2_3 --> P2_4["P2-4: CartoCritic盲测闭环+轻量Pro DockPane"]
    P1_3 --> P2_5["P2-5: Pro原生差分+IDA解.atbx多值+RFT/EXPLAIN"]

    P2_1 & P2_2 --> P3_1["P3-1: Portal只读/暂存发布+Branch Versioning"]
    P2_1 --> P3_2["P3-2: DuckDB/GeoParquet/COG协处理器"]
    P2_5 --> P3_3["P3-3: 完整EXPLAIN上下界+Terraform式Diff+绘制诊断"]
    P2_4 --> P3_4["P3-4: 完整Pro DockPane协同+MCP Apps卡片"]
    P2_1 & P2_2 --> P3_5["P3-5: 旗舰Recipe产品化+Charts/LAS/BIM/配准"]

    P1_5 & P2_4 & P3_1 --> P4_1["P4-1: 同场SOTA评测(含对标对手/人工)+6类蜕变+全量DST"]
    P1_1 & P3_4 --> P4_2["P4-2: OpenTelemetry全链路+故障黑匣子"]
    P1_2 & P4_1 --> P4_3["P4-3: Pro 3.3-3.7+双框架矩阵+多机升级恢复验证"]
    P4_1 & P4_2 & P4_3 --> P4_4["P4-4: 多宿主一键分发+签名发布+开源生态文档站"]
```

---

### 7.2 详细工作包分解表（4 阶段 · 精确 20 个工作包 · 全部含硬性 DoD）

#### Phase 1：`v1.0` — 事务铁壁闭环、性能与大规模解封（预计 5–7 周，6 个工作包）
> **阶段目标（融合 Codex 纠偏）**：**先堵死 3 项高危并发/持久漏洞并跑出三组真实基线数据**，再打破最大瓶颈（队头阻塞、大数据外部挂载、冷启动、普通能力往返税与早期 A032 跨机验证）。

| WP | 工作包名称 | 核心改造范围与精确文件目标 | 估时 | 量化验收门禁（Definition of Done） |
| :---: | :--- | :--- | :---: | :--- |
| **P1-0** | **3 项高危事务缺陷清零 + 状态目录解耦 + 最小 DST + 三组基线标定** | ① SQLite 单事务落库（意图+作业+事件+**持久化物理资源占用与 `outcome_unknown` 隔离锁**）+ 取消意图落库与准入复检（修复 D15）；② `restore_operation` 改单段原子比对提交（修复 D16）；③ 解耦 `installRoot` 与 `stateDir`/Pipe 名以支持平滑升级不丢历史（修复 D17）；④ 建最小 `MockProKernel` 故障注入测试；⑤ 实测三组基线（百图层/长 GP 耗时、大 GDB 路线、地质图册重开） | 1.5 周 | 故障注入 100% 阻断 `outcome_unknown` 后同资源新写入、恢复 TOCTOU 与取消竞态；原 `installed-0.9.0` 历史无缝迁移零丢失；三组实测分位数报告落盘 |
| **P1-1** | **Monorepo 归一与 Strangler Fig 微内核拆解** | 统一主干版本至 `1.0.0`；按行为与回归边界增量剥离 `src/engine.mjs`（65 KB 单体）为深模块 + `CapabilityRegistry`；消除 `ProTools.cs:52-87` 五组重复包装；协议升级为 `arcgis-pro-agent/v2`（SemVer + 特征位图协商，兼容 `v1`） | 1 周 | 既有 89 Node + 74 Python 回归全绿；新增标准能力仅改 1 个 Manifest 模块；零版本漂移 |
| **P1-2** | **四车道并发解耦 + 公开事件 ETag + 谓词查询/批改修复 + 锁诊断** | 解耦 `engine.mjs`/`bridge.mjs`/`ConnectorModule.cs` 三层外围锁：Lane C 无锁、Lane R 不可变快照 + 短 MCT 读、Lane G 释放 `GPThread` 桥锁（由 SQLite 持久化数据源锁防冲突）、Lane E 异步互斥 + `EditOperation.CreateChainedOperation()`；用官方公开事件（`ProjectItemsChangedEvent`/`LayoutEvent`/`ElementEvent`/`MapMemberPropertiesChangedEvent` 等）驱动资源修订号；升级 `DataTools.cs` 支持类型化谓词树（`AND/OR/IN/LIKE`/日期/`SpatialQueryFilter`）+ Keyset 分页；修复 `ArcadeBatchTools.cs` 2N 游标为单次批量查改读回；新增 `diagnose_locks` (`TestSchemaLock`) | 1.5 周 | 长 GP 运行中并发缓存读与短实时读 P95 达实测目标（**< 30 ms** 快照读）；百图层工程 `inspect_world_model` 耗时较 P1-0 基线下降 **≥ 80%**；无关图层编辑零误报 `STALE_CONTEXT`；100 行批改从 200 次游标降至 2 次 |
| **P1-3** | **Warm ArcPy 分池监督进程（先单族对照再扩容）** | 缓存目录/描述/许可元数据；新建 `WorkerSupervisor` + 分池暖进程（保留官方 `propy`/Conda 激活语义 + 先挂 Windows Job Object 覆盖进程树 + 每任务独立 `EnvManager`/`TEMP`/`scratch` + 游标释放后 `ClearWorkspaceCache()`）；先对只读与新产出工具族做冷/暖对照实测与 A→B 污染测试，第三方 `.pyt` 与重型 C 扩展强制隔离冷进程 | 1 周 | 对比 P1-0 冷启动基线，连续 10 次受控工具总耗时显著下降（目标 **≥ 70%**）；A→B 污染用例 0 泄漏；强杀后 **< 2 s** 自愈零僵尸 |
| **P1-4** | **外部挂载 ACL + 三级诚实证据模型 + 跨后端数据语义契约** | 实现 `mounts.json`（按 `GetFinalPathNameByHandleW` 防 junction/硬链接/ADS 逃逸，区分 `.sde` 文件只读与 DB 角色只读）；落地三级诚实证据（Level 1 快速变化探测 / Level 2 不可变代次与快照 / Level 3 严格全量 SHA-256）；定义跨后端数据语义契约（登记定义查询/选择集/连接/分辨率/域/附件/关系保真与损失） | 1 周 | 外部大 GDB 实现零拷贝快速准入 + 同大小中段变更/严格模式四组独立验收通过；只读挂载 100% 拦截越权写入 |
| **P1-5** | **Tier 0/1 ACI + MCP `2026-07-28` 原语 + 提前关闭 A032 跨机门禁** | 保留 v1 兼容，新增 `read_capability`（1 轮快读）与 `execute_operation(waitMs)`；激活 SDK `2.3.1` 内置 `registerResource`/`registerPrompt`/`ctx.mcpReq.notify`（仅在请求在途期推 `notifications/progress`，返 Task 句柄后严格停止并走序号查询/Tasks 扩展）与 MRTR `input_required`；修复 `mcp_result.mjs` 完整 JSON 重复塞入上下文，超预算外置带权 Artifact Handle；在第二台独立合规机/隔离环境提前跑通安装→钻孔→PDF 验收（关闭 A032） | 1 周 | 常规多步操作轮次与上下文体积较 v0.9.1 基线实测显著下降；MCP `2026-07-28` 协议合规测试全绿；**A032 转为 `VERIFIED_CASE`** |

#### Phase 2：`v1.5` — 分权 CodeAct、双语语义检索、双样板制图、盲测审图、轻量 DockPane 与 `.atbx`/RFT（预计 6–8 周，5 个工作包）
> **阶段目标**：拉升 Agent 专业自主编排、制图交付与人机实时协同能力，同时在安全边界上做到全网最严。

| WP | 工作包名称 | 核心改造范围与精确文件目标 | 估时 | 量化验收门禁（Definition of Done） |
| :---: | :--- | :--- | :---: | :--- |
| **P2-1** | **真·CaMeL 分权 CodeAct + 受控 `CURRENT` 评估与落地** | 构建**双进程分权沙箱**：受限计算进程（OS 限权 + Job Object + 无网 + 无凭据 + AST 形状审查）仅通过受信类型化 GIS 代理调用强类型 `gis` SDK；建立不可信数据污点策略阻止属性文本改变授权/目标路径；在明确线程/撤销/取消/故障边界前提下，以公开 SDK/Notebook 为主、审慎评估并隔离落地受控 `CURRENT` 共执行通道 | 2 周 | 10 步复合空间分析单轮 CodeAct 完成且较 v0.9.1 基线实测 Token 降幅 **≥ 75%**；红队注入与越权用例（含正常任务零误拒对比）100% 通过 |
| **P2-2** | **双语混合语义检索 + 统一命名 GP 参数 + 鉴别诊断自愈** | 构建版本化元数据 + 中英文别名 + SQLite FTS5 索引（按真实失败轨迹叠加本地向量重排与 I/O 路径推荐）；统一 `worker.gp`/`run_gp_generic`/`worker.workflow` 的命名参数绑定；建设“信号→探针→可执行动作”鉴别诊断库与根因级熔断器 | 1.5 周 | 100 句中英文专业寻工具集 Top-5 召回率 **≥ 92%**；`000464` 锁冲突/缺失变换/错位参数自愈闭环通过实测 |
| **P2-3** | **双样板出版级制图 DSL + CIM 语义差分 + 完整 Layout/Export** | 从**地质图/剖面图册**与**专题统计图册**两条真实交付样板抽取一等制图 DSL（复用 `.lyrx`/`.stylx`/`.pagx`）；补齐 `LayoutAuthoringTools.cs`（完整字体/比例尺/指北针/格网/表框/图表框/动态文本/鹰眼框）与 `ViewTools.cs`（`DoEmbedFonts`/`DoCompressVectorGraphics`/`HasGeoRefInfo`/AIX/SVG/CMYK）；实现目标对象语义差分 CIM 更新（支持数组/默认值/冲突提示） | 2 周 | 两条真实样板端到端零手写原始 CIM 生成可编辑 APRX/PAGX 与出版级 PDF，独立重开与字体/图层/图例读回全通；人机并发改不同元素零覆盖 |
| **P2-4** | **CartoCritic 盲测审图闭环 + 轻量 Pro WPF DockPane（提前落地！）** | 实现零误杀确定性硬审（豁免合法叠放、用途驱动比例尺策略、PDF 矢量/栅格分检、CVD）+ 整页/局部裁剪视觉审图器，在含正常复杂版面的盲测集上标定漏检率与误改率；**提前上线瘦身版 Pro 内 WPF DockPane**（显示活跃任务、受影响资源、计划差异、一键取消、人工接管检查点与 `outcome_unknown` 对账面板） | 1.5 周 | 盲测集（正常版面 + 缺陷版面）漏检率 ≤ 5% 且误改率 ≤ 5%；实测“Agent 改符号 → 用户在 DockPane 暂停并改另一元素 → Agent 续跑”及同字段冲突检测全通 |
| **P2-5** | **Pro 原生差分 + IDA 攻克 `.atbx` 多值 + RFT 融合 + 早期危险代价拦截** | **优先采用 Pro 原生最小对照模型差分**（先打通 `Intersect` 与 `MosaicToNewRaster` 多值变量连接，遇未明编码再用 `rea` + IDA 9.1 静态取证补盲）；扩展已有 A034 `linear.rft.json` 实现工作流局部栅格算子零落盘 RFT 子集融合；提前上线 `explain_plan` 核心危险输出上下界拦截（防 50 GB 栅格/磁盘撑爆） | 1.5 周 | `Intersect`/`MosaicToNewRaster` `.atbx` 通过打开/编辑/保存重开/`ImportToolbox`/运行/按值读回全链；RFT 融合链实测显著提速且像元误差满足容差；危险输出预检 100% 拦截 |

#### Phase 3：`v2.0` — 企业协作、云原生协处理与完整专业交付生态（预计 6–10 周，5 个工作包）
> **阶段目标**：补齐 Enterprise / Portal / Web GIS 半壁江山，把 146 散落脚本升级为可复用旗舰 Recipe 产品线，完善混合主动交互。

| WP | 工作包名称 | 核心改造范围与精确文件目标 | 估时 | 量化验收门禁（Definition of Done） |
| :---: | :--- | :--- | :---: | :--- |
| **P3-1** | **Portal / Enterprise 桥（只读→暂存→发布 + Branch Versioning）** | 基于已装 `arcgis 2.4.3` 实现 `GIS("pro")`（含显式回退）与 `arcpy.sharing`/`exportToSDDraft`/`StageService` 本地预审暂存（A075/A081）；构建维护服务端 `sessionId`、兼容 Enterprise 11.5 vs 12.0+ 锁差异的 Branch Versioning 冲突对账与审批提交状态机（A013）；接入 Field Maps 离线配置与断网回传验证（A061/A079）；兼容复用官方 Enterprise MCP | 2.5 周 | 离线 `.sd` 打包分析全通；在匹配 Portal/Enterprise 环境下完成 Web Layer 发布独立读回与真实双编辑者版本冲突解决 |
| **P3-2** | **DuckDB-Spatial / GeoParquet / COG / STAC 协处理器** | 实测本机已装 `python-duckdb 1.3.2` + `PyArrow 22` 的 Spatial 扩展链路；实现带列裁剪、GeoParquet covering/bbox 剪枝的千万级数据预筛与分区导出，对接 Pro 3.7 原生 GeoParquet / 多文件连接与既有 A033 STAC 链路；显式记录往返精度/CRS/Z/M 损益 | 1.5 周 | 百万级 GeoParquet 分段计时报告（扫描/导出/Pro 首开缓存/查询/绘制）达标且无损关键业务字段与 CRS |
| **P3-3** | **完整空间 `EXPLAIN` 成本器 + Terraform 式工程 Diff + 绘制性能诊断** | 完善矢量/栅格上下界采样成本模型；实现 `.aprx` 制图与工程声明式 `plan`/`apply`/Drift 检测；结合 `ArcGIS.Desktop.Sharing` 的绘制性能指标提供“地图重绘慢”根因图层诊断 | 1.5 周 | 10 组轻/重任务成本区间覆盖率 ≥ 85%；能精确检出人类手动修改引发的配置漂移与慢图层瓶颈 |
| **P3-4** | **完整 Pro 内人机混合协同 DockPane + MCP Apps 统一投影** | 扩展 P2-4 轻量 DockPane：增加空间差异高亮图层、步骤级回滚、编辑冲突裁决 UI；在同一状态源上为支持 **MCP Apps** 的外部宿主投影交互式计划与预览卡片，避免双套控制面分裂 | 1.5 周 | Pro 内 DockPane 与外部 MCP Apps 宿主共享同一状态源，并发取消/冲突裁决/回滚一致性测试全绿 |
| **P3-5** | **旗舰 Recipe 产品化 + Charts / Data Engineering / LAS / BIM / 配准** | 按 Codex 建议先将 3 条高价值链（**钻孔→剖面→可编辑图册、STAC→影像→可核验专题图、PostGIS→查询图层→制图**）打磨为带 Schema/许可/校验器的标杆 Recipe 产品，再分批收编其余有价值的 `examples/local-workflows/` 脚本（区分生产、控制与验证用途），建新配方晋级门禁；补齐一等 `CIMChart`、Data Engineering 统计剖析、LAS 点云交互、BIM/IFC 楼层过滤与 LOO 残差受控 Georeferencing | 2.5 周 | 3 条旗舰 Recipe + 首批 5 大领域包可通过语义检索 1 步调用并带独立验真；Charts/LAS/BIM/配准各自通过独立数值与重开验收 |

#### Phase 4：`v2.5` — 全网公信力：同场 SOTA 评测、全链路可观测、多版本兼容与开源分发（预计 4–6 周，4 个工作包）
> **阶段目标**：用透明可复现的同场评测成绩与零门槛跨版本安装体验，确立“全网最完美”的客观实证地位。

| WP | 工作包名称 | 核心改造范围与精确文件目标 | 估时 | 量化验收门禁（Definition of Done） |
| :---: | :--- | :--- | :---: | :--- |
| **P4-1** | **`ArcGIS-Agent-Bench` 同场公开评测 + 6 类空间蜕变 + 全量 DST** | 建立固定数据、任务、主机、许可、宿主、模型、Token/时间预算与独立验收人的**同场评测套件**（融合 GeoBenchX、GISAgentBench 精选、GeoAnalystBench 与本项目复杂任务，**同场横评 `v0.9.1` vs `v2.x` vs `Knight60` vs `muend` vs 人工 Pro 基线**）；运行带算子前提的 6 类空间蜕变 MR1–MR6 与全量故障注入 DST | 2 周 | 发布可完全复现的 `BENCHMARK.md`（公开首次成功率、专家修订时间、静默错产物数、数据/显示保真、P95 延迟、Token、可解误拒率与不可解真拒答率）；免许可 CI 稳定运行 |
| **P4-2** | **OpenTelemetry 全链路时间线 + 脱敏故障黑匣子** | 跨 `MCP → Daemon → Pipe → Add-in → Warm Pool → UIA` 注入统一追踪上下文与资源时间线；提供脱敏故障复现包一键导出 | 1 周 | 任意失败或慢任务 10 秒定位根因 Span；故障包经自动扫描零凭据/隐私泄露 |
| **P4-3** | **多 Pro 版本兼容矩阵（3.3 LTS–3.7+）+ 多机升级/恢复验证** | 构建 `.NET 8`（Pro 3.3–3.6）与 `.NET 10`（Pro 3.7+）双目标 Add-in/UIA 条件编译与参考程序集/Python ABI 兼容测试矩阵；在至少 2 套独立接收环境实测全新安装、中文/混合路径、长文件名、CJK 字体、多 DPI、代理、热升级与原版回滚 | 1.5 周 | 两套独立物理机/VM 全矩阵通过安装、业务执行、升级保历史与一键回滚 |
| **P4-4** | **多宿主一键分发 + 代码签名 + 企业受管 HTTP 网关 + 开源文档站** | 一键适配 **Antigravity / Claude Desktop / Claude Code / Codex / Cursor / VS Code Copilot / Windsurf**；提供可选 Streamable HTTP + OAuth 2.1 企业受管网关；完善中英双语架构 ADR、STPA 安全白皮书、Recipe 贡献规范与已签名 `.esriAddinX` | 1.5 周 | 新用户从下载到在任意主流宿主中完成首条自然语言出图 **< 5 分钟** |

---

### 7.3 北极星 SLO / KPI 量化验收与同场对比总表

> **评测原则（吸纳 Codex 同场公信力建议）**：下表中的 `v0.9.1` 现状列区分“已核实实证”与“待 P1-0 实测标定”；所有 v1.0–v2.5 达标判定均须在**相同数据、相同 Pro 许可、相同模型与预算**下对比 `v0.9.1`、主流竞品（`Knight60`/`muend`）及资深人工基线出具原始回执。

| 评估维度 | 核心 SLI 指标 | `v0.9.1` 基线 | `v1.0` (Phase 1) | `v1.5` (Phase 2) | `v2.0–v2.5` 全网 SOTA |
| :--- | :--- | :---: | :---: | :---: | :---: |
| **交互效率（ACI）** | 常规只读/轻写平均 MCP 往返轮次 | 3+ 轮（普通能力） | **1 轮** | **1 轮** | **1 轮** |
| **复合任务 Token** | 10 步复合空间分析总上下文消耗 | 待 P1-0 实测锁定 | 较基线降 ≥ 40% | **较基线降 ≥ 75% (CodeAct)** | **较基线降 ≥ 85%** |
| **后台执行速度** | 连续 10 次受控工具总耗时（含初始化） | 待 P1-0 实测锁定 | 较基线降 **≥ 70%** | 持续优化 | + RFT / DuckDB 加速 |
| **并发与百图层工程** | 长 GP 时快照/短实时读 P95；百图层上下文 | 阻塞至 GP 结束 | **快照 < 30 ms；上下文降 ≥ 80%** | 持续稳态 | 零队头阻塞 |
| **大数据生产规模** | 外部大 GDB 零拷贝快速准入 + 严格路线 | 需暂存且全量双哈希 | **快速准入 < 500 ms + 严格可选** | 稳定扩展 | **支持百万级 GeoParquet/COG** |
| **事务与故障韧性** | D15/D16/D17 故障注入窗口静默数据损毁数 | 存在 3 项源码窗口 | **0 损毁（全量覆盖故障集）** | **0 损毁** | **0 损毁（报告覆盖状态空间）** |
| **专业能力与交付** | 126 项冻结矩阵 + 专家修订时间 | 106/126 (84.1%) | 107/126（含关闭 A032） | 112+/126 + 双样板制图 | **同场交付速度与质量全面领先** |
| **工具语义召回** | 100 句中英文专业寻工具 Top-5 召回率 | 待 P1-0 实测（子串） | ≥ 65% | **≥ 92%** | **≥ 95%** |
| **盲测审图质量** | 正常复杂版面误改率 / 缺陷版面漏检率 | 未建盲测 | — | **双 ≤ 5%** | **双 ≤ 3%（样本量 ≥ 60）** |
| **防幻觉与安全** | 不可解真拒答率 / 可解误拒率 / 红队注入拦截 | 未系统评测 | 注入 ≥ 95% | **注入 100% / 误拒 ≤ 3%** | **同场实测公开榜单** |
| **多版本与跨机交付** | 独立验证接收机数 / Pro 覆盖 / 首次出图耗时 | 1 机 / 仅 Pro 3.7 | **2 机 (关闭 A032)** | 2 机 | **≥ 2 机 / Pro 3.3–3.7+ / < 5 min** |

---

### 7.4 全项目工程风险登记册（Risk Register）

| 风险 ID | 风险描述 | 概率 | 影响 | 早期预警信号 | 缓解措施（Mitigation） | 应急预案（Contingency） |
| :---: | :--- | :---: | :---: | :--- | :--- | :--- |
| **R01** | Warm ArcPy 暖进程因 Esri 底层 C++ 内存泄漏或锁句柄未释放导致跨任务污染 | 中 | 高 | Worker RSS 持续攀升或偶发 `000464` 幽灵锁 | 每任务强制独立 `EnvManager` + `scratch.gdb` + `arcpy.management.ClearWorkspaceCache()`；达 4 GB / 50 次自动回收；重型 C 扩展强制走一次性冷进程 | 一键配置开关 `workerPool.mode=isolated` 瞬间无缝降级回单次进程模式 |
| **R02** | 基于 IDA 探索的 Pro 内部机制（如会话内 `CURRENT` Python）在 Pro 3.8 升级后失效 | 中 | 中 | Pro 启动探测（Probe）签名或行为自检失败 | **绝不依赖私有未公开 API 承载核心功能**；`.atbx` 只产出纯标准 JSON 数据；会话内 Python 严格隔离在可选 Probe 适配器内 | 自动无痛降级至公开 `Calculate Value` 或 Warm ArcPy 暖池，并输出清晰兼容提示 |
| **R03** | CodeAct 沙箱被复杂 Python 反射技巧（如 `__subclasses__`）绕过 AST 检查 | 中 | 极高 | 红队安全测试发现逃逸用例 | AST 检查仅作第一道防线，叠加 **Windows Job Object + Restricted Token / 低权工作目录 ACL + 禁用敏感内置属性 + 凭据永不进子进程环境** 的纵深防御 | 高敏企业环境支持策略一键禁用 `execute_gis_code`，仅开放白名单 `GeoIR` 与声明式能力 |
| **R04** | 大型 FileGDB 表级 Merkle 映射在不同 Pro 版本内部表编号偏移导致漏检外部篡改 | 低 | 高 | 外部修改测试中 Merkle Root 未变化 | 始终将 `a00000001.gdbtable` 目录表时间/大小纳入 Merkle Root，并与目标表要素数/Extent 组成双因子指纹；小库（≤32 MiB）维持全量 SHA-256 | 提供 `strictHash: true` 参数供法定/审计级作业强制全量校验 |
| **R05** | Esri 官方 Pro Assistant 未来大幅增强，挤压本项目生存空间 | 中 | 中 | Esri 发布开放多模型/完整本地 MCP 协议 | 牢牢占据 Esri 商业闭源生态**做不到也不愿做**的制高点：**模型无关（Claude/Gemini/GPT/本地开源通吃）、地学/科研深水区、跨开源生态（DuckDB/GDAL/LoopStructural/MintPy）、航天级事务安全与开源可审计评测** | 通过 Pro 3.7 `AIAssistantExtension` 与官方 Assistant 互操作互补，而非零和对抗 |
| **R06** | 重构 `engine.mjs`（65 KB 单体）与四车道 C# 期间引入隐蔽回归，破坏已有 106 项验收 | 中 | 高 | 单元/集成测试出现间歇性失败 | 严格实行 **Strangler Fig（绞杀者模式）** 增量重构：先建 `MockProKernel` 契约锁死 v1 外部行为，再逐模块剥离替换，绝不一次性推倒重写 | 保留 `v0.9.1` 完整离线安装包与插件回滚脚本，每阶段独立打 Tag 发布 |

---

### 7.5 立即启动的 Day-1 至 Week-2 行动纲领（实证驱动，先堵漏再加速）

1. **Day 1–2 · 安全解耦与基线锁定**：严禁直接重命名 `installed-0.9.0`（否则切走活 Pipe 与历史库）；先解耦 `installRoot` / `stateDir` / `mounts`，再把 `deliverables/github-source-0.9.1` 提升为主干开发工作区，并锁定三项回归基线。
2. **Day 3–5 · 首组实证与高危清零（P1-0 核心）**：写复现测试击中并修复 **D15（`outcome_unknown` 重启丢锁 + 非原子 SQLite/回执提交 + 取消登记竞态）** 与 **D16（`restore_operation` TOCTOU 窗口）**，落地最小 `MockProKernel` 故障注入套件。
3. **Day 6–9 · 第二/三组实证标定 + P1-2 并发突破**：用固定百图层工程 + 长 GP 实测控制、缓存读、短实时读、MCT 等待与真正执行耗时；用同一份大 GDB 实测零拷贝快速准入与严格一致输入路线；落地四车道解耦、公开事件 ETag 与 `DataTools`/`ArcadeBatchTools` 修复。
4. **Day 10–14 · P1-3/P1-4/P1-5 纵切落地**：跑通受控工具族 Warm ArcPy 冷/暖对照、外部只读挂载 ACL、1 轮快读 + `waitMs` 混合执行与请求内 `notifications/progress`，并用一条真实地质图册全链贯穿 Pro 保存、重开与导出——两周内以硬数据定音后续主投资方向！

---

## 第八章：Codex `0.172.0`（`gpt-6.2-sol max`）异构交叉评审辩论录与去偏裁决矩阵

按 `second-opinion` 规范，我们在严格只读沙箱中将初版计划书交由 **Codex CLI `0.172.0`（默认 `gpt-6.2-sol`, `reasoning_effort=max`）** 独立交叉评审。Codex 共执行 **39 条本地只读查证命令**（首批 3 条遇中文工作目录 `Err267` 后自行适配恢复，36 条成功）、**26 次一手官方文档检索**（Esri Pro 3.6/3.7、MCP `2026-07-28`、Microsoft Win32/.NET、GDAL OpenFileGDB、`muend`、`Knight60` 等）及 **4 次 GitHub 实时对比**，输出 48 KB 深度评审报告（原始全文保留于 [`codex_review_output.md`](file:///C:/Users/zhipe/.gemini/antigravity/brain/ba0fd9a7-37be-450a-b917-3052f09a6cea/scratch/codex_review_output.md)）。

遵循“**既充分吸收异构严审抓出的真实技术硬伤，又主动识别并剔除其固有的过度防御/保守偏差**”原则，全部裁决透明归档如下：

### 8.1 完全采纳的 15 项硬核纠偏与增量补强（已全面融入本版 v2.1）

| 序号 | Codex 命中要点 | 核实依据 | v2.1 吸收落点 |
| :---: | :--- | :--- | :--- |
| 1 | 抓出 `v0.9.1` 三个隐藏高危缺陷：`outcome_unknown` 内存锁重启丢失致新键穿透写、非原子 SQLite/回执提交、取消登记竞态 | `engine.mjs:131-138,206-209,453-479,553` | 新增 **D15**、**UCA-10**、**F0** 与最高优 **P1-0** |
| 2 | 抓出 `restore_operation` 先比对再另行 `prepare` 的 TOCTOU 窗口 | `engine.mjs:434-450` | 新增 **D16**、**P1-0** 单段原子恢复 |
| 3 | 抓出 `client.mjs:8-9` 用安装根派生 Pipe 名和历史库，禁止草率改名 `installed-0.9.0` | `client.mjs:8-9` | 新增 **D17** 与 **P1-0** 目录解耦前置步 |
| 4 | 纠偏 C# `ReaderWriterLockSlim` 跨 `await` 非法且 MCT 本质单线程 | Microsoft .NET / Esri Framework 文档 | 重写 **3.1** 与 **P1-2**（无锁快照 + 短 MCT + 解耦 `GPThread` + SQLite 持久锁） |
| 5 | 纠偏 MCP `2026-07-28` 进度规范：返回 Task ID 后 **MUST 停止**原请求 `notifications/progress`，澄清走 MRTR `input_required` | `modelcontextprotocol.io/specification/2026-07-28` & `@modelcontextprotocol/server 2.3.1` `.d.mts` | 修正 **6.2** 时序图与 **P1-5** 协议实现 |
| 6 | 纠偏 Pro SDK 真实 API：`LayoutEvent`/`ElementEvent`/`ProjectItemsChangedEvent`、`PDFFormat.DoEmbedFonts`/`DoCompressVectorGraphics`/`HasGeoRefInfo`、`EditOperation.CreateChainedOperation()` | Esri Pro 3.6/3.7 SDK 官方文档 | 全部修正于 **3.1 / 3.2 / 6.3 / P2-3** |
| 7 | 纠偏 FileGDB 头尾 64 KB 抽样不能冒充完整内容校验 | FileGDB 物理结构与 GDAL `OpenFileGDB` 源码 | 升级为 **3.2** 三级诚实证据模型（快速探测 / 不可变代次 / 严格全量） |
| 8 | 核实本机 `arcgispro-py3` 已预装 **`arcgis 2.4.3`、`python-duckdb 1.3.2`、`PyArrow 22`**，并清晰区分外部 `GIS("pro")` 与应用内 `CURRENT` | 本机环境元数据 + Esri 官方认证文档 | 写入基线与 **6.5 / P3-1 / P3-2** |
| 9 | 纠偏地理坐标系 `Buffer` 存在合法测地线模式，不可一刀切封禁 | Esri `Buffer` 工具文档 | 升级为 **3.3 / UCA-1** 算子×CRS×测量方法三维包线 |
| 10 | 纠偏 Warm Worker 不能粗暴清空 `PATH`，需保留 `propy`/Conda 激活语义，且先挂 Job Object | Esri Pro 3.7 Python 启动文档 | 修正 **3.1 / P1-3** |
| 11 | 升级 CodeAct 安全为**真·CaMeL 双进程分权**（AST 非 OS 沙箱，凭据与 ArcPy 留在受信代理） | CaMeL 论文 + Win32 边界 | 升级 **3.3 / 6.2 / P2-1** |
| 12 | 补充**跨后端数据语义契约**（定义查询/选择集/连接/分辨率/域/附件/关系保真与损益） | `ProTools.cs:210` & `VALIDATION.md:39` | 融入 **3.2 / P1-4** |
| 13 | 提前落地**轻量 Pro WPF DockPane（v1.5）**、**最小 DST 故障注入（v1.0）**、**A032 跨机验收（v1.0）**与**危险代价拦截（v1.5）** | 风险前移原则 | 全面前移至 **P1-0 / P1-5 / P2-4 / P2-5** |
| 14 | 提出 `.atbx` 应优先 **Pro 原生最小对照差分**（`Intersect` + `MosaicToNewRaster`）再以 IDA 定向补盲 | `modelbuilder.py:161,404-427` | 升级 **3.3 / P2-5** |
| 15 | 严格区分实证数据与先验估算，补充 `muend/arcgis-mcp-bridge` 对标与**同场公平 SOTA 评测协议**，并修正文件/工作包/蜕变关系计数口径 | `coverage-current.json` & `muend` 仓库 | 全面校准 **执行摘要 / 1.1 / 3.4 / 4.4 / 7.2 / 7.3** |

### 8.2 识别并审慎拒绝的 5 项保守/防御偏差（守住「全网最完美 SOTA」上限）

| 序号 | Codex 的保守倾向表现 | 为何不盲从（辩证判断） | 本计划书的平衡决策 |
| :---: | :--- | :--- | :--- |
| 1 | 将 `CURRENT` 会话内协同、多后端工作流编译、全行业 Recipe 体系、远程受管网关降级为“按验证结果追加（Maybe Later）” | 一味推迟高天花板差异化能力，会让项目停留在“极其稳健但体量/生态偏窄的个人工具”，无法在全网层面超越 `Knight60` + Esri 官方生态组合 | **目标绝不降级，落地采用门禁递增**：先跑窄纵切（单暖池族/3 条旗舰 Recipe/2 个 `.atbx` 典型），验证过关立即横向铺开至全生态 |
| 2 | 淡化 65 KB `engine.mjs` 单体改造成本（“重构收益未证实”）与普通能力 3 轮交互税 | 40+ 常规只读能力走 `prepare→start→get` 对真实 Agent 体验打击极大；在 65 KB 压缩单体上继续叠 15 个大特性必然拖垮研发速度 | 采纳 **Strangler Fig 渐进剥离**（不搞高风险大爆炸重写，但坚决在 v1.0 完成核心深模块解耦与 1 轮快读） |
| 3 | 过度淡化多学科宏观治理框架（FMEA / VSM / Cynefin / Wardley）与先验目标的决策价值 | 缺乏顶层系统工程与战略边界（什么该自研、什么该复用、什么任务该走哪条路由），工程团队很容易沦为“局部修 Bug 机器” | **保留全部系统科学与工程管理顶层框架**，同时严守 Codex 口径：明确标注先验估计并用 Week 1–2 三组实测第一时间替换为真实遥测数据 |
| 4 | 对 CartoCritic 视觉审图偏于保守（倾向仅做基础页面合规检查 + 极有限提示） | 制图质量是 GIS 专业人士最看重的交付脸面，真正打通“硬审 + VLM 视觉精修 + 盲测控误改”将是全网独一无二的杀手锏 | 吸收其零误杀与盲测集校准要求，**坚决保留完整双引擎 CartoCritic 闭环** |
| 5 | 建议仅靠 Pro 原生对照而不强调 `rea` + IDA Pro 9.1 深度静态分析的价值 | 对常规格式差分确实更快，但在遇到未文档化 DAML `CanExecute` 条件键、`PythonService`/`AfKernel` 宿主机制及复杂 `.atbx` 边缘序列化时，本机 IDA Pro 9.1 是不可替代的降维打击工具 | 确立 **“公开 API 第一 → 原生差分第二 → IDA Pro 9.1 静态取证定向破壁（严守 ABI 隔离）”** 的三阶工程纪律 |

### 8.3 双模型共识确立的终极 SOTA 胜负手

双方在激烈辩论后高度一致地收敛出一条定义“全网最完美 ArcGIS Pro Agent”的终极标尺：
> **给同一项真实复杂的 GIS 专业工作，在相同授权、数据与模型预算下，能够以更少的交互轮次与更低的 Token 成本，更快交付语义零失真、视觉达出版级、可在 ArcGIS Pro 中由人类专家无缝继续编辑、且任意节点失败后均可 100% 追账与安全恢复的真实成果。**

---

## 附录：完整实证源码、二进制与跨学科学术参考文献

1. **本项目核验源码、实证基线与异构评审原件**：GitHub [`Nolanlaw/arcgis-pro-agent@59254426`](https://github.com/Nolanlaw/arcgis-pro-agent/commit/5925442695a9010272177f5bf3203ae5c0f8dcee)、[`deliverables/github-source-0.9.1`](file:///e:/临时文件（processing）/三维建模/arcgis-pro-agent/deliverables/github-source-0.9.1/README.md)、[`PLAN.md`](file:///e:/临时文件（processing）/三维建模/arcgis-pro-agent/PLAN.md)、本机 Pro 3.7 `E:/ArcGIS/Pro37/bin/Extensions/{Assistant,Python,Geoprocessing,Sharing,Charts,DataEngineering}` 只读元数据探查、以及 Codex `0.172.0` (`gpt-6.2-sol max`) 未删改只读评审报告 [`codex_review_output.md`](file:///C:/Users/zhipe/.gemini/antigravity/brain/ba0fd9a7-37be-450a-b917-3052f09a6cea/scratch/codex_review_output.md)。
2. **Autonomous GIS 与地理智能评测文献**：Li, Z. & Ning, H. (2023) *Autonomous GIS*, IJDE 16(20); Akinboyewa, T., Li, Z., Ning, H. & Lessani, M. N. (2025) *GIS Copilot*, IJDE 18(1); Li, Z., Ning, H., et al. (2025) *Annals of GIS*; Ning, H. & Li, Z. (2026) *Springer Encyclopedia of GIS*; *GeoBenchX*; *GISAgentBench (GABench)*; *GeoAnalystBench*; *MapEval* (PMLR v267 / ICML); *CartoAgent*; *GeoReasoner*.
3. **AI Agent、安全与 MCP 规范**：Yang, J. et al. (2024) *SWE-agent (ACI)*, NeurIPS; Wang, X. et al. (2024) *CodeAct*, ICML; Debenedetti, E. et al. (2025) *CaMeL: Defeating Prompt Injections by Design*, Google DeepMind & ETH Zurich (`arXiv:2503.18813`); Wang, G. et al. (2023) *Voyager*; Shinn, N. et al. (2023) *Reflexion*; Anthropic (*Building Effective Agents*, *Writing Effective Tools*, *Code Execution with MCP*); Cloudflare (*Code Mode*); Manus (*Context Engineering*); OWASP (*MCP Top 10*); Model Context Protocol Specification `2026-07-28` (`progress`, `mrtr`, `extensions/tasks`, `extensions/apps`).
4. **Esri / Microsoft / 开源空间官方一手文档**：Esri Pro SDK (`ProConcepts-Framework`, `ProConcepts-Editing`, `ProConcepts-Layouts`, `ProConcepts-Geodatabase`, `ProGuide-NET-10-Upgrade`, `ProGuide-Create-a-Pro-Assistant-Function`, `PDFFormat`, `GPThread`, `FeatureSharingDraft`, `StageService`, `Parquet in ArcGIS`, `Buffer`, `EnvManager`, `ClearWorkspaceCache`, `TestSchemaLock`, `ArcGISProject`); Esri Enterprise Version Management REST API; GDAL `OpenFileGDB` (`ogropenfilegdbdatasource.cpp`); GeoParquet v1.1.0; DuckDB Spatial; Microsoft Win32 (`Job Objects`, `GetFinalPathNameByHandleW`, `Hard Links and Junctions`, `ReaderWriterLockSlim`).
5. **计算机科学、系统科学、工程管理与人机交互经典**：Parnas (1972); Brooks (1987); Ousterhout (2018); Meyer (1992); Kung & Robinson (1981); Mohan et al. (1992 *ARIES*); Selinger et al. (1979); Garcia-Molina & Salem (1987 *Sagas*); Fischer, Lynch & Paterson (1985 *FLP*); Chen et al. (1998 *Metamorphic Testing*); FoundationDB *Deterministic Simulation Testing*; Cousot & Cousot (1977); Armstrong (2003 *Erlang/OTP*); Ashby (1956); Beer (1972 *VSM*); Meadows (1999/2008); Leveson (2011 *STAMP/STPA*); INCOSE SE Handbook; Wardley Maps; Snowden *Cynefin*; Goldratt *TOC*; ISO/IEC 25010 & 27037; Horvitz (1999 *Mixed-Initiative UI*).
6. **公开桌面/GIS 生态对标项目**：`Knight60/ArcGIS-Pro-MCP`、`joshisman0925/arcgis-pro-mcp`、`muend/arcgis-mcp-bridge`、`nicogis/MCP-Server-ArcGIS-Pro-AddIn`、Esri Pro 3.6/3.7 Assistant & Enterprise 12.2 MCP (`Esri/arcgis-enterprise-mcp-resources`) & Location Services MCP & Agentic Dev Toolkit、`qgis_mcp`、CARTO Agentic GIS、`blender-mcp`、`mcp-servers-for-revit/revit-mcp`、`Unreal-MCP`/`Unity-MCP`。
