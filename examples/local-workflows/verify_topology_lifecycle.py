"""Read native topology errors and repaired shapes independently of the writer."""
from pathlib import Path
import json

root = Path(TASK['inputRoot']).resolve()
gdb = root / 'audit.gdb'

def errors(prefix):
    paths = {}
    with arcpy.EnvManager(workspace=str(gdb)):
        for name in arcpy.ListFeatureClasses(prefix + '*'):
            path = str(gdb/name)
            paths[arcpy.Describe(path).shapeType] = path
    assert set(paths) == {'Point', 'Polyline', 'Polygon'}
    return {kind: list(arcpy.da.SearchCursor(path, ['RuleType','IsException','SHAPE@'])) for kind,path in paths.items()}

before, after = errors('before'), errors('after')
assert len(before['Polygon']) == 1
assert 'NoOverlap' in before['Polygon'][0][0]
assert abs(before['Polygon'][0][2].area - 10.0) < 1e-6
assert len(before['Point']) == 1
rule, exception, point = before['Point'][0]
assert 'NoDangles' in rule and exception == 0
assert abs(point.firstPoint.X-500015)<1e-6 and abs(point.firstPoint.Y-4000005)<1e-6

def interior_gap_length(rows):
    total = 0
    for rule, exception, geometry in rows:
        assert 'NoGaps' in rule and exception == 0
        extent = geometry.extent
        if extent.XMin >= 500010-1e-6 and extent.XMax <= 500020+1e-6 and extent.YMin >= 4000010-1e-6 and extent.YMax <= 4000020+1e-6:
            total += geometry.length
    return total

assert abs(interior_gap_length(before['Polyline']) - 40.0) < 1e-6
assert not after['Point'] and not after['Polygon']
assert interior_gap_length(after['Polyline']) == 0
assert abs(sum(r[2].length for r in after['Polyline'])-120.0) < 1e-6, 'Expected exterior boundary must remain visible in the record'
tiles = list(arcpy.da.SearchCursor(str(gdb/'audit/features'), ['TileID','SHAPE@']))
assert len(tiles) == 9 and {r[0] for r in tiles} == {f'T{x}{y}' for x in range(3) for y in range(3)}
assert all(abs(r[1].area-100.0)<1e-6 for r in tiles)
assert abs(sum(r[1].area for r in tiles)-900.0)<1e-6
assert int(arcpy.management.GetCount(str(gdb/'audit/lines'))[0]) == 4
original = dict(arcpy.da.SearchCursor(str(root/'source.gdb/tiles'), ['TileID','SHAPE@AREA']))
assert len(original)==8 and 'T11' not in original and abs(original['T00']-110.0)<1e-6
assert int(arcpy.management.GetCount(str(root/'source.gdb/lines'))[0]) == 5
RESULT = {'status':'passed','overlapAreaBefore':10.0,'interiorGapPerimeterBefore':40.0,'dangleBefore':[500015,4000005],'seededErrorsAfter':0,'repairedPolygons':9,'repairedArea':900.0,'sourcePreserved':True,'exteriorBoundaryPerimeterRetained':120.0,'independentReopen':True}
OUTPUTS = []
