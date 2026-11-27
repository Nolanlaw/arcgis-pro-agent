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

## 复现与外部评测

运行前准备 Node 24+、仓库已锁定的 npm 依赖、本地 `v0.9.1` 标签和系统 `tar`。空间关系用 Python 3 环境中的 Shapely 2、pyproj 3 和 NumPy 2。可用 `ARCGIS_AGENT_BENCH_PYTHON` 指定已配置解释器。默认路径要求 `config.local.json` 中的 `proPython` 能运行已许可的 ArcPy。免许可执行可加 `--software-only`，生成离线召回、CartoCritic、DST 和 MR 结果。

```powershell
node scripts/bench/arcgis_agent_bench.mjs
```

| 模式 | 状态 | 复现安排 |
| --- | --- | --- |
| Knight60、muend 与人工 Pro 对照 | `NOT_MEASURED_YET` | 固定对应版本，复用同一 FileGDB 及任务顺序，由独立人员用同一读回检查器评分。 |
| 第二台机器及在线 Pro GUI | `NOT_MEASURED_YET` | 在独立机器复跑此命令。在线 Pro 单独打开合成的百图层工程和 DockPane，记录任务时间线、人工干预与原生读回。 |
| 模型 Token、专家修订时间、视觉保真、跨任务 P95 | `NOT_MEASURED_YET` | 固定模型版本、提示、账户许可和时间预算，重复跑同一任务，保存模型用量与专家验收原始记录。 |
