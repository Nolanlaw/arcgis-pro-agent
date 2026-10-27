# ArcGIS Pro Agent

通过支持本地 MCP 的 Agent 操作 ArcGIS Pro 当前工程，并完成钻孔导入校验、测斜轨迹生成和模板出图。

本仓库是私有的软件源码仓库。具有仓库读取权限的用户可以下载 Release；仓库不包含真实 GIS 数据、个人配置、账号或本机验收日志。

## 安装使用

从 [v0.3.1 Release](https://github.com/Nolanlaw/arcgis-pro-agent/releases/tag/v0.3.1) 下载 `ArcGIS-Pro-Agent-0.3.1-win-x64.zip` 和 `SHA256.txt`。

1. 准备 Windows x64、已授权的 ArcGIS Pro 3.7 和支持本地 stdio MCP 的 Agent。本发布实际验证了 Codex。
2. 完整解压到固定、可写的目录。保存并正常关闭 Pro，双击 **安装.cmd**。
3. 安装器自动检测 Pro、ArcPy 和 Codex CLI。重新打开 Pro 和 Agent，运行 **诊断.cmd**，确认 `CONNECTED`。
4. 先让 Agent 读取工程和未保存状态；需要练习时运行 **运行合成示例.cmd**。

详细说明见 [安装、诊断与使用手册](distribution/README.md)。普通网页聊天需要另外具备本机 MCP 接入能力。ArcGIS、许可、聊天模型及账号由使用者自行准备；插件遵守所在单位的加载策略。

## 实现与范围

```text
本地 Agent → stdio MCP → 持久化作业服务 → Pro 原生插件 / ArcPy
```

Pro 插件提供当前工程、地图、图层、编辑状态、视图、布局和地理处理接口；ArcPy 子进程执行数据与制图业务。日常操作通过 API 完成，不依赖鼠标键盘自动点击。写操作绑定实际实例、工程和相关上下文，并用稳定作业键处理恢复。

钻孔业务支持 CSV 和多表 XLSX、字段映射、前导零、缺测及限定值校验；显式声明米制 CRS、倾角、北向和垂向约定后生成 Z/M 轨迹与区间几何，再按命名布局元素生成 PDF/PNG、图册和可编辑工程。软件结构校验不代替测量或地质审查。

ArcPy 以当前 Windows 用户的权限运行，不提供操作系统级沙箱。保留 Agent 的工具批准机制；先确认工程、输入和输出路径，处理时使用新目录。

## 开发

Node.js 24 或更新的兼容版本及 npm 用于源码开发：

```powershell
npm ci
npm run test:unit
```

源码布局：`src/` 为服务与业务代码，`distribution/` 为安装器和合成示例，`vendor/arcgis-pro-mcp/` 为注明来源的桥和 C# 插件，`scripts/` 为工作流、核验及打包入口。完整构建和真实 MCP 测试见 [BUILD.md](BUILD.md)。

验收范围见 [VALIDATION.md](VALIDATION.md)。`npm test` 另包含需要本机配置的 MCP 集成检查；它不会在未配置时伪装成通过。

## 数据与配置

安装后生成的 `config.local.json`、`state/`、`workspace/` 和作业日志属于使用者自己的机器。再次分享应使用原始 Release ZIP。源码仓库和 Release 不包含 ArcGIS/ArcPy 安装文件、Esri 许可、真实工程或钻孔数据。

第三方来源与许可见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)、[LICENSE](LICENSE) 和 Release 内的 `licenses/`。本项目为独立集成项目，不代表 Esri 官方产品。
