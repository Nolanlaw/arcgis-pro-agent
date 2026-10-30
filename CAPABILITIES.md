# 能力与限制

0.7.0 将后台 ArcPy、当前工程 SDK、原生命令和标准 UI Automation 接到同一个 MCP 服务。下表列出实际完成过的任务；同一行中的其他工具、数据类型或业务仍应单独核对。

| 任务 | 已实测的结果 | 常用入口 |
| --- | --- | --- |
| 工程与图层 | 工程身份、地图激活、独立表、图层显示、工程另存和重开 | discover_instances、inspect_context、原生地图能力 |
| 数据库 | 域、子类型、1对多关系、连接、定义查询、空间选择；源要素保留 | worker.gp、worker.script，examples/skilled-user/data_management.py |
| 属性编辑 | 不同对象不同数值的一次事务批改、错误预期值整批拒绝 | edit_feature_batch |
| 几何编辑 | 修改、分割、重塑、合并、删除；未保存形状读回；捕捉设置恢复 | edit_geometry、query_geometry、get/set_snapping |
| 地图与布局 | 新建地图/场景/A4布局、地图框、文字、图例、元素更新和删除；地图CIM恢复 | create_map、create_layout、layout_*、get/set_cim |
| 制图与地图系列 | 两类唯一值符号、Arcade标注、定义查询、动态页名、两页原生地图系列及PDF | worker.script，examples/skilled-user/map_series.py |
| 栅格与时序 | NoData/零值统计、代数、条件栅格、邻域均值、拼接、明确时间切片和CRS | worker.raster_statistics、worker.gp、栅格示例 |
| 多步模型 | 分支缓冲后合并、栅格链、失败保留前序输出；可编辑表格/栅格 .atbx 链 | worker.workflow、worker.model_create、工具箱入口 |
| 钻孔 | CSV/XLSX导入校验、最小曲率测斜、Z/M轨迹、区间、接触点与批量图册 | worker.intake、worker.drillholes、批量制图能力 |
| 三维地质与剖面 | 多套地层、断层时序、不整合、褶皱、地形裁切、体素、闭合multipatch及剖面图册 | worker.geology_model、worker.section、worker.model_section |
| 常用扩展 | 坡度、Hillshade、NDVI、IDW、官方路网求解；Reviewer/LocateXT/Publisher/GeMS的限定示例 | 已安装GP和 examples/extensions/ |
| 原生面板 | 控件读取、数值输入与提交、运行、标签页选择、模态取消；GP历史恢复与实际像元/字段检查 | ui_snapshot、ui_action、get_ui_result |

## 仍需区分的范围

- 安装了某工具或许可可用，不代表该工具对当前资料已验收。先读取真实参数，再检查输出。
- ModelBuilder 多值引用连接的实验会跳过最终步骤，生产入口继续拒绝；多输入业务用已验收的 GP 工作流。
- 标准 UI Automation 无法保证任意自绘画布、私有向导和第三方控件都能操作。输入焦点会使用前台；多数任务走 SDK/ArcPy。
- Data Interoperability 和 Arc Hydro 缺匹配组件，按约定暂缓；本包不带其安装包或许可。
- 企业库、Utility Network、生产 LRS、门户发布及其他账号型业务需要相应服务和权限，没有用本机合成资料冒充这些业务的验收。
- 分享包在已授权 Pro 主机的新目录、独立配置及独立恢复中验证；第二台物理电脑、全新 Windows、其他 Pro 版本和所有 Agent 宿主未实测。

实际证据与复用范围见 [VALIDATION.md](VALIDATION.md)。工具调用顺序见 [AGENT_GUIDE.md](AGENT_GUIDE.md)。
