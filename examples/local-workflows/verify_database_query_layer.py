"""Reopen APRX/LYRX and compare native geometries with independent server output.

TASK: inputRoot and expectedFile. expectedFile contains wkid, shapeType, hasZ,
fields, keyField, maxXYResolution, and rows: {values: [...], wkb: WKB hex}. Generate that
file using a DBMS client independent of the production ArcPy job.
"""
from pathlib import Path
import json
import math

root = Path(TASK['inputRoot']).resolve(strict=True)
expected = json.loads(Path(TASK['expectedFile']).read_text(encoding='utf-8-sig'))
project = arcpy.mp.ArcGISProject(str(root / 'query.aprx'))
maps = project.listMaps('Database query')
assert len(maps) == 1
layers = [x for x in maps[0].listLayers() if x.isFeatureLayer]
assert len(layers) == 1 and not layers[0].isBroken
assert layers[0].getDefinition('V3').featureTable.dataConnection.sqlQuery
layer_file = arcpy.mp.LayerFile(str(root / 'query.lyrx'))
saved = layer_file.listLayers()[0]
assert not saved.isBroken

key_index = expected['fields'].index(expected['keyField'])
reference = {}
for record in expected['rows']:
    key = record['values'][key_index]
    assert key not in reference
    reference[key] = (record['values'], arcpy.FromWKB(bytes.fromhex(record['wkb']), arcpy.SpatialReference(expected['wkid'])))

geometry_checks = []

def check(dataset, copied=False):
    desc = arcpy.Describe(dataset)
    assert desc.spatialReference.factoryCode == expected['wkid']
    assert desc.shapeType.lower() == expected['shapeType'].lower()
    assert desc.hasZ == expected['hasZ']
    resolution = desc.spatialReference.XYResolution
    assert 0 < resolution <= expected['maxXYResolution'] * (1 + 1e-10)
    actual = {}
    for row in arcpy.da.SearchCursor(dataset, expected['fields'] + ['SHAPE@']):
        key = row[key_index]
        assert key not in actual
        values, geometry = reference[key]
        for i, field in enumerate(expected['fields']):
            # A new feature class owns a new ObjectID sequence. Stable business
            # identifiers and every ordinary attribute must survive unchanged;
            # the live/saved server query still checks the original ObjectIDs.
            if copied and field.lower() == desc.OIDFieldName.lower():
                continue
            assert row[i] == values[i], (field, row[i], values[i])
        result = row[-1]
        assert result is not None and not result.isMultipart
        assert result.pointCount == geometry.pointCount
        if result.type == 'point':
            assert math.dist((result.firstPoint.X, result.firstPoint.Y), (geometry.firstPoint.X, geometry.firstPoint.Y)) < 1e-6
            if expected['hasZ']:
                assert math.isclose(result.firstPoint.Z, geometry.firstPoint.Z, abs_tol=1e-6)
        else:
            # Native query layers quantize XY to the declared spatial-reference
            # grid. Check ordered vertices explicitly: overlay equality alone
            # hides differences smaller than the larger XY topology tolerance.
            coords = lambda g: [(v.X, v.Y) for part in g for v in part if v is not None]
            aa, bb = coords(result), coords(geometry)
            assert len(aa) == len(bb)
            if aa[0] == aa[-1]:
                aa = aa[:-1]
            if bb[0] == bb[-1]:
                bb = bb[:-1]
            assert len(aa) == len(bb)
            delta = min(max(math.dist(aa[i], order[(i + shift) % len(bb)]) for i in range(len(aa)))
                        for order in (bb, list(reversed(bb))) for shift in range(len(bb)))
            allowance = resolution / math.sqrt(2) + 1e-8
            assert delta <= allowance, (delta, allowance)
            area_error = abs(result.area - geometry.area)
            length_error = abs(result.length - geometry.length)
            assert area_error <= geometry.length * allowance + math.pi * allowance ** 2
            assert length_error <= 2 * len(aa) * allowance
            geometry_checks.append({'businessKey': key, 'maxOrderedVertexDifference': delta,
                                    'xyResolution': resolution, 'allowedVertexDifference': allowance,
                                    'areaDifference': area_error, 'lengthDifference': length_error})
        actual[key] = list(row[:-1])
    assert set(actual) == set(reference)
    assert int(arcpy.management.GetCount(dataset)[0]) == len(reference)
    return len(actual)

counts = {'projectQuery': check(layers[0]), 'savedLayerQuery': check(saved)}
copy = root / 'working_copy.gdb' / 'query_result'
if arcpy.Exists(str(copy)):
    counts['explicitWorkingCopy'] = check(str(copy), copied=True)
RESULT = {'status': 'passed', 'counts': counts, 'wkid': expected['wkid'],
          'nativeQueryConnection': True, 'independentServerGeometryAndAttributes': True,
          'reopenedInSeparateJob': True, 'stableBusinessKey': expected['keyField'],
          'geometryChecks': geometry_checks,
          'workingCopyObjectID': 'New dataset system IDs may be regenerated; business IDs and attributes checked'}
OUTPUTS = []
