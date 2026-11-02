# ArcGIS Pro Agent

通过支持 MCP 的本地 Agent，用自然语言操作 ArcGIS Pro，处理钻孔、地质模型、剖面和批量出图。

本包包含 Pro 插件、连接服务和运行所需的 Node.js。安装前请先确认本机的 ArcGIS Pro 可以正常打开。

## 环境要求

- Windows 64 位。
- 已安装并授权的 ArcGIS Pro 3.7，且 ArcPy 可用。
- 支持本地 stdio MCP 的 Agent。安装器可尝试配置 Codex CLI；其他 Agent 可按下文手动接入。
- Pro 3.7 所需的 x64 .NET 10 Desktop Runtime；诊断会实际启动 UIA 客户端的零操作探针。
- 一个可写的解压目录。ArcGIS Pro、许可证和 Agent 的模型账号需要自行准备。

## 安装

1. 完整解压 ZIP，例如解压到 `C:\GIS\ArcGISProAgent`。路径可以包含中文和空格。
2. 保存工程并关闭 ArcGIS Pro，然后双击 **安装.cmd**。
3. 安装器会检测 Pro、ArcPy 和 Codex，并安装插件、配置可用的 Codex MCP 连接。
4. 重新打开 Pro，再打开或新建 Agent 对话。
5. 双击 **诊断.cmd**。显示 `CONNECTED` 后，就可以让 Agent 读取当前工程。

安装后请保留解压目录，连接配置会使用这个目录中的文件。安装器遇到不同的同名插件或 MCP 配置时会提示冲突，供你检查。

### 接入其他 Agent

安装完成后，将 `state/agent-config.json` 中的 `mcpServers.arcgis_pro_agent` 配置添加到你的 Agent。Codex 配置片段保存在 `state/codex-mcp.toml`。

这两个文件在安装时根据本机路径生成，请使用自己电脑上的文件。

## 开始使用

打开一个 Pro 工程后，可以在 Agent 中输入：

> 列出当前工程的地图和图层，告诉我是否有未保存的修改，先不要更改数据。

> 检查这份孔口表和测斜表，确认坐标系和单位后生成钻孔轨迹。

> 按工程中的布局模板，为指定钻孔导出 PDF 和图册。

> 根据已确认的岩性分层、地质接触点和建模范围，生成三维地质体素模型，并沿指定测线切出剖面。

日常数据处理和工程编辑通过 ArcGIS Pro 插件和 ArcPy API 完成。没有程序接口的面板可以使用包内 UI Automation，焦点输入会短暂占用本机界面。普通网页聊天需要借助支持本机 MCP 的客户端才能连接。

## 运行示例

双击 **运行合成示例.cmd**，可以用两孔合成数据体验导入、轨迹生成和出图。示例文件与结果会放在解压目录下的 `workspace/demo-…` 中。

生成结果包括：

- `inputs/`：示例孔口、测斜、解释和化验表。
- `intake/`：检查报告和规范化后的数据。
- `geometry/drillholes.gdb`：轨迹、区间几何和观测表。
- `atlas/`：单页 PDF/PNG、图册和可编辑的 Pro 工程。
- `recipe.json`：本次使用的处理参数。

示例数据用于演示流程，不代表真实测量或地质资料。生成工程后，请在 Pro 中检查场景视图和图件。

## 使用自己的钻孔数据

将需要处理的数据复制到 `workspace/`，向 Agent 提供孔口、测斜及所需区间表。支持 CSV 和多表 XLSX，也支持中文列名和自定义字段映射。

开始前说明字段对应关系、投影坐标系、米制单位、方位和倾角约定。本版本的轨迹计算使用向下为负的倾角；北向或垂向约定不明确时先确认。数据检查完成后再生成成果，并为输出选择新目录。

程序以当前 Windows 用户的权限运行。使用真实资料时，请保留 Agent 的工具确认，并核对工程、输入和输出路径。

## 三维地质模型与剖面

双击 **运行地质示例.cmd**，可以跑一遍导入、轨迹、岩性接触点、断层与不整合建模、地形裁切、三维实体和剖面图册。示例使用两孔合成资料，生成的 `atlas/section_atlas.aprx` 包含三维场景和两张可编辑剖面，`atlas/section_atlas.pdf` 是图册。

