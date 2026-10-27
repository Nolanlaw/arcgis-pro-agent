"""Generate an entirely synthetic drillhole example using installed Esri APIs."""
import csv
import json
from pathlib import Path
import sys

import arcpy

root, output = map(Path, sys.argv[1:3])
arcpy.env.scratchWorkspace = str(output)
inputs = output / "inputs"
inputs.mkdir(exist_ok=False)
tables = {
    "collar": [["孔号", "x", "y", "z", "max_depth"], ["001", 500000, 7000000, 1000, 100], ["002", 500100, 7000000, 1000, 100]],
    "survey": [["孔号", "深度", "倾角", "方位角"], ["001", 0, -90, 0], ["001", 100, -90, 0], ["002", 0, -45, 90], ["002", 100, -45, 90]],
    "lithology": [["孔号", "从", "至", "岩性"], ["001", 0, 100, "SYNTHETIC_A"], ["002", 0, 100, "SYNTHETIC_B"]],
    "assay": [["孔号", "样号", "从", "至", "锌"], ["001", "0001", 0, 100, 0], ["002", "0002", 0, 100, "<0.01"]],
}
for name, rows in tables.items():
    with (inputs / (name + ".csv")).open("w", encoding="utf-8-sig", newline="") as stream:
        csv.writer(stream).writerows(rows)
web = {"mapOptions": {"extent": {"xmin": 499900, "ymin": 6999900, "xmax": 500300, "ymax": 7000200, "spatialReference": {"wkid": 26909}}, "spatialReference": {"wkid": 26909}},
       "operationalLayers": [], "baseMap": {"baseMapLayers": []}, "exportOptions": {"outputSize": [1200, 800], "dpi": 96}}
project = arcpy.mp.ConvertWebMapToArcGISProject(json.dumps(web)).ArcGISProject
map_ = project.listMaps()[0]
map_.name = "Synthetic drillhole example"
layout = project.createLayout(29.7, 21, "CENTIMETER", "DRILLHOLE_TEMPLATE")
frame = layout.createMapFrame(arcpy.Polygon(arcpy.Array([arcpy.Point(x, y) for x, y in [(1.1, 4), (20.5, 4), (20.5, 17.9), (1.1, 17.9), (1.1, 4)]])), map_, "Evidence map")
frame.camera.setExtent(arcpy.Extent(499900, 6999900, 500300, 7000200))
def text(name, value, x, y, size):
    element = project.createTextElement(layout, arcpy.Point(x, y), "POINT", value, size, "Arial", "Regular", name=name)
    element.setAnchor("TOP_LEFT_CORNER")
    element.elementPositionX, element.elementPositionY = x, y
    return element
text("Title", "钻孔工作流示例（合成数据）", 1.1, 20.1, 18)
text("Subtitle", "导入校验 · 最小曲率轨迹 · 模板批量出图", 1.1, 19, 11)
text("Evidence notes", "Synthetic example", 21.7, 17.9, 10)
text("Limit notes", "Synthetic data only.\nNo geological interpretation.\nNo terrain or resource estimate.", 21.7, 8, 9)
text("Coordinate frame", "Synthetic coordinates", 1.1, 2.8, 9)
text("Scale", "Scale", 16, 3.3, 9)
text("Revision", "Synthetic demonstration only", 1.1, 1.4, 8)
text("Scale bar endpoint", "", 1.1, 3.6, 8)
source = output / "synthetic-template.aprx"
project.saveACopy(str(source))
limits = "Synthetic data only.\nLocal synthetic elevations.\nGrid north declared for this example.\nNo field or analytical accuracy claim."
recipe = {"id": output.name, "intake": {"paths": {name: str(inputs / (name + ".csv")) for name in tables}, "wkid": 26909,
          "units": "m", "dipConvention": "SURPAC_STANDARD", "northReference": "GRID_NORTH", "verticalDatum": "LOCAL_SYNTHETIC",
          "sourceLabel": "Synthetic demonstration only", "analyteUnits": {"zn": "percent"}, "outputPath": str(output / "intake")},
          "trace": {"outputPath": str(output / "geometry"), "step": 5, "endPolicy": "reject"},
          "batch": {"projectPath": str(source), "layoutName": "DRILLHOLE_TEMPLATE", "mapFrameName": "Evidence map", "outputPath": str(output / "atlas"),
          "pages": [{"id": "overview", "texts": {"Limit notes": limits}}]}}
(output / "recipe.json").write_text(json.dumps(recipe, ensure_ascii=False, indent=2), encoding="utf-8")
print(json.dumps({"syntheticOnly": True, "holes": 2, "template": str(source), "recipe": str(output / "recipe.json")}))
