# 本机业务配方

这些脚本通过同一个 `worker.script` 运行，使用 Pro 自带 ArcPy。它们生成合成资料或读取明确的工作副本，输出目录必须是新路径。

| 配方 | 输入参数 | 独立核对 |
| --- | --- | --- |
| `interoperability.py` | 新 `outputPath` | `verify_interoperability.py` 读 `inputRoot`，核对 Esri JSON、WGS84 GeoJSON、GeoPackage、DXF、元数据往返，以及正反路线的端点、区间和越界错误 |
| `trace_shortest.py` | Trace 配方的 `inputRoot` 和新 `outputPath` | 使用网络实际 `ShapeLength` 属性求最短路，读回边集合；ELEMENTS 的整要素长度单独记录 |
| `modelbuilder_cases.py` | 新 `outputPath` | 分别编译六份 `spec.json` 为同目录的 `workflow.atbx`，再用 `execute_model_cases.py` 传 `inputRoot` 和包含两要素的 `inputFeatures`；检查0/1/3轮、子模型及真假分支 |
| `trace_network.py` | 新 `outputPath` | `verify_trace_network.py` 的 `inputRoot` 指向输出，检查连通、上下游、障碍及修改后的边集合 |
| `network_diagram.py` | Trace 配方输出的 `inputRoot`、新 `outputPath`、本机实际 `templateName` | `verify_network_diagram.py` 重开已存储示意图，核对5节点、4边、相邻关系和布局；中文默认模板实测为“基础” |
| `database_lifecycle.py` | 新 `outputPath` | `verify_database_lifecycle.py` 检查附件关联和字节、UTC编辑跟踪、字段/索引，以及移动地理数据库的更新/删除历史 |
| `database_query_layer.py` | 已授权的 `connectionFile`（`.sde`）、`query`、`oidFields`、`shapeType`、`wkid`、`templatePath`、新 `outputPath` | `verify_database_query_layer.py` 独立重开工程、图层和可选副本，与数据库客户端生成的属性/WKB基准比较 |
| `prb_exchange.py` | `inputPackage`、新 `outputPath`；相邻 `prb_exchange_profile.json` 固定字段映射版本 | 自带合成样例的 `verify_prb_exchange.py` 读 `inputRoot`、`inputPackage`、`adapterPath`，核对字段、图幅编码、字典、PRB关联和真实拓扑错误；故意重叠控制另传 `expectOverlap=true` |
| `topology_lifecycle.py` | 新 `outputPath` | `verify_topology_lifecycle.py` 检查重叠、内缝和悬挂的检出—修复—复验；保留外边界规则记录，核对源数据未变 |
| `attribute_rule_lifecycle.py` | 新 `outputPath` | `verify_attribute_rule_lifecycle.py` 检查即时/批量计算、原子约束，以及验证错误1→0的原生结果 |
| `spatial_decision.py` | 新 `outputPath` | `verify_spatial_decision.py` 核对现代成本累积、80米路径/成本180、阻断NoData，以及重分类和加权适宜性 |
| `borehole_logs.py` | 新 `outputPath` | `verify_borehole_logs.py` 用独立圆弧公式核对XYZM、14段多属性区间、6复合样、筛管、水位和27个连续测井点 |

模型的零次循环可能返回一个并不存在的路径。核对器依据实际生成的数据集数量判定，不能把该路径当作输出。网络图脚本先复制本例网络，再在新副本上布局；不改动传入网络。

所有脚本都以当前 Windows 用户运行，按实际文件路径审查后使用。原生工具、数据类型和许可因 Pro 版本而异；这里的案例范围不等于所有行业数据已经验收。

查询图层在数据库端执行 SQL。先准备权限合适的连接文件，密码放在私有连接中，勿写进 `TASK` 或分享包。`hasZ=true` 保留点的 Z 值；`copyToFileGDB=true` 另建工作副本。副本会生成自己的系统 ObjectID，应保留稳定业务编号。独立基准 JSON 包含 `wkid`、`shapeType`、`hasZ`、`fields`、`keyField`、`maxXYResolution` 和 `rows`，每行含 `values` 与 WKB 十六进制 `wkb`；使用数据库原生客户端生成。读取器固定允许的坐标分辨率，并逐顶点比较，避免用拓扑容差掩盖差异。当前实测为 PostgreSQL/PostGIS；其他数据库与云仓库需按实际环境另验。

PRB 配方接收明确的 JSON 交换数据，`prb_exchange_control.json` 是可直接运行的合成样例。把脚本、profile 和输入放在同一任务工作区后，通过 `worker.script` 运行。流程规则取自 DZ/T 0390-2021；本例交换字段明确选用 DD2006-06 的 `_GeoPolygon`、`_GeoLine` 核心表。字典使用输入工程的填图单位；`@`、`$` 等上下标符号保持原值。输出包含 P/R/B 过程、交换要素、子类型/属性域和另一份原生拓扑审计副本。先看读取器结果再使用数据；图幅外缘的 NoGaps 记录保留在结果中。其他汇交版本、完整对象类或 DGSS 工程格式需要相应的已核验映射。

