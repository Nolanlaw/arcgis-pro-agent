"""Refine an owned drone block with measured raw pixels and held check points."""
from pathlib import Path
import json
import os
import psutil

p = psutil.Process()
p.cpu_affinity(p.cpu_affinity()[:2])
p.nice(psutil.BELOW_NORMAL_PRIORITY_CLASS)
os.environ['CUDA_VISIBLE_DEVICES'] = '-1'
out = Path(TASK['outputPath'])
out.mkdir(parents=True, exist_ok=False)
source = Path(TASK['casePath'])
sets = json.loads((source/'remapped-measurements.json').read_text(encoding='utf8'))
gdb = out/'refined.gdb'
arcpy.management.Copy(str(source/'adjusted.gdb'), str(gdb))
md, master = str(gdb/'Images'), str(gdb/'TiePoints')
before_count = int(arcpy.management.GetCount(master)[0])
expected = {s['pointId']: s for s in sets}
with arcpy.EnvManager(parallelProcessingFactor='0'):
    # Input sets already contain measured raw u/v observations in all selected
    # images. Append them directly instead of importing adjusted x/y positions
    # from the remote tutorial's different camera solution.
    arcpy.rm.AppendControlPoints(master, json.dumps(sets), append_option='ALL', Geoid='NONE')
    fields = ['PointID', 'ImageID', 'Type', 'V1', 'V2', 'SHAPE@XYZ']
    all_rows = [list(row) for row in arcpy.da.SearchCursor(master, fields)]
    ground = [row for row in all_rows if row[2] in [2, 3]]
    assert len(ground) == len(sets)
    assert sum(row[2] == 3 for row in ground) == 4
    native_ids = {}
    for identity, image, kind, xy_accuracy, z_accuracy, xyz in ground:
        # AppendControlPoints renumbers the entire imported point set. Resolve
        # its native IDs through an independently checked survey-coordinate
        # bijection, then verify every associated image observation.
        matches = [s for s in sets if max(abs(xyz[i]-s[k]) for i, k in enumerate(['x', 'y', 'z'])) < .0001]
        assert len(matches) == 1
        declared = matches[0]
        native_ids[identity] = declared['pointId']
        assert kind == declared['gcptype'] and image == 0
        assert max(abs(xyz[i]-declared[k]) for i, k in enumerate(['x', 'y', 'z'])) < .0001
        assert abs(xy_accuracy-declared['xyAccuracy']) < 1e-8
        assert abs(z_accuracy-declared['zAccuracy']) < 1e-8
    assert set(native_ids.values()) == set(expected)
    added = [row for row in all_rows if row[0] in native_ids]
    image_rows = [row for row in added if row[2] == 1]
    assert len(image_rows) == sum(len(s['imagePoints']) for s in sets)
    for identity, source_id in native_ids.items():
        assert sorted(row[1] for row in image_rows if row[0] == identity) == sorted(o['imageID'] for o in expected[source_id]['imagePoints'])
    (out/'appended-controls.json').write_text(json.dumps(dict(fields=fields, rows=added), indent=2), encoding='utf8')
    options = arcpy.ValueTable(2)
    for name, value in [('EstimateOPK', 0), ('ComputeImagePosteriorStd', 1), ('ComputeSolutionPointPosteriorStd', 1)]:
        options.addRow([name, str(value)])
    solution, points = str(gdb/'RefinedSolution'), str(gdb/'RefinedPoints')
    arcpy.rm.ComputeBlockAdjustment(md, master, 'Frame', solution, points,
        maximum_residual_value=5, adjustment_options=options)
    arcpy.rm.ApplyBlockAdjustment(md, 'ADJUST', solution, adjust_footprints='ADJUST_FOOTPRINTS',
        control_point_table=master, solution_point_table=points)
point_fields = [f.name for f in arcpy.ListFields(points) if f.type not in ['Blob', 'Geometry']]
point_rows = [list(row) for row in arcpy.da.SearchCursor(points, point_fields+['SHAPE@XYZ'])]
result = dict(status='refined_requires_independent_accuracy_readback', mosaic=md,
    initialTieRecords=before_count, measuredImageObservations=len(image_rows),
    groundControlPoints=len(ground)-4, withheldCheckPoints=4,
    nativePointIdToPublishedInputId=native_ids,
    solutionRows=int(arcpy.management.GetCount(solution)[0]),
    pointFields=point_fields+['SHAPE@XYZ'], pointRows=point_rows,
    groundSurveyUsedForCheckPoints=False)
(out/'manifest.json').write_text(json.dumps(result, indent=2, default=str), encoding='utf8')
RESULT = {k: v for k, v in result.items() if k not in ['pointRows']}
OUTPUTS = [str(out/'manifest.json'), str(out/'appended-controls.json'), md, solution, points]
