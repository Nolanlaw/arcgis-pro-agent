<div align="center">

# ArcGIS Pro Agent

**面向 ArcGIS Pro 的事务级、分权沙箱、四车道并发空间智能体平台（`MCP 2026-07-28`）**

[![状态: 私有预览](https://img.shields.io/badge/状态-私有预览-slate?style=flat-square)](#许可与声明)
[![协议: All Rights Reserved](https://img.shields.io/badge/协议-All%20Rights%20Reserved-critical?style=flat-square)](LICENSE)
[![ArcGIS Pro 3.7 实测通过](https://img.shields.io/badge/ArcGIS%20Pro-3.7%20实测通过-0079C1?style=flat-square)](docs/BENCHMARK.md)
[![MCP 2026-07-28](https://img.shields.io/badge/MCP-2026--07--28-6E56CF?style=flat-square)](docs/SOTA-ARCHITECTURE.md)
[![测试: 223 Node + 87 Python](https://img.shields.io/badge/测试-223%20Node%20%2B%2087%20Python-2EA043?style=flat-square)](docs/BENCHMARK.md)

[English](README.md) | **简体中文**

[核心差异](#-为何不同于普通-arcgis-mcp-封装) · [真机实测](#-同机实测基准arcgis-pro-37) · [系统架构](#-系统架构) · [快速上手](#-快速上手7-大宿主一键适配) · [能力矩阵](#-全领域能力矩阵) · [文档导航](#-文档索引)

</div>

> **私有仓库声明：** 本仓库目前处于私有状态、**暂不公开分发**。所有原创代码保留全部版权（[LICENSE](LICENSE)）；仓库内复用的开源组件继续遵循各自原始许可与归属声明（[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)）。

---

## 项目简介

**ArcGIS Pro Agent** 将 ArcGIS Pro 封装为面向现代 AI 智能体（Antigravity、Claude Code、Claude Desktop、Codex、Cursor、VS Code Copilot、Windsurf）的**生产级、可验证、可恢复空间操作底座**。

与常见的“裸 `exec()` 调 ArcPy”或“单锁串行插件”不同，本系统围绕**可靠性、并发性能、安全隔离与人机协同**做了全栈重构：
- **SQLite WAL 单事务作业编排 + 持久化隔离锁**：崩溃/超时产生 `outcome_unknown` 时跨重启硬锁冲突资源，未对账前禁止任何新写入盲目覆写；
- **C# 四车道原生插件（`v2.0.0`）**：无锁控制车道、14 个 Pro SDK 公开事件驱动的快照快读车道、释放桥锁的异步 `GPThread` 车道、原子串行写车道物理隔离；
- **ArcGIS Pro 内原生 WPF `Agent Companion` DockPane**：实时展示活跃任务与计划摘要，支持人工一键暂停接管与同字段 `CIM_CONFLICT` 冲突拦截上屏；
- **真·CaMeL 分权 CodeAct 沙箱**：独立无 ArcPy/无 Socket/无凭据的受限计算进程 + Windows Job Object + 显式/隐式控制流污点拦截；
- **Warm ArcPy 暖进程池**、**2,028 个 GP 工具双语 FTS5 检索**、**零误报 CartoCritic 审图器**、**真机可编辑多值 `.atbx` 与零落盘 RFT 融合**、**Portal/Branch Versioning**、**DuckDB/GeoParquet 协处理器**与 **OpenTelemetry 脱敏黑匣子**。

---

## 为何不同于普通 ArcGIS MCP 封装

| 真实 GIS 智能体高频血坑 | 普通裸封装 ArcPy / Add-in MCP | ArcGIS Pro Agent |
| :--- | :--- | :--- |
| **长 GP 导致全链路队头阻塞** | 全局单锁，跑一个地理处理时查图层/取消全卡死 | **四车道 C# Add-in**：Lane C/R 绕过 `GPThread`；3 s 真机 GP 期间 5/5 并发读在 **4–175 ms** 返回 |
| **百图层工程卡顿与频繁误报过期** | 每次全量吐出 100 层 CIM JSON，改无关层就报错 | **14 个 Pro SDK 公开事件驱动无锁快照与资源级 ETag**：**293.85 ms → 3.39 ms（-98.85%）**，改无关层 0 误报 |
| **崩溃或超时重放写坏地理数据库** | 超时后换个请求继续写，静默覆盖半成品 | **SQLite 单事务 + 持久化 Quarantine 隔离锁**，需经 `reconcile_outcome` 对账后方释放 |
| **属性文本间接提示注入越权** | 裸跑 `execute_arcpy_code`，自带全部系统/网络/数据库权限 | **CaMeL 双进程分权沙箱 + 污点追踪**：拦截 **18/18** 攻击形态、**0/3** 误拒正常任务 |
| **GP 工具幻觉与 `000464` 死循环** | 直接灌入上百工具、位置参数错位、报错后反复死试 | **双语 FTS5 混合检索（98/100 Top-5）** + 命名 GP 参数编译 + `diagnose_locks` + 根因熔断器 |
| **图件空白/压盖却返回“成功”** | 仅看退出码 `0`，忽略比例尺错乱、图例溢出与字体缺失 | **CartoCritic 盲测 0/20 误报、0/20 漏检** + 嵌入字体 GeoPDF 与独立像素验收闭环 |
| **Agent 覆盖人类刚刚在 Pro 里的手改** | 整树 `set_cim` 暴力覆写当前图层定义 | **原生 WPF DockPane 暂停门禁（`HUMAN_PAUSED_IN_DOCKPANE`）** + RFC 6902 字段级原子 `patch_cim`（同字段报 `CIM_CONFLICT`） |

---

## 同机实测基准（ArcGIS Pro 3.7）

以下全部数据均在**同一台 Windows x64 主机 + 已授权 ArcGIS Pro 3.7（ArcInfo）**下同场实测，基线固定为 `v0.9.1`（`5925442`）。完整口径、原始 JSON 回执与复现命令见 [docs/BENCHMARK.md](docs/BENCHMARK.md)。

| 评测维度 | `v0.9.1` 基线 | 当前交付（`v2` 分支） | 实测收益与证据 |
| :--- | ---: | ---: | :--- |
| **Warm ArcPy 暖池（10 联工具）** | 325.65 s | **20.86 s** | 总耗时 **-93.59%**（稳态 P50 `479 ms`，0 孤儿进程） |
| **10 步空间工作流（端到端）** | 30 轮 · 200.89 s · 69.3 KB 响应 | **1 轮 · 7.23 s · 13.0 KB 响应** | 端到端 **27.8× 提速**，响应体 **-81.2%**，独立 ArcPy 读回面积与计数完全一致 |
| **单次只读 `GetCount` / 短写** | 3 轮 · 54.99 s / 12.66 s | **1 轮 · 0.56 s / 0.97 s** | Tier 0 `read_capability` 与 Tier 1 `execute_operation(waitMs)` |
| **百图层真机 Pro GUI 上下文** | 293.85 ms（88.2 KB 完整 CIM） | **3.39 ms 中位数**（P95 9.52 ms） | 耗时 **-98.85%**；Lane C `get_world_snapshot` 中位数 `13.22 ms` |
| **真机 Pro 4-Lane 零阻塞并发** | 阻塞至 GP 结束 | **5/5 并发读在 GP 结束前完成** | `CreateFishnet`（6,400 多边形，2,998.5 ms）在途：`ping` 7.8 ms、快照 12.8 ms、`query_features` 174.8 ms |
| **100 条双语工具检索 Top-5** | 0 / 100 | **98 / 100** | 中文 34/34、英文 32/33、中英混合 32/33（2,028 个真机 GP 工具同场） |
| **安全、审图、故障注入与蜕变测试** | — | **18/18 · 0/20 FP · 41/41 · 6/6** | CaMeL 0/3 误拒；CartoCritic 0/20 漏检；30 种子 DST 0 静默损坏；MR1–MR6 全过 |
| **60,023 行 GeoParquet 预筛（DuckDB）** | — | **35.9 ms** | 列裁剪 + 包围盒剪枝，FileGDB XYZ 往返经 Pro 3.7 复读无损 |
| **真机 7 元素专题图册与像素闭环** | — | **GeoPDF 3.77 MB · `PASS_WITH_MINOR_NOTES`** | 嵌入 4 套子集字体（`SimSun`、`SegoeUI*`、`CourierNew`）+ GeoPDF 坐标 + PDF 图层；经 3 轮独立只读像素审计闭环 |

> **诚实未测边界：** 尚未在外部条件完成的条目在 [docs/BENCHMARK.md](docs/BENCHMARK.md) 中统一标记为 `NOT_MEASURED_YET`：第二台独立物理机冷装（`A032`）、Pro 3.3–3.6（`.NET 8` Esri 引用程序集）实链加载、以及与 Knight60 / muend / 人类 GIS 专家的带大模型 Token 同场对照。

---

## 系统架构

```mermaid
flowchart TB
    Hosts["7 大 MCP 宿主（Antigravity / Claude / Codex / Cursor / VS Code / Windsurf）"]
    Dock["ArcGIS Pro 原生 WPF Agent Companion DockPane"]

    subgraph MCP["协议与全链路可观测层（MCP 2026-07-28）"]
        GW["Stdio MCP & 企业受管 Streamable HTTP 网关"]
        OTel["W3C Trace Context + OTel SQLite + 脱敏故障诊断包"]
    end

    subgraph Kernel["GeoOS 微内核（Node 24 + SQLite WAL）"]
        Reg["CapabilityRegistry + 双语 FTS5 检索 + 命名 GP 参数编译器"]
        Tx["单事务 JournalStore + 持久化 Quarantine 隔离锁 + Saga 原子恢复"]
        Guard["外部挂载 ACL + 3 级诚实证据 + 空间 EXPLAIN + 根因熔断器"]
        QA["CartoCritic（CVD/OKLab/WCAG）+ 语义 CIM 差分 + 工程 Drift 检测"]
    end

    subgraph Backends["隔离执行后端群"]
        Addin["C# Pro Add-in v2（4-Lane C/R/G/E + 14 个 SDK 事件 + patch_cim）"]
        Pool["Warm ArcPy 暖进程池（Win32 Job Object + 任务级临时库隔离）"]
        CaMeL["CaMeL CodeAct 沙箱（无 ArcPy/无外网计算进程 + 污点代理）"]
        Cloud["Portal / Branch Versioning + DuckDB / GeoParquet 协处理器"]
        UIA["独立 UIA / WGC 桌面兜底（.NET 10 / .NET 8 双目标）"]
    end

    Hosts <--> GW
    GW <--> Kernel
    Kernel <--> OTel
    Kernel <--> Backends
    Dock <--> Addin
```

---

## 快速上手（一条命令自动装机 / 完整离线包）

### 方式 A — 克隆源码让 Agent 一条命令全自动装完（推荐开发者）
在 Windows x64 + 已授权 ArcGIS Pro 3.7 + Node.js `>= 24` 环境下，执行以下**一条命令**（或直接让你的 Agent 按此运行）：

```powershell
npm ci
node scripts/install-from-source.mjs --host codex
```

`--host` 支持：`all` | `antigravity` | `claude-code` | `claude-desktop` | `codex` | `cursor` | `vscode-copilot` | `windsurf`。

`install-from-source.mjs` 全自动完成以下 5 步（可先加 `--dry-run` 预览）：
1. 自动探测 ArcGIS Pro 3.7 与有效 ArcPy 许可，自动生成 `config.local.json`；
2. 自动查找 `.NET 10 SDK`（若本机未装，自动用微软官方脚本**免管理员便携安装**至 `%LOCALAPPDATA%\dotnet-sdk-local`，零系统污染）；
3. 自动编译并校验 `LocalProConnector.esriAddinX`（`v2.0.0`，0 警告 0 错误），自动备份旧插件并安装至 Pro 3.7 插件目录；
4. 自动编译独立 UIA/WGC 兜底客户端并完成 `ArcGISAgentUIA.dll --probe` 探针验证；
5. 自动在 `state/host-configs/` 生成可直接合并的 7 大宿主 MCP 配置片段。

### 方式 B — 下载私有 Release 完整离线包（免装 Node / 免装 .NET SDK，含 3D 地质库）
适合获授权的内部协作者，开箱即得全量体验（内置私有 Node 24 LTS、预编译 `v2.0.0` Add-in、UIA 客户端及 `LoopStructural 1.9.0` 三维地质 `python_libs`）：
1. 从私有 Releases 下载 `ArcGIS-Pro-Agent-2.0.0-preview-win-x64.zip`，解压到可写目录；
2. 保存并关闭 ArcGIS Pro，双击 **`安装.cmd`**；
3. 重新打开 ArcGIS Pro 并双击 **`诊断.cmd`**（出现 `CONNECTED` 即表明 `v2.0.0` 实时桥接就绪）。

<details>
<summary>进阶：仅生成宿主配置、单独编译插件或启动企业受管 HTTP 网关</summary>

```powershell
# 仅预览全部 7 种宿主 MCP 配置片段（不改动磁盘）
node scripts/setup-hosts.mjs --dry-run

# 仅编译并校验 Pro 3.7 插件 ZIP（仅含 Config.daml 与 Install/ProConnector.dll，零 PDB/零 Esri DLL）
node scripts/build-addin.mjs --pro-root "C:/Program Files/ArcGIS/Pro" --output "work/addin-build/LocalProConnector.esriAddinX"

# 可选：启动受管 Streamable HTTP 网关（默认仅监听 127.0.0.1，强校验 Bearer / Host / Origin）
node src/daemon.mjs
$env:ARCGIS_PRO_AGENT_HTTP_TOKEN = "<your-high-entropy-token>"
node src/http_gateway.mjs --port 8787
```

</details>

### 3. 典型专业对话示例
> 「用缓存快照查看当前 100 图层工程概况，并对 `Parcels` 对应的 `.gdb` 做锁诊断，先不要修改数据。」
>
> 「用一次 `execute_gis_code` 跑完 10 步缓冲、裁剪与融合流程，独立读回几何与要素计数，并生成带嵌入字体、仅保留目标图层图例和米制比例尺的 A4 GeoPDF。」
>
> 「打开 Pro 里的 Agent Companion 面板并发布修改计划；如果我点击暂停手动调整符号，请等待我恢复后再基于字段对比安全续跑。」

---

## 全领域能力矩阵

| 能力域 | 核心覆盖 |
| :--- | :--- |
| **Pro 原生交互与人机协同** | 4-Lane（C/R/G/E）调度、14 个 SDK 事件驱动 `WorldSnapshot`、递归谓词 + `SpatialQueryFilter` + Keyset 分页、单游标批量编辑、`EditOperation.CreateChainedOperation()`、RFC 6902 `patch_cim`、`diagnose_locks`、原生 WPF `Agent Companion` DockPane |
| **出版级制图与视觉验收** | 声明式制图 DSL、7+ 布局元素工厂（地图框 `cameraExtent`、过滤图例 `layerUris`、米制比例尺、指北针、表框、动态 `<dyn>` 文本、图片）、GeoPDF/PNG/SVG/JPEG/TIFF 导出、Machado CVD / OKLab / WCAG 确定性 + 视觉 CartoCritic |
| **地理处理与安全 CodeAct** | 2,028 个真机 Pro GP 工具目录、双语 FTS5 混合检索、命名 GP 参数编译、CaMeL 双进程分权 CodeAct 沙箱、Warm ArcPy 暖池 + Win32 Job Object、空间 `EXPLAIN` 磁盘/像元包线预审 |
| **可编辑模型与栅格融合** | 真机可编辑 ModelBuilder `.atbx`（含多值 `Intersect` / `MosaicToNewRaster`，经重开 + `ImportToolbox` 实跑复读）、零落盘 `.rft.json` 栅格函数模板融合 |
| **企业协作与云原生空间计算** | 离线 Portal `.sddraft`/`.sd` 暂存（`arcpy.sharing`）、Branch Versioning 版本冲突状态机、DuckDB/GeoParquet 列裁剪与包围盒预筛、STAC 影像与 PostGIS 查询图层旗舰 Recipe |
| **地学深水区、三维与 UI 兜底** | 钻孔轨迹（Z/M）、剖面图册、LoopStructural 三维地质建模、体素、三维视线/可视域、动画、宗地结构、本地知识图谱（openCypher）、独立进程 UIA/WGC 像素兜底 |

---

## 回归测试与复现

```powershell
# 全量 Node 测试（223 项；--test-concurrency=4 可避免单机 ArcPy 许可校验并发争用）
node --test --test-concurrency=4 tests/*.test.mjs

# 全量 Python 测试（87 项，真机 Pro 3.7 原生校验）
$env:ARCGIS_REQUIRE_NATIVE = "1"
& "C:/Program Files/ArcGIS/Pro/bin/Python/envs/arcgispro-py3/python.exe" -m unittest discover -s tests -p "test_*.py"

# 复现同场基准评测（无 Pro 许可时可加 --software-only）
node scripts/bench/arcgis_agent_bench.mjs

# 复现真机 ArcGIS Pro 3.7 GUI 百图层 + DockPane + GeoPDF 全链路实测
node scripts/bench/live_pro_gui_e2e.mjs
```

---

## 文档索引

- [架构与可观测手册](docs/SOTA-ARCHITECTURE.md) — OTel 追踪、脱敏黑匣子、7 宿主生成器与 HTTP 网关
- [同场实测基准报告](docs/BENCHMARK.md) — 全量对比数据、Pro GUI 实测回执与 `NOT_MEASURED_YET` 清单
- [v2.1 SOTA 架构总规划 RFC](docs/RFC-v2.1-SOTA-Master-Plan.md) — STPA 安全分析、FMEA 与系统架构决策
- [能力与限制](CAPABILITIES.md) · [验证记录](VALIDATION.md) · [构建与打包](BUILD.md) · [Agent 使用说明](AGENT_GUIDE.md)

---

## 许可与声明

- **原创代码版权**：专有许可 — **All Rights Reserved**（[LICENSE](LICENSE)）。本仓库为私有仓库，未经书面授权不得公开分发、修改衍生或用于商业托管服务。
- **第三方开源组件归属**：详见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) 及各组件目录内的原始许可（`vendor/arcgis-pro-mcp/LICENSE`、`src/modelbuilder_reuse/LICENSE`、`vendor/wgcsharp/LICENSE`、`vendor/python-ags4-component`、`vendor/lasio-component`）。
- **独立性声明**：本项目为独立集成工程，与 Esri 官方无隶属或背书关系；使用者须自行持有合法的 ArcGIS Pro 及相关扩展模块许可。
