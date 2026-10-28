# 来源与许可

本仓库保留实际复用源码及其归属；私有可见性不改变第三方软件自身的许可。

## 桥和 Pro 插件

- 上游：[joshisman0925/arcgis-pro-mcp](https://github.com/joshisman0925/arcgis-pro-mcp)
- 固定提交：`62806cb347a379ce4efb45ea6d47e3d8382855fa`
- MIT 版权与许可全文保留在 LICENSE 和 vendor/arcgis-pro-mcp/LICENSE。
- 实际复用：Node 桥、工具定义、MCP facade、C# Named Pipe 插件与 SDK 操作。
- 本地适配：Pro 3.7/.NET 10、实例与上下文检查、取消、CIM/通用 GP、持久化作业、ArcPy 工作流、安装器、诊断和核验入口。

新增服务与业务实现以及已有本地钻孔导入/圆弧轨迹模块由本项目维护并在任务授权范围内收入私有仓库，不冒充上游原作者的新贡献。数据集授权与软件授权分别处理；本仓库没有附带真实业务数据。

## 运行依赖

JavaScript MCP SDK、Zod 和 esbuild 固定于 package-lock.json。Release 内保留实际打包依赖的许可证及版本清单。Windows Node 24.22.1 来自官方发行文件，SHA-256 为 `d702daa815eabbff763c7d3808e235cf031cf2ca70211b56847bc72f51e240e5`；Node 完整第三方声明在包内 licenses/node-LICENSE.txt。

openpyxl 3.1.5 和 et_xmlfile 2.0.0 用于 XLSX，源包及许可证随 Release 保留。验证使用的 wellpathpy 和其他研究工具未并入生产源码或离线软件。

ArcGIS Pro、ArcPy、Esri SDK/运行环境、Microsoft 运行组件和 GIS 扩展许可仍适用各自条款，由使用者自行安装和授权。插件仅含自身程序集和配置，不重新授权或分发 Esri 安装文件。

## 官方实现参考

- [Esri Add-in 管理](https://doc.esri.com/en/arcgis-pro/latest/get-started/manage-add-ins.html)
- [ArcGIS Pro SDK Advanced Topics](https://github.com/Esri/arcgis-pro-sdk/wiki/ProConcepts-Advanced-Topics)
- [ArcPy ConvertWebMapToArcGISProject](https://doc.esri.com/en/arcgis-pro/latest/arcpy/mapping/convertwebmaptoarcgisproject.html)
- [Node 24.22.1 官方文件](https://nodejs.org/dist/v24.22.1/)


## ModelBuilder graph authoring

The model graph writer and reader reuse [ArcGIS_Salah_MCP](https://github.com/Ahmed-salah-muhammed/ArcGIS_Salah_MCP), pinned to commit `87afcec25fa2671113beedd0d7b0df12beb20dd7`, under Apache-2.0. The license and upstream hashes are retained in `src/modelbuilder_reuse/LICENSE` and `UPSTREAM.json`. Local changes adapt imports to the existing worker, require exclusive creation of new archives, disable separate project registration, and assign unique process labels after a reproduced Pro 3.7 execution failure with duplicate names. Unsupported graph patterns remain explicitly rejected; a generated archive alone is not an execution test. No second MCP server or upstream host configuration is included.
