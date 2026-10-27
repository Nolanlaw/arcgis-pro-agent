# ArcGIS Pro Agent

通过支持 MCP 的本地 Agent，用自然语言操作 ArcGIS Pro，并完成钻孔数据检查、轨迹生成和批量出图。

本包包含 Pro 插件、连接服务和运行所需的 Node.js。安装前请先确认本机的 ArcGIS Pro 可以正常打开。

## 环境要求

- Windows 64 位。
- 已安装并授权的 ArcGIS Pro 3.7，且 ArcPy 可用。
- 支持本地 stdio MCP 的 Agent。安装器可尝试配置 Codex CLI；其他 Agent 可按下文手动接入。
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

日常操作通过 ArcGIS Pro 插件和 ArcPy API 完成，不需要模拟鼠标键盘。普通网页聊天需要借助支持本机 MCP 的客户端才能连接。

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

## 诊断

双击 **诊断.cmd**，根据提示处理：

| 结果 | 含义和处理方式 |
| --- | --- |
| `CONNECTED` | 已发现兼容的 Pro 插件，可以读取工程。 |
| `ENVIRONMENT_READY_OPEN_PRO` | 环境可用；打开 Pro 并等待工程加载后再诊断。 |
| `PRO_NOT_READY` | 检查 Pro 路径、版本、ArcPy 和许可；自定义路径可按下文指定。 |
| `PRO_RUNNING` | 首次安装插件前，保存工程并关闭 Pro。 |
| `ADDIN_CONFLICT` / `MCP_NAME_CONFLICT` | 已有不同配置；先在 Pro 或 Agent 中检查需要保留的安装。 |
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

安装后生成的 `workspace/`、`state/` 和 `config.local.json` 属于本机资料。分享软件时请使用原始 ZIP。第三方许可和来源见 `THIRD_PARTY_NOTICES.md` 与 `licenses/`。
