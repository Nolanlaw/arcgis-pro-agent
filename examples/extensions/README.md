# 常用扩展示例

使用主包 0.5.0 和 ArcGIS Pro 3.7。此包复用现有 MCP 连接、ArcPy 和 USGS GeMS 原版工具箱，不增加连接服务。

## 安装

把扩展 ZIP 完整解压到主安装目录的 `workspace/extensions/`。解压后，这个目录应直接包含 `run_extension_example.py` 和 `upstream/`。保留整个目录，GeMS 工具箱需要随附的脚本、模板和字典。

打开 Agent 的现有 ArcGIS 连接，即可让它读取本说明、发现工具并运行示例。Pro、扩展许可和 Python 依赖使用本机已有安装。

## 已实测范围

| 扩展或工具箱 | 实际检查 |
| --- | --- |
| Data Reviewer | 100 点固定抽取 12 点，保存 JSON、清空选择后重选一致；25% 抽样得到 25 点；所选要素独立复制读回 |
| LocateXT | 离线识别两段合成文本中的经纬度，核对输出数量、EPSG 4326 和坐标 |
| Location Referencing | 创建最小 LRS，读回中心线、校准点、红线及序列表；尚未验收生产路网校准和事件管理 |
| Publisher | 使用匿名选项生成无在线图层的 MMPK，原生提取后读回两点及坐标；移动客户端尚未实测 |
| USGS GeMS 2.13.7 | 发现 26 个工具；原版工具创建地质图、剖面模式和 101 条材料字典；校验器在错误报告的 2.4 项明确检出 `QMISS` 缺少 DMU 定义 |

数据均为明确标注的合成示例。GeMS 负例跳过了拓扑和元数据检查，用于验证一条错误引用会被检出，不能当作真实地质图的完整合规证明。GeMS 其他工具没有逐项实测；上游 README 还记录了剖面投影视倾向的已知问题。

## 运行一个扩展示例

可以直接对 Agent 说：

> 使用扩展包运行 Data Reviewer 合成示例，输出到一个新的工作目录，并读回抽样结果。

Agent 通过 `worker.script` 调用 `run_extension_example.py`，提供 `caseName` 和一个不存在的 `outputPath`。支持的案例为 `reviewer`、`locatext`、`location_referencing`、`publisher`。例如准备操作时的参数：

```json
{
  "capabilityId": "worker.script",
  "arguments": {
    "scriptPath": "C:/GIS/ArcGISProAgent/workspace/extensions/run_extension_example.py",
    "caseName": "reviewer",
    "outputPath": "C:/GIS/ArcGISProAgent/workspace/extension-runs/reviewer-001"
  },
  "authorizationScope": "Run the synthetic reviewer example into a new output directory"
}
```

按当前 MCP 的准备、启动和作业查询流程执行，保留稳定的操作键；结果不明时先查询原作业。示例会拒绝覆盖已有输出。后台选择仅存在于该 ArcPy 进程；要操作当前地图的选择集，使用现有 Pro 图层 URI 和实时 GP 接口。

## 使用 GeMS

用 `worker.toolbox_catalog` 导入 `upstream/gems-2.13.7/gems-tools-pro-2.13.7/GeMS_Tools.tbx`，可以读取本机实际参数。

建库示例为 `create_gems_example.py`，通过 `worker.script` 提供新的 `outputPath`，得到 `synthetic.gdb`。负例示例为 `validate_gems_example.py`，另提供 `sourceDatabase` 指向刚创建的空模板，以及新的 `outputPath`。它复制模板、插入故意缺少定义的地质单元，再调用原版校验器并读取错误报告。处理实际资料时，按原版工具的参数调用并核对新输出。

## 许可与兼容性

本包不含 Esri 扩展组件、许可、个人配置或业务结果。Data Interoperability 和 Arc Hydro 仍需匹配本机 Pro 版本的独立组件；本包没有安装它们。

Esri 对 [Pro 3.7 的 CheckInExtension](https://doc.esri.com/en/arcgis-pro/latest/arcpy/functions/checkinextension.html) 和 [CheckOutExtension](https://doc.esri.com/en/arcgis-pro/latest/arcpy/functions/checkoutextension.html) 的说明指出，两者已无须用于运行扩展工具。本机的阶段测试还观察到旧 CheckInExtension 调用引起后台进程退出，所以这些示例按 Pro 3.7 的方式直接调用工具，由工具执行实际授权检查。`worker.extensions` 的 Available 返回值仍只作诊断信息，不代表组件齐全或某项业务已经通过。

GeMS 来自 [DOI-USGS/gems-tools-pro v2.13.7](https://github.com/DOI-USGS/gems-tools-pro/releases/tag/v2.13.7)，固定提交 `f6008e7a5d0c10a0a56ed631a88d704d43a47c71`，原版源码未修改。来源及原 ZIP 摘要见 `upstream-reference.json`，CC0 许可和免责声明保留在上游目录。
