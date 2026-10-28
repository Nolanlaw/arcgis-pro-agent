# 用 Agent 操作 ArcGIS Pro

先打开已授权的 Pro 工程，再让 Agent 使用本包的 MCP 工具。处理当前地图和后台文件时，输入范围不同。

## 一次任务怎样执行

1. `discover_instances` 找到 Pro 实例，`inspect_context` 核对工程、图层、选择集与未保存修改。
2. `search_capabilities` 查找能力。工具目录为空时执行一次 `worker.catalog`；之后按 Pro 安装与工具箱签名恢复缓存。
3. `describe_capability` 读取调用格式。GP 参数顺序用 `worker.describe` 查询；自定义工具箱用 `worker.toolbox_catalog`。
4. `prepare_operation` 绑定输入、当前工程和用户任务范围，再用唯一、稳定的 `operationKey` 调用 `start_job`。
5. `get_job` 读取结果。原生 GP 运行中可用 `get_job_progress` 查看阶段、消息和进度，不必占用 Pro 窗口。
6. 用 `worker.verify`、只读查询或独立脚本检查实际成果。`completed` 表示执行结束，不能替代内容检查。

连接或开始回执丢失时，用 `lookup_operation` 查原键。`outcome_unknown` 需要先核对已有输出和 Pro 状态；不要换一个键重放同一写入。

## 选择接口

| 要做的事 | 入口 |
| --- | --- |
| 查看工程、修改当前图层、编辑选择集 | 原生 Pro 能力，明确 `processId` 与图层 URI |
| 使用当前图层选择集运行 GP | `run_gp_generic`，参数用 `{ "layerUri": "…" }`，明确选择意图 |
| 后台处理数据副本 | `worker.gp`，提供新输出路径 |
| 读取字段、属性规则、拓扑或网络元数据 | `worker.dataset_schema` |
| 给副本添加字段和 Arcade 约束 | `worker.schema_clone`，输出新的 `.gdb` |
| 查找多边形重叠、空隙 | `worker.topology_audit`，在副本中验证并导出错误 |
| 精确统计栅格、保留 NoData 语义 | `worker.raster_statistics`，按波段分块读取 |
| 计算 Arcade 表达式 | `evaluate_arcade`，默认 restricted profile |
| 每行改成不同值、一次事务提交 | `edit_feature_batch`，每个修改字段带 `expectedValues` |
| 创建和检查 ModelBuilder 模型 | `worker.model_create`、`worker.model_inspect`，再经工具箱入口验证、执行 |
| 尚无专用入口的 ArcPy 工作流 | 已审查的 `worker.script` 或项目内工具箱 |

原生 GP 还接受 `geometryJson`、`extent`、`spatialReference` 和 `tableUri` 类型参数。独立表可以用 `add_table` 加入当前地图，再以 `list_tables` 取得真实 URI。不要把图层显示名称当作唯一标识。

## 数据、保存和输出

后台输入先复制到安装目录的 `workspace/`，输出使用新路径。不同坐标系、米/英尺、北向、倾角或垂向基准不能靠猜测补齐。大图层需要冻结输入范围；原生逐行快照有数量限制，超出时改用文件副本。

批量编辑先验证全部行和预期值，再提交一个 EditOperation。编辑不会顺带保存其他待保存修改。`save_edits` 影响当前工程的所有待保存数据编辑，`save_project` 保存工程设置；执行前分别检查范围。

GP 进度、SDK 执行事件和持久化历史项分别记录。`historyId` 对应工程中的历史项；`executionEventId` 对应执行事件，两个值在 Pro 3.7 中可能不同。

## 模型与扩展的边界

生成的 `.atbx` 是可编辑模型，不是伪装成模型的脚本。当前已验收线性要素类链；同名工具自动编号。多输入引用和非要素类中间数据等未验证模式会明确拒绝，可使用现有 Python 工具箱或脚本入口。

工具目录、许可查询和元数据发现都不等于业务验收。Data Interoperability、Arc Hydro 和其他独立产品需要使用者自己的安装与许可；本包不含这些产品。单位的插件加载策略也继续适用。

常规任务通过 SDK 和 ArcPy 完成。只有软件没有程序接口的交互步骤，才可能需要界面操作能力。不同 Agent 宿主的账号、工具确认和 MCP 配置由各宿主管理。
