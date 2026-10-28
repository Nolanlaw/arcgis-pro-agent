"""Create small synthetic inputs, including deliberate errors; never reads user data."""
import json
from pathlib import Path
import sys
import arcpy
import numpy as np

base = Path(sys.argv[1]).resolve()
folder = base / 'fixtures' / 'tool-loop'
folder.mkdir(exist_ok=False)
gdb = folder / 'inputs.gdb'
arcpy.management.CreateFileGDB(str(folder), gdb.name)
sr = arcpy.SpatialReference(26909)
points = str(gdb / 'points')
polygons = str(gdb / 'polygons')
arcpy.management.CreateFeatureclass(str(gdb), 'points', 'POINT', spatial_reference=sr)
arcpy.management.AddField(points, 'grade', 'DOUBLE')
arcpy.management.AddField(points, 'label', 'TEXT', field_length=50)
with arcpy.da.InsertCursor(points, ['SHAPE@XY', 'grade', 'label']) as cur:
    cur.insertRow(((500000, 7000000), 1, 'first'))
    cur.insertRow(((500100, 7000000), 2, 'second'))
arcpy.management.CreateFeatureclass(str(gdb), 'polygons', 'POLYGON', spatial_reference=sr)
arcpy.management.AddField(polygons, 'grade', 'DOUBLE')
with arcpy.da.InsertCursor(polygons, ['SHAPE@', 'grade']) as cur:
    for offset in (0, 5):
        xy = [(500000+offset, 7000000), (500010+offset, 7000000),
              (500010+offset, 7000010), (500000+offset, 7000010)]
        cur.insertRow((arcpy.Polygon(arcpy.Array([arcpy.Point(x, y) for x, y in xy]), sr), 1))
array = np.arange(35*37, dtype=np.float32).reshape(35, 37) - 20
array[0, 0] = -9999
array[16, 16] = -9999
raster_path = str(folder / 'cells.tif')
raster = arcpy.NumPyArrayToRaster(array, arcpy.Point(500000, 7000000), 10, 10, -9999)
raster.save(raster_path)
arcpy.management.DefineProjection(raster_path, sr)
good = array[array != -9999].astype(np.float64)
web = {'mapOptions': {'extent': {'xmin': 499980, 'ymin': 6999980,
        'xmax': 500140, 'ymax': 7000050, 'spatialReference': {'wkid': 26909}},
        'spatialReference': {'wkid': 26909}}, 'operationalLayers': [],
        'baseMap': {'baseMapLayers': []}, 'exportOptions': {'outputSize': [800, 600], 'dpi': 96}}
project = arcpy.mp.ConvertWebMapToArcGISProject(json.dumps(web)).ArcGISProject
map_ = project.listMaps()[0]
map_.name = 'Agent tool verification'
for layer in list(map_.listLayers()):
    map_.removeLayer(layer)
map_.addDataFromPath(points)
map_.addDataFromPath(polygons)
project_path = folder / 'agent-tools.aprx'
project.saveACopy(str(project_path))
manifest = {'source': 'Synthetic analytical fixture, not field observations',
            'points': points, 'polygons': polygons, 'raster': raster_path,
            'project': str(project_path), 'wkid': 26909,
            'rasterExpected': {'validCount': int(good.size), 'noDataCount': 2,
                'minimum': float(good.min()), 'maximum': float(good.max()),
                'mean': float(good.mean()), 'populationStdDev': float(good.std())},
            'topologyExpected': {'overlapArea': 50.0, 'overlapPolygons': 1}}
(folder / 'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
print(json.dumps(manifest, ensure_ascii=False))
