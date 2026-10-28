"""Independent data readback. Expected values come from the analytical fixture."""
import json
import math
from pathlib import Path
import sys
import arcpy
import numpy as np

runtime = Path(sys.argv[1]).resolve()
base, workspace = runtime.parent, runtime / 'workspace'
checks = []
def record(name, details):
    checks.append({'name': name, 'passed': True, **details})

stats = json.loads((workspace / 'statistics.json').read_text(encoding='utf-8'))['bands'][0]
pixels = arcpy.RasterToNumPyArray(str(workspace / 'cells.tif')).astype(np.float64)
good = pixels[pixels != -9999]
assert stats['validCount'] == good.size == 1293
assert stats['noDataCount'] == 2
for name, expected in [('minimum', good.min()), ('maximum', good.max()),
                       ('mean', good.mean()), ('populationStdDev', good.std())]:
    assert math.isclose(stats[name], float(expected), rel_tol=1e-12, abs_tol=1e-10), (name, stats[name], expected)
record('raster-block-statistics', {'validCells': int(good.size), 'noDataCells': 2, 'validZeroCount': int(np.sum(good == 0))})

expected_points = {(500000.0, 7000000.0), (500100.0, 7000000.0)}
points = list(arcpy.da.SearchCursor(str(workspace / 'xy-points.shp'), ['SHAPE@XY']))
assert {tuple(row[0]) for row in points} == expected_points
assert arcpy.Describe(str(workspace / 'xy-points.shp')).spatialReference.factoryCode == 26909
record('native-table-and-spatial-reference', {'pointCount': len(points), 'wkid': 26909})

fishnet = str(workspace / 'fishnet.shp')
areas = [row[0] for row in arcpy.da.SearchCursor(fishnet, ['SHAPE@AREA'])]
assert len(areas) == 4 and all(abs(area-100) < 1e-7 for area in areas), areas
d = arcpy.Describe(fishnet)
assert (d.extent.XMin, d.extent.YMin, d.extent.XMax, d.extent.YMax) == (500000,7000000,500020,7000020)
record('native-geometry-and-extent', {'polygons': 4, 'areaEach': 100})

constant = arcpy.Raster(str(workspace / 'constant.tif'))
values = arcpy.RasterToNumPyArray(constant)
assert values.shape == (2,2) and np.all(values == 7)
assert constant.spatialReference.factoryCode == 26909
record('native-raster-extent', {'shape': list(values.shape), 'allValues': 7, 'wkid': 26909})

for filename, radius in [('native-buffer-live.shp',10), ('model-result-v2.shp',15)]:
    shapes = [row[0] for row in arcpy.da.SearchCursor(str(workspace / filename), ['SHAPE@'])]
    assert len(shapes) == 2
    maximum = 0.0
    for shape in shapes:
        center = min(expected_points, key=lambda xy:(shape.centroid.X-xy[0])**2+(shape.centroid.Y-xy[1])**2)
        for part in shape:
            for point in part:
                if point:
                    maximum=max(maximum,abs(math.hypot(point.X-center[0],point.Y-center[1])-radius))
    assert maximum < 0.05, (filename, maximum)
    record('native-buffer' if radius==10 else 'two-step-model-execution', {'polygons':2,'radius':radius,'maximumVertexRadialError':maximum})

errors = str(workspace / 'topology.gdb' / 'errors_poly')
overlaps = list(arcpy.da.SearchCursor(errors, ['SHAPE@AREA']))
assert len(overlaps) == 1 and abs(overlaps[0][0]-50) < 1e-7
source_areas = [row[0] for row in arcpy.da.SearchCursor(str(workspace/'inputs.gdb'/'polygons'), ['SHAPE@AREA'])]
assert source_areas == [100,100]
record('copied-topology-errors', {'overlapPolygons':1,'overlapArea':50,'sourcePolygonsUnchanged':True})

gdb = workspace/'constraints.gdb'
feature_class = str(gdb/'features')
rules = arcpy.Describe(feature_class).attributeRules
assert any(rule.name=='positive' and rule.isEnabled for rule in rules)
before = list(arcpy.da.SearchCursor(feature_class, ['OID@','grade']))
rejection = None
try:
    with arcpy.da.Editor(str(gdb)):
        with arcpy.da.UpdateCursor(feature_class,['grade']) as cursor:
            row=next(cursor);row[0]=-1;cursor.updateRow(row)
        raise AssertionError('Constraint failed to reject the negative grade')
except Exception as error:
    if isinstance(error,AssertionError): raise
    assert 'nonnegative' in str(error) or '2101' in str(error), repr(error)
    rejection=str(error)
after=list(arcpy.da.SearchCursor(feature_class,['OID@','grade']))
assert before == after
record('attribute-rule-negative-write', {'rejected':True,'rowsUnchanged':True,'error':rejection})

legacy=list(arcpy.da.SearchCursor(str(workspace/'legacy-point.shp'),['SHAPE@XY']))
assert len(legacy)==1 and tuple(legacy[0][0])==(500000,7000000)
record('legacy-python-toolbox', {'points':1,'xy':[500000,7000000]})

created=list(arcpy.da.SearchCursor(str(workspace/'native-create.shp'),['grade','label','SHAPE@XY']))
assert len(created)==3 and sorted(row[0] for row in created)==[1,2,3]
third=next(row for row in created if row[1]=='third')
assert tuple(third[2])==(500200,7000000)
record('native-batch-create-persistence', {'rows':3,'gradeSum':6,'createdXY':[500200,7000000]})

project=arcpy.mp.ArcGISProject(str(base/'fixtures/tool-loop/agent-tools.aprx'))
assert not project.listBrokenDataSources()
assert any(m.listTables() for m in project.listMaps())
record('project-reopen', {'brokenSources':0,'standaloneTablePersisted':True})

if (workspace/'resampled.tif').exists():
    resampled=arcpy.Describe(str(workspace/'resampled.tif'))
    assert (resampled.meanCellWidth,resampled.meanCellHeight)==(20,20)
    assert resampled.spatialReference.factoryCode==26909
    record('background-gp-environment', {'cellSize':[20,20],'wkid':26909})

output={'status':'passed','checks':checks,'scope':'Synthetic analytical inputs only; all reads are independent of the producer response.'}
(base/'verification'/'independent-readback.json').write_text(json.dumps(output,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps({'status':'passed','checks':len(checks)},ensure_ascii=False))
