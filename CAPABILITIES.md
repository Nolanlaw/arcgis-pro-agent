# 能力与限制

0.9.1 在同一个 MCP 服务中提供后台 ArcPy、当前工程 SDK、原生命令、UI Automation 和 WGC 窗口输入。完整安装包已有 106 项具体验收通过，剩余条件见 [当前 126 项清单](docs/coverage-current.json)。下表是常用入口；同一行中的其他工具、数据类型或业务仍应单独核对。

| 任务 | 已实测的结果 | 常用入口 |
| --- | --- | --- |
| 工程与图层 | 工程身份、地图激活、独立表、图层显示、工程另存和重开 | discover_instances、inspect_context、原生地图能力 |
| 数据库 | 域、子类型、1对多关系、连接、定义查询、空间选择；源要素保留 | worker.gp、worker.script，examples/skilled-user/data_management.py |
| 属性编辑 | 不同对象不同数值的一次事务批改、错误预期值整批拒绝 | edit_feature_batch |
| 几何编辑 | 修改、分割、重塑、合并、删除；未保存形状读回；捕捉设置恢复 | edit_geometry、query_geometry、get/set_snapping |
| 原生草图 | 点、多点、线、面草图的开始、替换、读回与清空；过期摘要拒绝 | begin_sketch、get_sketch、set_sketch |
| 地图与布局 | 新建地图/场景/A4布局、地图框、文字、图例、元素更新和删除；地图CIM恢复 | create_map、create_layout、layout_*、get/set_cim |
| 制图与地图系列 | 两类唯一值符号、Arcade标注、定义查询、动态页名、两页原生地图系列及PDF | worker.script，examples/skilled-user/map_series.py |
| 栅格与时序 | NoData/零值统计、代数、条件栅格、邻域均值、拼接、明确时间切片和CRS | worker.raster_statistics、worker.gp、栅格示例 |
| 多步模型 | 可编辑 .atbx 的分支 Merge、CollectValues、0/1/3 次循环、真假分支和子模型；既有栅格链和失败现场保留 | worker.workflow、worker.model_create、工具箱入口 |
| 通用 GP 参数 | 多值、ValueTable、FieldMappings、坐标系、XYZ 几何、标量查询、多输出及明确工作副本的原地修改 | worker.describe、worker.gp |
| 钻孔 | CSV/XLSX导入校验、最小曲率测斜、Z/M轨迹、区间、接触点与批量图册 | worker.intake、worker.drillholes、批量制图能力 |
| 三维地质与剖面 | 多套地层、断层时序、不整合、褶皱、地形裁切、体素、闭合multipatch及剖面图册 | worker.geology_model、worker.section、worker.model_section |
| 曲折钻孔剖面 | 最近有限折线投影、累计里程、精确走廊裁切、保留 XYZ/M；折点不重复投影 | worker.section 的 baseline 参数 |
| 地形与 TIN | 十算子地形链的解析像元核对；TIN 平面插值的 100 像元误差为零 | worker.workflow、worker.gp |
| 常用扩展 | 坡度、Hillshade、NDVI、IDW、官方路网求解；Reviewer/LocateXT/Publisher/GeMS的限定示例 | 已安装GP和 examples/extensions/ |
| 原生面板 | 控件读取、数值输入与提交、运行、标签页选择、模态取消；GP历史恢复与实际像元/字段检查 | ui_snapshot、ui_action、get_ui_result |
| 真实影像和光谱 | Cuprite 分类、原生深度学习、中文 EMD/DLPK 路径；各自像元和留出样本读回 | examples/local-workflows/ 中对应生产脚本与 verify_ 脚本 |
| 摄影测量和形变 | 留出检查点约束的无人机 DSM、真实航空 DSM、MintPy SBAS、已解缠相位的原生 LOS 和 GNSS 对照 | worker.script 与本机业务配方 |
| 测深和开发海图 | BIS 单位/方向保留与显式归一；S-100/S-101 开发单元导入、导出和独立往返核对 | bathymetry_bis.py、maritime_s101.py 及独立读取器 |

## 仍需区分的范围

- 安装了某工具或许可可用，不代表该工具对当前资料已验收。先读取真实参数，再检查输出。
- ModelBuilder 的 Merge 与 CollectValues 已有实际执行结果；Intersect、Union 等其他多值模型编码仍受限制，可使用后台 GP 或工作流执行对应工具。
- 标准 UI Automation 无法保证任意自绘画布、私有向导和第三方控件都能操作。输入焦点会使用前台；多数任务走 SDK/ArcPy。
- Data Interoperability 和 Arc Hydro 缺匹配组件，按约定暂缓；本包不带其安装包或许可。
- 本地 Utility Network、文件知识图谱和线性参考按当前清单的具体案例验收。企业库、多用户 LRS、门户发布及其他账号型业务仍需要匹配的环境和权限。
- 分享包在已授权 Pro 主机的新目录、独立配置及独立恢复中验证；第二台物理电脑、全新 Windows、其他 Pro 版本和所有 Agent 宿主未实测。

实际证据与复用范围见 [VALIDATION.md](VALIDATION.md)。工具调用顺序见 [AGENT_GUIDE.md](AGENT_GUIDE.md)。
