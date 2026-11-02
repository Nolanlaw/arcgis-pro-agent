"""Independently read native solution points against the original survey CSV.

Four CHECK points were excluded from camera fitting. Their errors are reported
as measurements, not as a survey certification or a universal accuracy claim.
"""
from pathlib import Path
import csv
import itertools
import json
import math
import numpy as np
from osgeo import gdal, osr

out = Path(TASK['outputPath'])
out.mkdir(parents=True, exist_ok=False)
case = Path(TASK['casePath'])
manifest = json.loads((case/'manifest.json').read_text(encoding='utf8'))
with Path(TASK['surveyPath']).open(encoding='utf-8-sig', newline='') as stream:
    survey = {int(row['ControlPointID']): row for row in csv.DictReader(stream)}
mapping = {int(k): int(v)-1000000
    for k, v in manifest['nativePointIdToPublishedInputId'].items()}
points = str(case/'refined.gdb'/'RefinedPoints')
fields = ['PointID', 'ImageID', 'Type', 'Status', 'SHAPE@XYZ']
native = list(arcpy.da.SearchCursor(points, fields))
checks = [row for row in native if row[1] == 0 and row[2] == 3]
assert {mapping[row[0]] for row in checks} == {19, 4, 14, 9}
errors = []
for identity, _, kind, status, xyz in checks:
    source = survey[mapping[identity]]
    expected = [float(source[k]) for k in ['POINT_X', 'POINT_Y', 'POINT_Z']]
    delta = [float(a-b) for a, b in zip(xyz, expected)]
    assert status == 1 and all(math.isfinite(v) for v in xyz)
    errors.append(dict(id=mapping[identity], measured=expected, reconstructed=list(xyz),
        deltaMeters=delta, horizontalError=math.hypot(*delta[:2])))
distances = []
for a, b in itertools.combinations(errors, 2):
    known = math.dist(a['measured'][:2], b['measured'][:2])
    recovered = math.dist(a['reconstructed'][:2], b['reconstructed'][:2])
    distances.append(dict(ids=[a['id'], b['id']], measuredMeters=known,
        reconstructedMeters=recovered, scaleRatio=recovered/known))
desc = arcpy.Describe(points)
assert desc.spatialReference.factoryCode == 26911
assert desc.spatialReference.VCS.factoryCode == 5773
result = dict(status='verified', horizontalCrs=26911, verticalCrs=5773,
    heldCheckPoints=errors, scaleChecks=distances,
    horizontalRmseMeters=math.sqrt(sum(e['horizontalError']**2 for e in errors)/4),
    verticalRmseMeters=math.sqrt(sum(e['deltaMeters'][2]**2 for e in errors)/4),
    solutionImages=int(arcpy.management.GetCount(str(case/'refined.gdb'/'RefinedSolution'))[0]),
    scope='Four withheld surveyed check points in this 42-image native camera solution')
assert result['solutionImages'] == 42
if TASK.get('surfacePath'):
    surface = Path(TASK['surfacePath'])
    reconstruction = json.loads((surface/'manifest.json').read_text(encoding='utf8'))
    tiles = []
    for file in reconstruction['dsmTiles']:
        ds = gdal.Open(file, gdal.GA_ReadOnly)
        assert ds and ds.RasterCount == 1
        crs = osr.SpatialReference(wkt=ds.GetProjection())
        assert crs.GetAuthorityCode('PROJCS') == '26911'
        assert crs.GetAuthorityCode('VERT_CS') == '5773'
        band = ds.GetRasterBand(1)
        values = band.ReadAsArray()
        nodata = band.GetNoDataValue()
        valid = np.isfinite(values)
        if nodata is not None:
            valid &= values != nodata
        transform = ds.GetGeoTransform()
        cell = reconstruction['cellSize']
        assert valid.any() and abs(transform[1]-cell) < 1e-9 and abs(transform[5]+cell) < 1e-9
        assert float(values[valid].min()) > 300 and float(values[valid].max()) < 500
        yy, xx = np.nonzero(valid)
        world_x = transform[0]+(xx+.5)*transform[1]
        world_y = transform[3]+(yy+.5)*transform[5]
        xmin, ymin, xmax, ymax = reconstruction['bounds']
        assert np.all((world_x >= xmin) & (world_x <= xmax))
        assert np.all((world_y >= ymin) & (world_y <= ymax))
        tiles.append(dict(file=file, shape=list(values.shape), validPixels=int(valid.sum()),
            noDataPixels=int((~valid).sum()), elevationRange=[float(values[valid].min()), float(values[valid].max())],
            geotransform=list(transform), projection=ds.GetProjection(),
            validCellCentersInsideRequestedAOI=True, verticalCrs=5773))
        ds = None
    result['dsm'] = tiles
    result['occlusionLimit'] = 'Nadir DSM models visible roofs/canopies. NoData remains missing; no hidden-wall or bare-earth inference.'
(out/'verification.json').write_text(json.dumps(result, indent=2), encoding='utf8')
RESULT = result
OUTPUTS = [str(out/'verification.json')]