这些配方已包含在 0.9.1 完整安装包中。本机 MCP 可将已审查脚本放入自身 `workspace` 后通过 `worker.script` 使用；生产脚本传新 `outputPath`，对应独立读取脚本传 `inputRoot`。`topology_lifecycle.py` 和钻孔配方复用运行目录内的现有模块，勿脱离完整安装单独调用。

钻孔复合品位按有效采样长度加权，不把未采样或空值当零。末尾不足5米的区间分别给出名义5米覆盖率和实际区间覆盖率；平面长度、采样三维折线长度和测量深度分别记录。现代 `DistanceAccumulation` 使用当前单元成本重建累积曲面，核对器依据该算法，不能套用旧成本距离的相邻单元平均公式。

`curve_fixture.py` 创建半径5的原生圆弧；通过 SDK `edit_geometry` 修改为半径10并保存后，`verify_curve.py` 读取 `inputRoot` 核对单个曲线段、长度与中点。它用于圆弧保真检查，不能用折线近似替代。

## 0.9 真实资料配方

下列配方通过同一个 `worker.script` 运行。脚本由宿主注入 `TASK` 和 `arcpy`，不是直接双击运行；先用新 `outputPath`，再运行对应独立读取器。所需字段以脚本顶部的 TASK 读取为准。

| 业务 | 生产脚本 | 独立读取 |
| --- | --- | --- |
| 真实矿山与实体 | `real_mine_model.py`、`exchange_mine_surfaces.py` | `verify_real_mine_model.py`、`verify_mine_reproduction.py` |
| 地质制图与结构剖面 | `geologic_cartography.py`、`structural_sections.py` | 对应 `verify_` 脚本 |
| 地形、地下水与水化学 | `terrain_catchment.py`、`groundwater_analytic.py`、`modflow_benchmark.py`、`hydrochemistry.py` | 对应 `verify_` 脚本 |
| 本地网络与行业 | `network_solvers.py`、`utility_network.py`、`parcel_fabric.py`、`lrs_workflow.py`、`aviation_surfaces.py` | 对应 `verify_` 脚本及宗地历史/平差读取器 |
| Cuprite 光谱地质 | `cuprite_geology.py` | `verify_cuprite_geology.py` |
| 深度学习 | `geoai_train.py`、`geoai_workflow.py` | `verify_geoai_workflow.py` |
| SBAS 导入与对照 | `sbas_to_arcgis.py` | `verify_sbas_arcgis.py` |
| 已解缠相位到 LOS | `phase_los_geology.py` | `verify_phase_los_geology.py` |
| 无人机 DSM | `reality_drone_adjust.py` → `reality_drone_controls.py` → `reality_drone_refine.py` → `reality_drone_surface.py` | `verify_reality_drone.py` |
| 测深 BIS | `bathymetry_bis.py` | `verify_bathymetry_bis.py` |
| S-100/S-101 开发单元 | `maritime_s101.py` → 单独作业 `maritime_s101_export.py` → 单独作业重新导入 | `verify_maritime_s101.py`；开发测试范围，不作导航产品 |

依赖超出 Pro 标准环境的配方应使用兼容的独立环境：SBAS 由 MintPy 1.6.4 生成后导入；GeoAI 需要匹配 Pro 版本的 Esri 深度学习环境。原生模型中文路径会暂存到当前用户的 ASCII 缓存，成功或失败后清理；模型原件不改写。

无人机例程复用 Esri 官方发布的原始 u/v 像素观测，按文件名映射本地影像 ID；不复用另一套平差的 x/y。4 个检查点不参与拟合。DSM 例程支持 `maxImages` 限制重叠影像，按明确 AOI 在新目录重建，避免无意处理整块影像。它不恢复不可见墙面或冠层下裸地。

LOS 单位为米、正值朝向卫星；输入必须已经解缠。低相干、水体及原 NoData 被保留为 NoData。BIS 的原始导出保留各输入单位/深度方向，最终米制向上成果使用目录属性做显式转换，不假定 BIS 自动统一单位。

原始资料按来源另取，不在软件包内：

- [Esri 无人机流程与已测控制像素](https://developers.arcgis.com/python/latest/guide/create-trueortho-dsm-from-drone-imagery/)；教程数据限其许可用途。
- [NV5 Hyperspectral 教程](https://vis-webcontent.s3.amazonaws.com/tutorials/hyperspectral.zip)；Cuprite 资料署名与条款随原数据。
- [Ridgecrest MintPy 数据](https://doi.org/10.5281/zenodo.11049257)、[独立 GNSS 记录](https://doi.org/10.5281/zenodo.3366342)，分别保留来源版本。
- [HyP3 产品说明](https://hyp3-docs.asf.alaska.edu/guides/insar_product_guide/)规定本例相位与 LOS 符号。
- [IHO S-101 测试数据](https://github.com/iho-ohi/S-101-Test-Datasets)、[特征目录](https://github.com/iho-ohi/S-101-Documentation-and-FC)；开发数据有已知限制，不能用于导航。
