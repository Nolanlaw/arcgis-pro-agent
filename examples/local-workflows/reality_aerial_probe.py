"""Bounded native aerial block adjustment on official sample frame metadata.

This diagnostic uses eight photographs and creates a working mosaic only. The
sample has no independent GCPs, so adjustment residuals cannot close A045.
"""
from pathlib import Path, PureWindowsPath
import csv
import hashlib
import json

out = Path(TASK['outputPath'])
out.mkdir(parents=True, exist_ok=False)
source = Path(TASK['inputRoot'])
original_table = source/'Nadir_FramesCam.csv'
digest = hashlib.sha256(original_table.read_bytes()).hexdigest()
with original_table.open(encoding='utf-8-sig', newline='') as file:
    reader = csv.DictReader(file)
    fields = reader.fieldnames
    rows = list(reader)[:8]
for row in rows:
    row['Raster'] = str(source/'Nadir'/PureWindowsPath(row['Raster']).name)
    assert Path(row['Raster']).is_file()
table = out/'frames.csv'
with table.open('w', encoding='utf8', newline='') as file:
    writer = csv.DictWriter(file, fieldnames=fields)
    writer.writeheader()
    writer.writerows(rows)
gdb = out/'block.gdb'
arcpy.management.CreateFileGDB(str(out), gdb.name)
md = str(gdb/'Aerial')
arcpy.management.CreateMosaicDataset(str(gdb), 'Aerial', arcpy.SpatialReference(6423, 5703))
auxiliary = arcpy.ValueTable(2)
auxiliary.addRow(['CameraTable', str(table)])
auxiliary.addRow(['AverageZDEM', str(source/'DEM/DEM_USGS_1m.tif')])
result = dict(status='diagnostic_only', images=8, stages=[], independentControlPoints=False)
try:
    with arcpy.EnvManager(parallelProcessingFactor='0'):
        arcpy.management.AddRastersToMosaicDataset(md, 'Frame Camera', str(table),
            estimate_statistics='NO_STATISTICS', aux_inputs=auxiliary)
        result['stages'].append(dict(stage='add_frames', count=int(arcpy.management.GetCount(md)[0])))
        ties, solution, points = [str(gdb/name) for name in ['TiePoints', 'Solution', 'SolutionPoints']]
        arcpy.rm.ComputeTiePoints(in_mosaic_dataset=md, out_control_points=ties,
            similarity='MEDIUM', density='LOW', distribution='RANDOM', location_accuracy='HIGH')
        result['stages'].append(dict(stage='tie_points', count=int(arcpy.management.GetCount(ties)[0])))
        arcpy.rm.ComputeBlockAdjustment(in_mosaic_dataset=md, in_control_points=ties,
            transformation_type='Frame', out_solution_table=solution, out_solution_point_table=points,
            maximum_residual_value=5)
        arcpy.rm.ApplyBlockAdjustment(in_mosaic_dataset=md, adjustment_operation='ADJUST',
            input_solution_table=solution, adjust_footprints='ADJUST_FOOTPRINTS',
            control_point_table=ties, solution_point_table=points)
        result['stages'].append(dict(stage='adjusted', solutionRows=int(arcpy.management.GetCount(solution)[0]),
            pointRows=int(arcpy.management.GetCount(points)[0])))
except arcpy.ExecuteError:
    result['nativeError'] = arcpy.GetMessages(2)
    result['messages'] = arcpy.GetMessages()
assert hashlib.sha256(original_table.read_bytes()).hexdigest() == digest
result['sourceTableUnchanged'] = True
(out/'probe.json').write_text(json.dumps(result, indent=2), encoding='utf8')
RESULT = result
OUTPUTS = [str(out/'probe.json'), md]
