# ArcGIS-Agent-Bench

本报告由 `node scripts/bench/arcgis_agent_bench.mjs` 生成。UTC 测量窗口 `2026-11-27T06:49:34.453Z` 至 `2026-11-27T07:00:10.323Z`。机器可读结果见 [benchmark-report.json](../work/bench-p4-1/benchmark-report.json)。对照固定为 `v0.9.1`（`5925442695a9010272177f5bf3203ae5c0f8dcee`），候选使用当前工作树，基于 `7099e25d8bcffae5fc41fb528fbc2d952efb731b`。运行环境为 win32 / x64，Node v24.15.0。两组使用同一 ArcGIS Pro 3.7（ArcInfo）和 MCP 2025-11-25。

## 同场原生任务

| 任务 | MCP 往返（v0.9.1 / 当前） | 请求 JSON 字节 | 响应 JSON 字节 | 端到端秒 |
| --- | ---: | ---: | ---: | ---: |
| 独立读 `GetCount` | 3 / 1 | 603 / 290 | 6299 / 5242 | 54.99 / 0.56 |
| 短写 `CopyFeatures` | 3 / 1 | 651 / 385 | 7023 / 10188 | 12.66 / 0.97 |
| 十步空间任务 | 30 / 1 | 6403 / 1901 | 69345 / 13043 | 200.89 / 7.23 |

两组从同一合成 FileGDB 复制起步，安装目录和状态独立。流程固定，未调用语言模型。每项记一次完整执行。逐步组按 `prepare_operation → start_job → get_job` 执行，驱动从本地 SQLite 观测终态再发首次 `get_job`，因此表格记录可复现的最少协议往返，计时包含等待。当前组读走 `read_capability`，写和 CodeAct 走 `execute_operation`。字节统计覆盖 SDK transport 发送及接收的 UTF-8 JSON-RPC 对象，排除连接握手和换行。独立 ArcPy 进程重开两份结果，核对短写的坐标、九个中间/最终要素类的 EPSG:3857 和计数、最终两块多边形面积与包围盒。CodeAct 的十次 GP 调用均有成功回执，发射的计数也与真机读回一致。

## 双语 Top-5 召回

固定 100 条 [查询与标签](../tests/fixtures/bilingual-search-eval-100.json)。有任一期望 ID 进入前五即计命中。v0.9.1 的两个结果列表按能力在前、GP 工具在后拼接取前五。两组实测工具目录均为 2028 个，同一 SHA-256；当前实现还使用其随包语义词表。

| 查询语言 | v0.9.1 | 当前 |
| --- | ---: | ---: |
| zh | 0/34 (0.00%) | 34/34 (100.00%) |
| en | 0/33 (0.00%) | 32/33 (96.97%) |
| mixed | 0/33 (0.00%) | 32/33 (96.97%) |
| 总计 | 0/100 (0.00%) | 98/100 (98.00%) |

## CaMeL、CartoCritic 与 DST

- **CaMeL**。已有 Windows 回归用例拦截 18/18 (100.00%)，含 14 个受限计算形状与 4 个真实 ArcPy 数据控制位用例。正常任务样本误拒 0/3 (0.00%)，覆盖正常计算、安全的受污点数据汇总和本次十步空间任务。指标限于这些固定用例。
- **CartoCritic**。布局级漏检 0/20 (0.00%)，缺陷级漏检 0/21 (0.00%)。正常复杂版面误报 0/20 (0.00%)，误提修改建议 0/20 (0.00%)。盲标在审图结束后参与计分。本轮调用确定性审图器，实际版面改写、VLM 像素审查为 `NOT_MEASURED_YET`。样本见 [CartoCritic 盲标](../tests/fixtures/carto-critic-blindset.json)。
- **DST**。41 项断言用例全部通过，含 30 个固定种子。观察到 0 次静默损坏。每个种子检查实际写次数、资源隔离、事件顺序、SQLite 完整性及独立恢复读取。对照版的 CaMeL、CartoCritic 与同一 DST 断言为 `NOT_MEASURED_YET`。
- **空间蜕变测试**。实际通过 6/6。MR1–MR4 使用 GEOS 平面几何与空间连接，MR5 用 PROJ 的域内投影往返，MR6 用 NumPy 掩膜数组。CGCS2000 采用显式的合成地心零平移，用于数值闭合检验。

## 已回读的 Pro 3.7 历史测量

- P1-0 UTC `2026-11-27T01:22:31.509Z`，5 次 quick 样本。冷进程批次 57.27 s，单暖进程总耗时 14.74 s。冷进程 P95 12923.82 ms，暖进程内部工作负载 P95 1833.41 ms，计时阶段不同。Live Pro 跳过状态为 `true`。 [原始报告](../work/bench-p1-0/baseline-report.json)
- P1-3 UTC `2026-11-27T02:14:04.228Z` 至 `2026-11-27T02:20:56.984Z`，每模式 10 次。Isolated 总耗时 325.65 s、P95 58556.41 ms；Warm 总耗时 20.86 s、P95 9293.49 ms，总耗时下降 93.59%。服务恢复 81.44 ms，恢复后首个完成的作业 2283.05 ms，原始报告 `passed=false`，未达到首个请求两秒门槛。进程清理剩余 0。 [原始报告](../work/bench-p1-3/warm-pool-report.json)

## 在线 ArcGIS Pro 3.7 GUI 全链路实测（P1-2 / P2-3 / P2-4 / P3-4 / P4-3）

