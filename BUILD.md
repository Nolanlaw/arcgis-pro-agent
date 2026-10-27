# 构建与测试

## JavaScript 与单元测试

安装 Node.js 24 和 npm，在仓库根目录运行 `npm ci`、`npm run test:unit`。单元测试使用合成状态和受控文件夹，不需要打开 Pro。依赖版本与完整性固定在 package-lock.json。

`npm test` 包含作业恢复、上下文、输入漂移、工具参数和分享包检查；具体数量以本次测试回执为准。`tests/mcp-business.test.mjs` 需要根目录的本机 `config.local.json` 和可启动的本地服务。配置使用本机绝对路径，永远不要提交：

```json
{
  "node": "C:/Program Files/nodejs/node.exe",
  "proPython": "C:/Program Files/ArcGIS/Pro/bin/Python/envs/arcgispro-py3/python.exe"
}
```

MCP 集成检查在本仓库自己的目录下查询一个不存在的稳定作业键，不会修改真实 Pro 工程。测试后只关闭属于本仓库的空闲 companion。

## 重建离线软件目录

原始 Release 提供已核验的 Windows Node 运行时、Python XLSX 依赖、许可证和 native 0.4.2 插件。将原始 Release ZIP 解压到一个新的资产目录，再运行：

```powershell
node scripts/build-share.mjs --assets "C:/GIS/ArcGISProAgent-build-assets"
```

脚本先核对资产清单和哈希，再复用固定版本运行资源，使用当前源码和已安装的 esbuild 重建 `work/distribution/package/`。不会读取发布者的私有构建元数据、安装 ArcGIS、改变共享 Python 环境或修改系统 Node。

输出含 manifest.json 和安装、诊断、钻孔示例、地质示例四个入口。应从这个软件目录创建 ZIP；普通源码 ZIP 不能替代离线安装包。修改依赖或运行资源时，要重新核对其版本、许可和真实行为，不能沿用旧清单冒充新验收。

三维地质功能还需要固定为 LoopStructural 1.9.0 的依赖目录 `python_libs/`。源码目录没有这些依赖时，使用完整的 0.5.0 Release 作为 `--assets`，构建器会复用其中的依赖树。它保留发行包的 `.dist-info`、许可证和局部补丁，不安装到 Pro 的共享环境。`patches/manifest.json` 记录上游与本地修改文件的哈希，构建时会再次核对。

Python 行为检查使用 Pro 3.7 的 Python，运行 `python -m unittest discover -s tests -p "test_*.py"`。源码未准备依赖树时，可仅为这个子进程设置 `PYTHONPATH` 指向解压资产目录中的 `python_libs`。实际验收还应运行地质示例，独立核对 NetCDF 维序/分类、断层位移、方向和垂向基准、剖面坐标、multipatch 闭合与体积、图册页和 Pro 渲染；单元测试与求解器收敛不能代替这些检查。

## 重建 Pro 原生插件

当前 Release 的 native 0.4.2 已有真实 Pro 验收。需要修改 C# 时，自备 .NET 10 SDK 和合法 Pro 3.7 安装：

```powershell
dotnet build vendor/arcgis-pro-mcp/addin/Connector.csproj -c Release -p:ProRoot="C:/Program Files/ArcGIS/Pro"
```

csproj 不复制 Esri 引用程序集。安装包只包含自己的 ProConnector.dll 和 Config.daml；以这两个文件组成 ZIP 后使用 `.esriAddinX` 扩展名，并按 ArcGIS 官方 Add-In Manager 流程安装。不要打包 Esri DLL、调试 PDB、SDK、许可证或宿主配置。新的插件二进制需另行在匹配的 Pro 中验收，不能借用旧版验收结果。

## 业务和图件核对

Release 中运行合成示例，或者为 `scripts/run-drillhole-workflow.mjs` 提供自己的配方。先核对单位、CRS、测斜覆盖、北向和垂向，再在新目录生成成果。恢复必须查询原 operationKey/job，不重放结果未知的写操作。

`scripts/check-share-business.py` 独立读回合成几何、观测和 XLSX；`scripts/check-share-pdf.py` 需要 pypdf 与 pypdfium2，用于独立 PDF 核验和渲染。这些是开发验证依赖，不会自动安装到 Pro 的共享 Python 环境。

地质示例生成后，运行 `python tests/verify_geology_business.py <示例输出目录>` 独立检查解析几何、体素、闭合实体和工程，再用带 pypdf 的独立 Python 运行 `python tests/verify_section_pdfs.py <示例输出目录/atlas>` 检查 PDF。验收器会为测试用 multipatch 写入闭合性和体积检查字段，只对合成示例运行。

## 导出源码与审计安装包

`node scripts/export-source.mjs <新的输出目录> [本机私有标记…]` 按软件文件清单导出源码。它拒绝覆盖已有目录，排除依赖、配置、业务资料、作业状态和本机验收日志，并在原工作目录中保存文件哈希回执。发布前仍应核对导出结果与 Git diff。

`python scripts/audit-share-package.py <发布ZIP> <解压目录> [本机私有标记…]` 核对精确清单、ZIP CRC、文件哈希、内嵌插件和私有路径标记。Python 依赖库自带的 CSV 示例会随许可保留，它们不是用户业务数据。检查项通过不代表已在其他 Windows 或所有 ArcGIS 扩展上运行过。
