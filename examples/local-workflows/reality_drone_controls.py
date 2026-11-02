"""Match surveyed image observations and explicitly preserve check points.

For the official Esri drone sample, published-image-measurements.json contains
published raw u/v observations. The guide identifies image ID 69 as DJI_0071;
the sample's ordered DJI sequence starts at DJI_0003. Remap those IDs to names
and then to this block's actual native OBJECTIDs before any native GP call.
"""
from pathlib import Path
import csv
import json
import psutil

p = psutil.Process()
p.cpu_affinity(p.cpu_affinity()[:2])
p.nice(psutil.BELOW_NORMAL_PRIORITY_CLASS)
out = Path(TASK['outputPath'])
out.mkdir(parents=True, exist_ok=False)
base = Path(TASK['casePath'])
gdb = out/'adjusted.gdb'
arcpy.management.Copy(str(base/'drone.gdb'), str(gdb))
md = str(gdb/'Images')
images = {name.upper()+('.JPG' if not name.upper().endswith('.JPG') else ''): oid
    for oid, name in arcpy.da.SearchCursor(md, ['OID@', 'Name'])}
published = json.loads(Path(TASK['measurementPath']).read_text(encoding='utf8'))
with Path(TASK['gcpCsv']).open(encoding='utf-8-sig', newline='') as file:
    survey = {int(row['ControlPointID']): row for row in csv.DictReader(file)}
sets = []
held = {1, 2, 7, 11}  # published list IDs: BldgE-19, -4, -14 and -9
for point in published['points']:
    observations = []
    for observation in point['imagePoints']:
        name = f"DJI_{observation['imageID']+2:04d}.JPG"
        if name in images and (observation['score'] == -1 or observation['score'] >= .98):
            # Reuse raw image measurements. The published x/y image coordinates
            # depend on that tutorial's adjusted camera and must not be carried
            # into a separately adjusted local block.
            observations.append(dict(imageID=images[name], u=observation['u'], v=observation['v']))
    if len(observations) < 2:
        continue
    matching = [row for row in survey.values() if abs(float(row['POINT_X'])-point['x']) < .001
        and abs(float(row['POINT_Y'])-point['y']) < .001 and abs(float(row['POINT_Z'])-point['z']) < .001]
    assert len(matching) == 1
    native_id = 1000000+int(matching[0]['ControlPointID'])
    sets.append(dict(pointId=native_id, gcptype=3 if point['pointID'] in held else 2,
        x=float(matching[0]['POINT_X']), y=float(matching[0]['POINT_Y']), z=float(matching[0]['POINT_Z']),
        spatialReference=dict(wkid=26911, vcsWkid=5773),
        xyAccuracy=float(matching[0]['xyAccuracy']), zAccuracy=float(matching[0]['zAccuracy']),
        imagePoints=observations))
assert len(sets) >= 7 and sum(s['gcptype'] == 3 for s in sets) == 4
(out/'remapped-measurements.json').write_text(json.dumps(sets, indent=2), encoding='utf8')
matched = str(gdb/'MatchedSurvey')
with arcpy.EnvManager(parallelProcessingFactor='0'):
    arcpy.rm.MatchControlPoints(md, json.dumps(sets), matched, similarity='HIGH')
fields = [f.name for f in arcpy.ListFields(matched) if f.type not in ['Blob', 'Geometry']]
rows = [list(row) for row in arcpy.da.SearchCursor(matched, fields+['SHAPE@XYZ'])]
result = dict(status='matched_requires_review', images=images, inputGroundPoints=len(sets),
    withheldGroundPoints=4, measuredImageObservations=sum(len(x['imagePoints']) for x in sets),
    fields=fields+['SHAPE@XYZ'], rows=rows, source=published['source'])
(out/'controls.json').write_text(json.dumps(result, indent=2, default=str), encoding='utf8')
RESULT = {k: v for k, v in result.items() if k not in ['rows', 'images']}
OUTPUTS = [str(out/'controls.json'), str(out/'remapped-measurements.json'), matched]
