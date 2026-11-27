# ArcGIS Pro Agent Phase 4

本轮在 `feat/v1-p1-0-transactional-hardening` 上交付空间蜕变测试、同场基准、诊断时间线及多宿主配置入口。`package.json` 继续使用 `0.9.1` 作为包和 MCP 服务版本；评测用 Git 标签 `v0.9.1` 的提交作为历史对照。候选版本以基准报告中的工作树和提交为准。

| 工作包 | 入口 | 验收面 |
| --- | --- | --- |
| P4-1 | [MR1–MR6](../tests/metamorphic-spatial.test.mjs)、[ArcGIS-Agent-Bench](../scripts/bench/arcgis_agent_bench.mjs) | 免许可空间算子测试、固定的原生 FileGDB 任务、独立 ArcPy 复读、100 条双语检索、CaMeL、CartoCritic 及 30 种子 DST。原始计数、时间与样本范围见 [BENCHMARK.md](BENCHMARK.md)。 |
| P4-2 | [telemetry.mjs](../src/core/telemetry.mjs)、[Engine](../src/engine.mjs)、[伴随进程](../src/daemon.mjs)、[MCP](../src/mcp.mjs) | 同一 W3C 追踪贯通 stdio 或 HTTP、命名管道、持久作业、事务日志、监督器与原生调用边界。回归核对父子 Span、根因、作业隔离、脱敏和阻断写入。 |
| P4-4 | [setup-hosts.mjs](../scripts/setup-hosts.mjs)、[http_gateway.mjs](../src/http_gateway.mjs) | 七种宿主配置的真实 CLI dry-run。SDK 客户端测试 2026 与 2025 Streamable HTTP、鉴权、Origin 与 Host 校验、请求限额及监听停止。 |

## 时间线与诊断包