模型沿用 [LoopStructural](https://github.com/Loop3D/LoopStructural) 的隐式场、断层恢复和地层切割实现。可以提供多套地层、褶皱接触点与方向观测、断层位移和不整合关系。地层按从老到新排列；断层按从新到老排列，受哪些断层影响要逐项指定。旧版单套地层 JSON 仍可使用。

开始建模前，需要明确投影坐标系、米制坐标、垂向基准、建模范围、网格、各套地层的标量单位及分类区间。钻孔岩性表可以按给定的上下岩性对应关系提取接触点；资料缺口和未配置的对应关系会列入问题清单。多套地层使用接触点文件时，还须指定这些接触点属于哪套地层。

可选地形输入为与模型坐标系、垂向基准一致的单波段 TIFF。程序按体素中心裁切，排除高于地形和地形缺值的格子。可选三维实体使用 [scikit-image marching cubes](https://scikit-image.org/docs/stable/api/skimage.measure.html#skimage.measure.marching_cubes)，输出 OBJ，并通过 ArcGIS 原生工具转为 multipatch；这一步需要 3D Analyst。体积表按分类体素计数计算，单位为立方米。网格和网格表面都有离散误差，结果不会换算成储量。

Agent 可通过 `describe_capability` 查询 `worker.geology_model` 的输入格式。`validationPoints` 是不参与拟合的检查点，可以指定每点允许的标量误差；不合格时会在写出模型前停止。默认平滑可能压平褶皱，应结合留出观测调整，而不是只看模型是否平滑。

通过 `worker.section` 可投影钻孔轨迹，通过 `worker.model_section` 可切出体素剖面，`worker.section_book` 可复用已有布局批量出图。剖面使用沿线距离和原始高程作为局部坐标，标量值保留所属地层及单位。体素剖面按最近网格采样，目前使用直线测线。

程序不会补造观测、断层关系或垂向基准。观测范围之外可能外推，资料稀疏处也可能得到多种合理模型；实际地质解释仍须结合原始资料检查。

## 新增的通用工作流

0.9.1 包含原生工程对象、行业与地学配方、数据库查询图层、PostGIS 空间 SQL 和 PRB 核心交换。当前 126 项代表性检查中有 106 项通过；企业服务、移动端、专业资源和其他机器的缺口逐项列在 `docs/coverage-current.json`。安装目录中的 `examples/local-workflows/README.md` 列出生产脚本、独立读取器、输入约定和资料来源。

原生插件与窗口客户端沿用 0.9.0：窗口交互使用物理像素和 WGC 截图。数据库连接文件、密码、业务数据、专业模型和日志均不随包分发。PRB 自带合成控制样例，字段映射版本和校验范围在配方说明中列明。

无人机示例从已测控制像素到原生 DSM，形变示例包含 MintPy 时序导入和已解缠相位的原生 LOS 换算。它们需要另备相应公开输入及可用扩展，不能只凭安装软件包就得到数据或许可。S-100/S-101 配方用于开发测试，标准检查和生产海图范围仍按当前清单执行。

中文 EMD/DLPK 路径会按哈希暂存到当前用户的 ASCII 模型缓存，结束后清理；原模型保持不变。深度学习环境与大型模型不随本包分发。0.9.0 完整性检查还会核对模型适配模块及 helper 声明的全部运行 DLL，避免安装后才发现截图依赖缺失。

连接服务异常退出后可以重新启动，旧的进程记录损坏也不会阻止连接。未收齐结果的在途作业会标为 `outcome_unknown`；先查询原作业和实际输出，再决定是否重跑。

0.6.0 增加原生 GP 在途进度、真实历史项关联、类型参数、Arcade 和异值事务批改；后台还提供字段与属性规则副本、拓扑质检、分块栅格统计，以及可编辑 ModelBuilder 模型。调用顺序和输入范围见同目录的 `AGENT_GUIDE.md`。

0.7.1 补齐工作流掩膜和对齐栅格的输入校验：排队期间数据发生变化时，执行前拒绝并要求重新准备。同时修复部分已安装GP工具缺少ArcPy顶层函数别名时的调用；执行异常后不会换入口重放。原生插件和 UIA 客户端沿用 0.7.0。

0.7.0 增加原生几何编辑、捕捉读写、新建地图与布局、元素编辑和地图 CIM；后台 GP 配方支持分支、多输入和栅格。UI Automation 改为独立客户端，原生 GP 面板的参数提交和完成历史分开核对。表格、数据库关系、栅格代数、时序栅格及两页地图系列示例位于 `examples/skilled-user/`。

工具目录会按本机 Pro 与工具箱签名恢复缓存。首次使用或签名改变后，让 Agent 重新执行一次 `worker.catalog`。新增接口需要 0.7.0 插件；兼容握手保留为 0.4.2，实际构建版本看诊断中的 `connectorBuild`。

从旧版升级时，请解压到新目录并保留旧目录中的资料。保存、关闭 Pro 后，在 Add-In Manager 检查旧插件并更换；Agent 中只切换这一个 MCP 连接。安装器遇到不同同名项会保留它并报告冲突。

## 扩展与工具箱

`worker.catalog` 列出本机 ArcPy 工具，`worker.describe` 读取所选工具的真实参数，`worker.gp` 可在后台创建数据、查询标量或修改明确的工作副本。处理当前地图中的选择集时，使用带图层标识的 `run_gp_generic`，避免把整个数据集当作选择集。

`worker.command_catalog` 可检索本机 Pro 和默认用户插件目录中的 DAML 命令。`invoke_command` 在指定 Pro 实例中检查命令能否执行后调用。打开一个向导或面板还不代表业务处理完成，需要继续核对实际结果。普通日常操作走 API；只有缺少程序接口的交互步骤才可能需要 Agent 的界面操作能力。

`worker.extensions` 可检查扩展许可状态。许可显示可用只说明查询结果，工具还取决于组件、版本和数据。例如 Data Interoperability 需要单独安装；本包不包含该组件、Arc Hydro 或 Seequent Target，也不提供这些产品的许可。

对自定义 `.pyt`、`.tbx` 或 `.atbx` 工具箱，可以将已审查的副本放在本包工作目录，再让 Agent 通过 `worker.toolbox_catalog` 发现参数、通过 `worker.toolbox_run` 调用。工具箱和引用的脚本以当前 Windows 用户的权限运行，导入 Python 工具箱也可能执行代码；只使用可信来源，并把输入副本及新输出放在工作目录。

对于没有专用封装的 ArcPy 流程，可以使用 `worker.script` 运行审查过的本地 Python。它与工具箱一样使用当前用户权限，不是安全沙箱，也不会连接 GUI 中的 `CURRENT` 工程。工具目录与通用调用入口覆盖面较广，仍需逐次检查具体数据、许可和输出；本包没有逐项验收 ArcGIS 的全部工具和所有第三方扩展。

## 诊断

双击 **诊断.cmd**，根据提示处理：

| 结果 | 含义和处理方式 |
| --- | --- |
| `CONNECTED` | 已发现兼容的 Pro 插件，可以读取工程。 |
| `ENVIRONMENT_READY_OPEN_PRO` | 环境可用；打开 Pro 并等待工程加载后再诊断。 |
| `PRO_NOT_READY` | 检查 Pro 路径、版本、ArcPy 和许可；自定义路径可按下文指定。 |
| `PRO_RUNNING` | 首次安装插件前，保存工程并关闭 Pro。 |
| `ADDIN_CONFLICT` / `MCP_NAME_CONFLICT` | 已有不同配置；先在 Pro 或 Agent 中检查需要保留的安装。 |
| `UIA_HELPER_UNAVAILABLE` | 检查 x64 .NET 10 Desktop Runtime 和完整解压的 UIA 客户端；无需重装共享 Python 环境。 |
| `PACKAGE_INTEGRITY_FAILED` | 文件缺失或校验不一致；从原 ZIP 重新解压。 |

单位的 Pro 插件加载策略、ArcGIS Pro 及扩展工具许可仍然适用。遇到签名或加载限制时，请联系相应管理员。

### 指定 Pro 路径

如果自动检测没有找到自定义安装，在解压目录打开 PowerShell，首次安装时运行：

```powershell
.\runtime\node.exe .\app\manager.mjs install --pro-root "D:\Applications\ArcGIS\Pro"
```

使用同一 Pro 安装的克隆 Python 环境时，还可以附加 `--python "完整的python.exe路径"`。已有安装绑定了其他路径，或 Pro/Python 升级后出现环境变更提示时，请保留旧作业，从原 ZIP 解压到新目录并重新安装。

## 更换目录与卸载

需要更换位置时，先等待当前作业结束，再从原 ZIP 解压到新目录并重新安装。保留旧目录中的作业和资料，确认新连接后再自行处理。

卸载前保存工程并关闭 Pro，在 Pro 的 Add-In Manager 中删除本插件；确认 Agent 中的 MCP 条目属于本安装后，再通过该 Agent 移除连接。

安装后生成的 `workspace/`、`state/` 和 `config.local.json` 属于本机资料。分享软件时请使用原始 ZIP。第三方许可和来源见 `THIRD_PARTY_NOTICES.md` 与 `licenses/`，已执行的验证范围见 `VALIDATION.md`。

## 0.8 新增接口

后台 GP 接受多值、ValueTable、FieldMappings、坐标系与几何参数，支持多个文件输出。查询标量时选 `query`，修改已有副本时选 `in_place`，并列出待修改的工作副本。参数排列以 `worker.describe` 返回的 `callIndex` 为准，派生输出不占调用参数位置。

ModelBuilder 已补齐分支 Merge、CollectValues、有限循环、真假条件、预条件和子模型。模型创建后仍须执行并读取实际结果，零次循环返回的模板路径可能并不存在。原生草图提供点、多点、线、面四种类型。曲折钻孔剖面使用 `baseline` 折点序列，保留原始 XYZ/M 和累计里程。

`examples/local-workflows/` 保存本轮单机业务配方。它们只接受新的任务目录，生成合成资料；核对说明后，可由 Agent 通过 `worker.script` 执行，再运行对应独立读回脚本。网络模板名以本机实际名称为准，中文安装中的默认模板可以叫“基础”。

标准控件用 UI Automation 操作。自绘区域可通过 `ui_capture` 查看指定 Pro 窗口，再使用 `ui_window_action` 进行受检查的输入。该操作需要短暂使用前台；多数数据处理、建模和出图仍走 SDK/ArcPy。焦点、窗口位置、DPI 或工程发生变化后，应重新读取窗口。
