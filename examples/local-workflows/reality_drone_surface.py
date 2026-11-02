"""Reconstruct a bounded DSM from an already adjusted, task-owned drone block.

The source block is opened read-only by this workflow. Native Reality tools
write into a new reconstruction directory. Nadir DSMs describe visible upper
surfaces; they do not establish the geometry of hidden walls or bare earth.
"""
from pathlib import Path
import json
import os
import psutil

out = Path(TASK['outputPath'])
out.mkdir(parents=True, exist_ok=False)
process = psutil.Process()
process.cpu_affinity(process.cpu_affinity()[:2])
process.nice(psutil.BELOW_NORMAL_PRIORITY_CLASS)
os.environ['CUDA_VISIBLE_DEVICES'] = '-1'
md = TASK['mosaicPath']
sr = arcpy.Describe(md).spatialReference
xmin, ymin, xmax, ymax = TASK['bounds']
assert xmin < xmax and ymin < ymax
cell = float(TASK.get('cellSize', .5))
assert cell > 0
aoi = str(out/'aoi.shp')
ring = arcpy.Array([arcpy.Point(x, y) for x, y in [
    (xmin, ymin), (xmax, ymin), (xmax, ymax), (xmin, ymax), (xmin, ymin)]])
arcpy.management.CopyFeatures([arcpy.Polygon(ring, sr)], aoi)
# A bounded native mosaic layer avoids processing the full block when other
# tasks are sharing memory. The adjusted camera solution remains unchanged.
selected_ids = []
if TASK.get('maxImages'):
    center = arcpy.PointGeometry(arcpy.Point((xmin+xmax)/2, (ymin+ymax)/2), sr)
    candidates = [(identity, geometry) for identity, geometry in
        arcpy.da.SearchCursor(md, ['OID@', 'SHAPE@'], 'Category = 1')
        if not geometry.disjoint(center)]
    candidates.sort(key=lambda row: (row[1].centroid.X-center.firstPoint.X)**2 +
        (row[1].centroid.Y-center.firstPoint.Y)**2)
    selected_ids = [row[0] for row in candidates[:int(TASK['maxImages'])]]
    assert len(selected_ids) >= 3, 'Insufficient overlapping cameras for the requested AOI'
    md = arcpy.management.MakeMosaicLayer(md, 'bounded_drone_block',
        'OBJECTID IN ('+','.join(map(str, selected_ids))+')')[0]
with arcpy.EnvManager(parallelProcessingFactor='0'):
    arcpy.rm.ReconstructSurface(in_mosaic_dataset=md,
        recon_folder=str(out/'reconstruction'), scenario='DRONE',
        quality='HIGH', products='DSM', cell_size=cell, aoi=aoi)
messages = arcpy.GetMessages()
tiles = sorted((out/'reconstruction'/'Results'/'DSM'/'tif').glob('*.tif'))
assert tiles, 'The native reconstruction returned without DSM tiles'
result = dict(status='native_dsm_requires_readback', bounds=[xmin, ymin, xmax, ymax],
    cellSize=cell, selectedImageIds=selected_ids,
    horizontalCrs=sr.factoryCode, verticalCrs=sr.VCS.factoryCode,
    dsmTiles=[str(p) for p in tiles], messages=messages,
    scope='Visible upper surfaces from nadir imagery; hidden surfaces are not reconstructed')
(out/'manifest.json').write_text(json.dumps(result, indent=2), encoding='utf8')
RESULT = result
OUTPUTS = [str(out/'manifest.json'), *result['dsmTiles']]