伴随进程将作业的父 `traceparent` 与入队记录一起写入 `jobs.sqlite`。执行器从该记录恢复上下文，因此晚于原 MCP 响应的后台工作仍能接回原追踪。MCP、伴随进程和网关将已完成的 Span 写入状态目录下的 `telemetry.sqlite`，最多保留 4,096 条。时间戳使用 Unix 纳秒字符串，耗时来自单调时钟。支持状态、根因 ID 和资源键，文件和数据资源用稳定散列表示。原生 Add-in 命名管道、UIA、Warm/Isolated ArcPy 记录调用边界，CaMeL 另记录类型化代理请求。参见 [W3C Trace Context](https://www.w3.org/TR/trace-context/) 和 [OpenTelemetry OTLP](https://opentelemetry.io/docs/specs/otlp/)。

在 stdio 宿主的服务器环境中设置 `ARCGIS_PRO_AGENT_TELEMETRY_MCP=1`，启用 `arcgis://telemetry/recent` 和 `export_diagnostics_bundle`。宿主生成器和受管网关已启用这两个入口。资源返回最近 60 条 Span 的 OTLP/JSON。导出工具接收 `{ "jobId": "<实际作业 UUID>" }`，生成 `stateDir/diagnostics/` 下的唯一 JSON 文件，响应带文件名、事件数和 Span 数。程序入口 `exportDiagnosticsBundle({ stateDir, jobId, outputPath })` 允许指定新文件路径。

导出先按作业从 SQLite 读取状态、操作摘要、控制、资源锁以及最近 1,000 条事件，再沿父子关系收集对应 Span。操作参数、原始日志、完整业务输出和宿主环境变量不进入诊断包。凭据字段、凭据形态及用户路径经过递归清洗，最终 JSON 再扫描残余凭据形态和高熵字符串。`DIAGNOSTICS_REDACTION_BLOCKED` 表示已阻断导出。已提交的 GIS 作业结果独立于追踪 I/O。

## 生成宿主配置

```powershell
node scripts/setup-hosts.mjs --host codex --dry-run --state-dir 'D:\ArcGIS Agent\state' --workspace-root 'D:\GIS Projects\demo'
```

省略 `--host` 可在 stdout 查看七份带标题的片段。加 `--host <name> --output <new-file>` 可把单一片段写到指定的新文件，`--dry-run` 时只打印。配置使用当前绝对 Node 路径和仓库 MCP 入口，数据工作区及状态目录经环境变量传递。把片段合并到所选宿主现有配置即可。

| `--host` | 配置位置或结构 |
| --- | --- |
| `antigravity` | Customizations 中的 Open MCP Config，JSON `mcpServers`。 [Google 文档](https://codelabs.developers.google.com/spec-driven-adk-agent-development) |
| `claude-desktop` | 本地 MCP 配置 `claude_desktop_config.json` 的 `mcpServers`。 [MCP SDK 文档](https://py.sdk.modelcontextprotocol.io/get-started/real-host/) |
| `claude-code` | 项目 `.mcp.json` 的 `mcpServers`。 [Claude Code 文档](https://code.claude.com/docs/en/mcp) |
| `codex` | `config.toml` 的 `[mcp_servers.arcgis-pro-agent]` 与 `.env` 表。 [Codex 文档](https://developers.openai.com/codex/mcp) |
| `cursor` | `.cursor/mcp.json` 的 `mcpServers`。 [Cursor 文档](https://cursor.com/docs/mcp) |
| `vscode-copilot` | `.vscode/mcp.json` 的 `servers`，连接类型 `stdio`。 [VS Code 文档](https://code.visualstudio.com/docs/agents/reference/mcp-configuration) |
| `windsurf` | `~/.codeium/windsurf/mcp_config.json` 的 `mcpServers`。 [Microsoft Agent Package Manager 配置表](https://microsoft.github.io/apm/guides/mcp-servers/) |

## 受管 Streamable HTTP

先启动同一状态目录的伴随进程 `node src/daemon.mjs`。由部署进程通过 `ARCGIS_PRO_AGENT_HTTP_TOKEN` 注入已配置的 Bearer 凭据，然后运行网关。

```powershell
node src/http_gateway.mjs --port 8787
```

MCP 客户端连接 `http://127.0.0.1:8787/mcp` 并在请求中发送 `Authorization: Bearer <credential>`。默认仅绑定 `127.0.0.1`。浏览器请求需用 `--allow-origin` 声明完整 Origin，原生客户端可以省略 Origin。拒绝未被允许的 Host 或 Origin、无效凭据以及超过 1 MiB 的正文。前置代理可以在回环地址转发并承担 TLS 与令牌签发。非回环部署需要显式的 `--allow-non-loopback` 和 `--allow-host`。网关使用 MCP SDK 的 stateless HTTP handler 与预配置 Bearer 比对。OAuth 授权服务器、令牌签发和登录属于部署方。网关停机关闭 SDK 流与监听端口，由原有启动者管理伴随进程。 [MCP Streamable HTTP 规范](https://modelcontextprotocol.io/specification/2026-07-28/basic/transports)

## 外部验收

1. **已完成（本机 Pro 3.7）**：便携 `.NET 10.0.404` / `.NET 8.0.428` SDK 编译与 `.esriAddinX` 打包（0 警告 0 错误）、`UiaHelper` 双目标编译与 `--probe`、真实 ArcGIS Pro 3.7 GUI 百图层工程、4-Lane 零阻塞并发、`Agent Companion` WPF DockPane 暂停/接管/同字段冲突与 7 元素出版级出图三轮只读像素闭环验收（详表见 [BENCHMARK.md](BENCHMARK.md)）。
2. **待外部环境补齐**：在第二台独立物理机完成冷装与业务产物复读以关闭 A032；在安装了 ArcGIS Pro 3.3–3.6（`.NET 8` 引用程序集）的环境验证 `ProTarget=net8` 原生加载；与开源竞品（Knight60 / muend）及人类专家做同场带 LLM Token 对照。

Warm Pool 的恢复后首个请求采用 [BENCHMARK.md](BENCHMARK.md) 所载的原始门槛结果。
