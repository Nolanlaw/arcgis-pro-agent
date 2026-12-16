# 来源与许可

除另有标注外，本项目原创代码和文档采用 [Apache License 2.0](LICENSE)。第三方组件保留各自的许可和版权声明。[水化学示例](examples/local-workflows/hydrochemistry.py)单独采用 `GPL-3.0-only`。

## 桥和 Pro 插件

- 上游：[joshisman0925/arcgis-pro-mcp](https://github.com/joshisman0925/arcgis-pro-mcp)
- 固定提交：`62806cb347a379ce4efb45ea6d47e3d8382855fa`
- MIT 版权与许可全文保留在 `vendor/arcgis-pro-mcp/LICENSE`（打包分发时保留在 `licenses/arcgis-pro-mcp-LICENSE.txt`）。
- 实际复用：Node 桥、工具定义、MCP facade、C# Named Pipe 插件与 SDK 操作。
- 本地适配：Pro 3.7/.NET 10、实例与上下文检查、取消、CIM/通用 GP、持久化作业、ArcPy 工作流、安装器、诊断和核验入口。

本项目维护新增服务、业务实现和本地钻孔导入、圆弧轨迹模块。数据集和软件分别授权。仓库未附带真实业务数据。

## 运行依赖

JavaScript MCP SDK、Zod 和 esbuild 固定于 package-lock.json。Release 内保留实际打包依赖的许可证及版本清单。Windows Node 24.22.1 来自官方发行文件，SHA-256 为 `d702daa815eabbff763c7d3808e235cf031cf2ca70211b56847bc72f51e240e5`；Node 完整第三方声明在包内 licenses/node-LICENSE.txt。

openpyxl 3.1.5 和 et_xmlfile 2.0.0 用于 XLSX，源包及许可证随 Release 保留。验证使用的 wellpathpy 和其他研究工具未并入生产源码或离线软件。

AGS4/LAS 实测钻孔工作流直接复用 python-ags4 1.2.0（LGPL-3.0）和 lasio 0.32（MIT）。完整 Python 源码、字典数据、分发元数据及原始许可保留在 `vendor/python-ags4-component` 和 `vendor/lasio-component`。它们仅从当前软件目录导入；建模采用 Pro 环境已有的 SciPy `RBFInterpolator`。矿区测试数据另按 BGS 数据集的 OGL 条款记录，软件包默认不附带测试数据或含个人路径的安装记录。

ArcGIS Pro、ArcPy、Esri SDK/运行环境、Microsoft 运行组件和 GIS 扩展许可仍适用各自条款，由使用者自行安装和授权。插件仅含自身程序集和配置，不重新授权或分发 Esri 安装文件。

## 官方实现参考

- [Esri Add-in 管理](https://doc.esri.com/en/arcgis-pro/latest/get-started/manage-add-ins.html)
- [ArcGIS Pro SDK Advanced Topics](https://github.com/Esri/arcgis-pro-sdk/wiki/ProConcepts-Advanced-Topics)
- [ArcPy ConvertWebMapToArcGISProject](https://doc.esri.com/en/arcgis-pro/latest/arcpy/mapping/convertwebmaptoarcgisproject.html)
- [Node 24.22.1 官方文件](https://nodejs.org/dist/v24.22.1/)


## ModelBuilder graph authoring

The model graph writer and reader reuse [ArcGIS_Salah_MCP](https://github.com/Ahmed-salah-muhammed/ArcGIS_Salah_MCP), pinned to commit `87afcec25fa2671113beedd0d7b0df12beb20dd7`, under Apache-2.0. The license and upstream hashes are retained in `src/modelbuilder_reuse/LICENSE` and `UPSTREAM.json`. Local changes adapt imports to the existing worker, require exclusive creation of new archives, disable separate project registration, and assign unique process labels after a reproduced Pro 3.7 execution failure with duplicate names. Unsupported graph patterns remain explicitly rejected; a generated archive alone is not an execution test. No second MCP server or upstream host configuration is included.

The 0.8 adaptation also corrects native Parameter connections, adds tested Merge/CollectValues references, scalar types, preconditions, finite iteration and bundled submodels. The original Apache-2.0 license and pinned upstream file hashes remain unchanged. Esri SDK sample toolbox graphs were consulted at commit 08a4f95ba92340ff62e2b2cd64aa8c9a4ba36938 under Apache-2.0; their binary samples and the separate Esri tutorial dataset are excluded from this distribution. Local fixtures and analytic section clipping are project-authored.


## Window capture and optional scientific workflows

Bound-window capture reuses MIT-licensed [WgcSharp](https://github.com/Giltanas/WgcSharp), pinned to 16450f1fade51ed13bcfaa2555bcb4ddd4019dd3, with the retained-first-frame adaptation for static WPF windows. Upstream and dependency licenses accompany the helper; no PrintWindow or desktop-capture fallback is included. Optional MintPy/HDF5/GDAL and Esri deep-learning environments remain external dependencies. Vendor tutorial imagery, IHO test cells, GNSS records and geologic datasets are not bundled or relicensed by this software.
