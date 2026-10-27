# 构建与测试

## JavaScript 与单元测试

安装 Node.js 24 和 npm，在仓库根目录运行 `npm ci`、`npm run test:unit`。单元测试使用合成状态和受控文件夹，不需要打开 Pro。依赖版本与完整性固定在 package-lock.json。

`npm test` 包含 23 项 Node 检查，其中 `tests/mcp-business.test.mjs` 需要根目录的本机 `config.local.json` 和可启动的本地服务。配置使用本机绝对路径，永远不要提交：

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

输出含 manifest.json 和三个安装/诊断/示例入口。应从这个软件目录创建 ZIP；普通源码 ZIP 不能替代离线安装包。修改依赖或运行资源时，要重新核对其版本、许可和真实行为，不能沿用旧清单冒充新验收。

## 重建 Pro 原生插件

当前 Release 的 native 0.4.2 已有真实 Pro 验收。需要修改 C# 时，自备 .NET 10 SDK 和合法 Pro 3.7 安装：

```powershell
dotnet build vendor/arcgis-pro-mcp/addin/Connector.csproj -c Release -p:ProRoot="C:/Program Files/ArcGIS/Pro"
```

csproj 不复制 Esri 引用程序集。安装包只包含自己的 ProConnector.dll 和 Config.daml；以这两个文件组成 ZIP 后使用 `.esriAddinX` 扩展名，并按 ArcGIS 官方 Add-In Manager 流程安装。不要打包 Esri DLL、调试 PDB、SDK、许可证或宿主配置。新的插件二进制需另行在匹配的 Pro 中验收，不能借用旧版验收结果。

## 业务和图件核对

Release 中运行合成示例，或者为 `scripts/run-drillhole-workflow.mjs` 提供自己的配方。先核对单位、CRS、测斜覆盖、北向和垂向，再在新目录生成成果。恢复必须查询原 operationKey/job，不重放结果未知的写操作。

`scripts/check-share-business.py` 独立读回合成几何、观测和 XLSX；`scripts/check-share-pdf.py` 需要 pypdf 与 pypdfium2，用于独立 PDF 核验和渲染。这些是开发验证依赖，不会自动安装到 Pro 的共享 Python 环境。
