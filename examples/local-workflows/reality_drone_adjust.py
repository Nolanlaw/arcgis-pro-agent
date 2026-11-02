"""Adjust an explicitly selected drone image block with native metadata parsing.

This first stage preserves source images and estimates the frame cameras. Add
surveyed image observations and withheld check points before claiming absolute
accuracy. TASK.inputRoot is a folder of JPGs, not the complete tutorial archive.
"""
from pathlib import Path
import hashlib
import json
import os
import psutil

process = psutil.Process()
process.cpu_affinity(process.cpu_affinity()[:2])
process.nice(psutil.BELOW_NORMAL_PRIORITY_CLASS)
os.environ['CUDA_VISIBLE_DEVICES'] = '-1'
out = Path(TASK['outputPath'])
out.mkdir(parents=True, exist_ok=False)
images = Path(TASK['inputRoot'])
sources = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in images.glob('*.JPG')}
assert len(sources) >= 3
gdb = out/'drone.gdb'
arcpy.management.CreateFileGDB(str(out), gdb.name)
md = str(gdb/'Images')
sr = arcpy.SpatialReference(26911, 5773)
arcpy.management.CreateMosaicDataset(str(gdb), 'Images', sr)
aux = arcpy.ValueTable(2)
aux.addRow(['ConstantZ', '414'])
aux.addRow(['EstimateFlightHeight', '45'])
with arcpy.EnvManager(parallelProcessingFactor='0',
        geographicTransformations='WGS_1984_(ITRF00)_To_NAD_1983'):
    arcpy.management.AddRastersToMosaicDataset(md, 'UAV/UAS', str(images),
        filter='*.JPG', sub_folder='NO_SUBFOLDERS', estimate_statistics='NO_STATISTICS', aux_inputs=aux)
    assert int(arcpy.management.GetCount(md)[0]) == len(sources)
    options = arcpy.ValueTable(2)
    options.addRow(['EstimateOPK', '0'])
    arcpy.management.ComputeCameraModel(md, gps_accuracy='HIGH', estimate='ESTIMATE',
        refine='NO_REFINE', apply_adjustment='APPLY', maximum_residual=5,
        initial_tiepoint_resolution=8, out_control_points=str(gdb/'TiePoints'),
        out_solution_table=str(gdb/'Solution'), out_solution_point_table=str(gdb/'SolutionPoints'),
        options=options)
result = dict(status='relative_adjustment_only', images=len(sources),
    mosaic=md, coordinateSystem=sr.exportToString(),
    tiePoints=int(arcpy.management.GetCount(str(gdb/'TiePoints'))[0]),
    solutionRows=int(arcpy.management.GetCount(str(gdb/'Solution'))[0]),
    sourceHashes=sources, sourceImagesUnchanged=all(
        hashlib.sha256((images/n).read_bytes()).hexdigest() == h for n, h in sources.items()),
    independentControlPoints=False)
assert result['sourceImagesUnchanged']
(out/'manifest.json').write_text(json.dumps(result, indent=2), encoding='utf8')
RESULT = {k: v for k, v in result.items() if k not in ['sourceHashes', 'coordinateSystem']}
OUTPUTS = [str(out/'manifest.json'), md, str(gdb/'TiePoints'), str(gdb/'SolutionPoints')]
