# 数据库、栅格与地图系列

这些脚本复用 ArcPy 自带 API，使用同一个 worker.script 入口。先复制输入到软件目录的 workspace，选择新的输出路径，再准备并启动作业。脚本由服务提供 TASK 和 arcpy，不读取当前 GUI 的 CURRENT 工程。

| 脚本 | 输入 | 输出与核对 |
| --- | --- | --- |
| data_management.py | 无；创建3个合成钻孔点 | 新目录，域/子类型/关系/连接/空间选择；verify_data_management.py独立检查 |
| raster_analysis.py | 无；创建确定的5×5像元和两个时间切片 | 新目录；verify_rasters.py读取全部像元、两时次和EPSG26909 |
| map_series.py | inputs.project为模板APRX；inputs.features为5/10米缓冲，含BUFF_DIST | 新目录内的可编辑APRX、索引GDB和两页PDF |

地图系列示例使用名为 Skill layout 的布局、Main map 地图框和 Title 文字元素，输入含两个合成中心。它演示将已有模板复制后创建原生地图系列；实际工程应先读取自己的模板名称、图层、索引和分类字段后调整脚本。verify_map_series.py额外需要原模板路径和执行前记录的 inputs.sourceSha256。所有校验脚本的 outputPath 是新的JSON路径，inputs.root 指向已生成的结果目录。

栅格示例需要 Spatial Analyst。时间切片使用 Pro 自己提供的日期值；已知 NAD83 投影写在数据变量的 esri_pe_string 属性中。仅写CF投影参数在Pro 3.7的实际试验中会被解析成WGS84，不能据此猜测外部资料的基准。

执行返回成功后仍要运行对应的独立校验，并检查实际图件。所有资料均为合成示例，不代表测量或地质解释。