UTC `2026-11-27T09:08:50.924Z` 至 `2026-11-27T09:09:49.790Z`，使用隔离版 `.NET 10.0.404` / `.NET 8.0.428` SDK 编译的 `v2.0.0` `LocalProConnector.esriAddinX`（0 警告 0 错误，195,437 字节，仅含 `Config.daml` 与 `Install/ProConnector.dll`），在真实运行的 `ArcGISPro.exe`（Pro 3.7，`sdkVersion: 13.7.0.0`）上打开合成 100 图层工程（`Parcels` 120 多边形 + 99 图层，EPSG:32650），通过 [live_pro_gui_e2e.mjs](../scripts/bench/live_pro_gui_e2e.mjs) 与只读像素审计完成全链路验收，测完已自动退出实例并比特级还原原 0.9.0 插件。原始回执见 [live-pro-report.json](../work/live-pro-gui-e2e/live-pro-report.json)。

| 实测项 | 真实 Pro 3.7 GUI 测量值 | 结果 |
| --- | --- | --- |
| 协议 v2 握手与能力位图 | `arcgis-pro-agent/v2` · `2.0.0` · 26/26 特性在线 · 100 图层冷启动 22.89 s | 通过 |
| 百图层上下文加速 | 完整 CIM 摘要 `293.85 ms` (88.2 KB) → 无摘要 `3.73 ms` (31.9 KB) → 缓存模式中位数 **`3.39 ms`**（P95 `9.52 ms`，**-98.85%**）；Lane C `get_world_snapshot` 中位数 `13.22 ms`（P95 `17.84 ms`） | 通过 |
| 4-Lane 零队头阻塞并发 | `management.CreateFishnet` (80×80 = 6,400 多边形，耗时 `2,998.54 ms`) 执行在途，并发 `ping` (`7.80 ms`)、`inspect_context(cached)` (`4.26 ms`)、`get_world_snapshot` (`12.80 ms`)、`dockpane_status` (`18.85 ms`)、`query_features` (`174.83 ms`) **5/5 全部在 GP 结束前完成** | 通过 |
| 谓词/空间/Keyset/批改/锁诊断/ETag | 递归 `predicate` + `spatialFilter` + `afterObjectId` 5+5 无重叠；50 行单游标批量编辑 `696.38 ms` 且读回一致；`diagnose_locks` 检出 21 个 `.lock` 与 100 个地图引用；改无关图层 `Layer_003` 后 `Parcels` 旧 ETag 0 误报 `STALE_ETAG` | 通过 |
| 原生 WPF DockPane 与人机协同 | `Agent Companion` WPF 面板弹出 (`isVisible: true`)；暂停门禁硬拦截 `HUMAN_PAUSED_IN_DOCKPANE`；跨字段 `patch_cim` 保留人类透明度修改；同字段过期期望触发 `CIM_CONFLICT: /transparency` 并入账 DockPane 冲突栏 | 通过 |
| 7 元素扩展制图 + 出版级导出 + 像素闭环 | 确定性 CartoCritic 0 缺陷；GeoPDF (`3.77 MB`，%PDF-1.7，嵌入 `SimSun`/`SegoeUI`/`SegoeUI-Bold`/`CourierNewPSMT` 4 套字体 + GeoPDF 坐标 + OCG 图层)；只读 `visual-auditor` 经三轮真实像素闭环（修图例 99 层溢出与比例尺 `LinearUnit.Meters`）给出 `PASS_WITH_MINOR_NOTES`（`0–105–210–420 m` 清晰无重叠、5 级蓝阶图例清爽；保留记录的轻微瑕疵：比例尺条在像素上较细、96 DPI JPEG 预览表框小字发虚、图例 6 位小数） | 通过（附轻微瑕疵记录） |
| 双目标构建与 UIA 探针 | `UiaHelper.csproj` 在 `.NET 10.0.404` (`.NET 10.0.15`) 与 `.NET 8.0.428` (`.NET 8.0.34`) 双目标均 0 警告 0 错误编译并通过 `--probe`；`Connector.csproj` 已提供 `ProTarget=net10|net8` 条件编译，其中 `net8` 实链编译需另备 Pro 3.3–3.6 的 `.NET 8` Esri 引用程序集 | 部分已测（net8 Pro 引用待 Pro 3.3–3.6） |

## 复现与外部评测

运行前准备 Node 24+、仓库已锁定的 npm 依赖、本地 `v0.9.1` 标签和系统 `tar`。空间关系用 Python 3 环境中的 Shapely 2、pyproj 3 和 NumPy 2。可用 `ARCGIS_AGENT_BENCH_PYTHON` 指定已配置解释器。默认路径要求 `config.local.json` 中的 `proPython` 能运行已许可的 ArcPy。免许可执行可加 `--software-only`，生成离线召回、CartoCritic、DST 和 MR 结果。

```powershell
node scripts/bench/arcgis_agent_bench.mjs
```

| 模式 | 状态 | 复现安排 |
| --- | --- | --- |
| Knight60、muend 与人工 Pro 对照 | `NOT_MEASURED_YET` | 固定对应版本，复用同一 FileGDB 及任务顺序，由独立人员用同一读回检查器评分。 |
| 第二台独立物理机（A032）及 Pro 3.3–3.6（.NET 8） | `NOT_MEASURED_YET` | 本机 Pro 3.7 在线百图层 GUI、WPF DockPane、4-Lane 与像素出图闭环已完成；仍需在第二台独立机器复跑安装与业务复读以关闭 A032，并在 Pro 3.3–3.6 环境下用 `.NET 8` Esri DLL 验证 `ProTarget=net8` 编译加载。 |
| 模型 Token、专家修订时间、视觉保真、跨任务 P95 | `NOT_MEASURED_YET` | 固定模型版本、提示、账户许可和时间预算，重复跑同一任务，保存模型用量与专家验收原始记录。 |
