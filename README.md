# ArcGIS Pro Agent

把 ArcGIS Pro 接入支持 MCP 的本地 Agent，用自然语言查看工程、运行地理处理工具和完成钻孔工作流。

[下载安装包](https://github.com/Nolanlaw/arcgis-pro-agent/releases/latest) · [使用手册](distribution/README.md) · [构建与测试](BUILD.md)

当前版本为 **0.9.1**，适用于 Windows x64 和已授权的 ArcGIS Pro 3.7。包含窗口交互修复、钻孔与地质业务配方、影像分类、SBAS/LOS 形变、无人机 DSM 和测深 BIS。实际运行范围见 [验证记录](VALIDATION.md) 和 [126 项检查清单](docs/coverage-current.json)。

0.9.1 将数据库查询图层、PostGIS 空间 SQL 和 PRB 核心交换配方合入完整安装包，代表性验收为 **106/126**。用法见 [本机业务配方](examples/local-workflows/README.md)。原生插件与窗口客户端沿用已验收的 0.9.0 构建。

[常用扩展示例](examples/extensions/README.md)提供 Data Reviewer、LocateXT、线性参考、Publisher 和 USGS GeMS 的可复用入口，使用同一个 MCP 连接。各项实际验收范围在示例说明中列明。

## 功能

- 查看当前工程、地图、图层和未保存的修改。
- 在执行中读取 GP 阶段、消息和进度，关联 Pro 中的真实历史记录。
- 计算 Arcade 表达式，按每行不同数值进行一次事务批改。
- 对输入副本检查拓扑、添加属性约束，分块读取栅格统计。
- 生成可编辑的 ModelBuilder `.atbx` 模型，连接分支、收集值、有限循环、条件和子模型，再通过 ArcPy 执行。
- 向后台 GP 传入多值参数、ValueTable、FieldMappings、坐标系和几何，取得标量及多个输出。
- 读写点、多点、线和面草图；操作前核对当前工具和草图内容。
- 新建地图、三维场景和布局，添加地图框、文字和图例，修改地图与布局 CIM。
- 读回当前几何，执行修改、分割、重塑、合并和删除；临时捕捉设置可读回并恢复。
- 执行带分支、多输入和栅格中间结果的 GP 工作流，保留每一步结果及失败现场。
- 通过 UI Automation 操作原生面板；对没有标准控件的区域，可读取指定窗口图像并提交受检查的鼠标或键盘输入。
- 导入 CSV 或多表 XLSX 钻孔数据，检查字段、孔号、测斜和区间。
- 生成带 Z/M 的钻孔轨迹和区间几何，沿直线或曲折测线生成剖面，按布局模板批量导出 PDF、PNG 和图册。
- 根据接触点、方向观测及明确的断层和地层关系，生成多套地层、不整合与褶皱模型。
- 按地形裁切模型，导出体素、OBJ、multipatch、分类体积表，以及带刻度的剖面图册。
- 发现本机 ArcPy 工具、Pro 命令和自定义工具箱；通过后台 GP、当前工程接口或审查过的 Python 完成处理。

## 安装

需要 Windows x64、已授权的 ArcGIS Pro 3.7（包含 ArcPy）和支持本地 stdio MCP 的 Agent。当前版本已使用 Codex 验证。

1. 从 [v0.9.1](https://github.com/Nolanlaw/arcgis-pro-agent/releases/tag/v0.9.1) 下载 `ArcGIS-Pro-Agent-0.9.1-win-x64.zip`，完整解压到可写目录。当前仓库为私有仓库，需要先接受访问邀请并登录 GitHub。
2. 保存并关闭 ArcGIS Pro，双击解压目录中的 **安装.cmd**。
3. 重新打开 Pro 和 Agent，双击 **诊断.cmd**。看到 `CONNECTED` 表示已发现兼容的 Pro 插件。
4. 在 Agent 中先试着查看当前工程。

安装器会检测 Pro 和 ArcPy，并尝试为已安装的 Codex CLI 添加 MCP 连接。其他 MCP 宿主的配置方式见[使用手册](distribution/README.md)。ArcGIS Pro、许可和模型账号需要自行准备。

## 使用示例

安装完成后，可以在 Agent 中这样说：

> 列出当前工程中的地图和图层，告诉我是否有未保存的修改，先不要更改数据。

> 检查这份孔口表和测斜表，确认坐标系和单位后，生成钻孔轨迹。

> 按工程中的布局模板，为指定钻孔导出单页 PDF 和图册。

也可以双击 **运行合成示例.cmd**，用包内合成数据体验导入、轨迹生成和出图。

处理任务时的工具调用顺序见 [Agent 使用说明](AGENT_GUIDE.md)。

## 工作方式

```text
Agent → MCP 服务 → ArcGIS Pro 插件 / ArcPy
```

插件负责与当前 Pro 工程交互，ArcPy 负责数据处理和制图任务。常规数据处理和工程编辑通过 API 完成。缺少程序接口的面板可使用包内 UI Automation；需要输入焦点时会占用本机界面。

程序以当前 Windows 用户的权限运行。处理真实资料前，请核对工程、坐标系、单位和输出目录，并保留 Agent 的工具确认。

当前验收覆盖具体流程，见 [能力与限制](CAPABILITIES.md) 和 [验证记录](VALIDATION.md)。本项目未逐项验证 ArcGIS 的全部工具、所有向导和第三方插件。

## 开发

源码开发使用 Node.js 24 和 npm：

```powershell
npm ci
npm run test:unit
```

`npm test` 还包含需要本机配置的 MCP 集成测试。构建插件、运行完整测试和重新打包的步骤见 [BUILD.md](BUILD.md)；已完成的验证范围见 [VALIDATION.md](VALIDATION.md)。

## 许可与来源

许可文件见 [LICENSE](LICENSE)，第三方组件和归属见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。本项目是独立集成项目，与 Esri 官方产品无隶属关系。
