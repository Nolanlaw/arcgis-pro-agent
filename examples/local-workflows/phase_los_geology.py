"""Native raster algebra for a supplied geocoded, unwrapped HyP3 pair.

The phase must already be unwrapped. This workflow does not generate an
interferogram from SLC or unwrap phase, and never calls LOS vertical motion.
"""
from pathlib import Path
import hashlib
import json
import math

out = Path(TASK['outputPath'])
out.mkdir(parents=True, exist_ok=False)
inputs = {key: Path(TASK[key]) for key in ['phasePath', 'coherencePath', 'waterMaskPath', 'faultsPath']}
hashes = {key: hashlib.sha256(p.read_bytes()).hexdigest() for key, p in inputs.items()}
wavelength = float(TASK['wavelengthMeters'])
threshold = float(TASK.get('coherenceThreshold', .7))
assert wavelength > 0 and 0 <= threshold <= 1
reference_row, reference_col = TASK['referencePixel']
phase = arcpy.Raster(str(inputs['phasePath']))
coherence = arcpy.Raster(str(inputs['coherencePath']))
water = arcpy.Raster(str(inputs['waterMaskPath']))
sr = phase.spatialReference
assert sr.factoryCode == 32611
assert phase.width == coherence.width == water.width
assert phase.height == coherence.height == water.height
x = phase.extent.XMin+(reference_col+.5)*phase.meanCellWidth
y = phase.extent.YMax-(reference_row+.5)*phase.meanCellHeight
reference_phase = float(arcpy.management.GetCellValue(str(inputs['phasePath']), f'{x} {y}')[0])
assert float(arcpy.management.GetCellValue(str(inputs['coherencePath']), f'{x} {y}')[0]) >= threshold
assert float(arcpy.management.GetCellValue(str(inputs['waterMaskPath']), f'{x} {y}')[0]) == 1
los_path = str(out/'LOS_toward_satellite_m.tif')
with arcpy.EnvManager(snapRaster=str(inputs['phasePath']), cellSize=phase.meanCellWidth,
        extent=phase.extent, outputCoordinateSystem=sr, parallelProcessingFactor='0'):
    arcpy.sa.SetNull((coherence < threshold) | (water == 0),
        (phase-reference_phase)*(-wavelength/(4*math.pi))).save(los_path)
gdb = out/'deformation.gdb'
arcpy.management.CreateFileGDB(str(out), gdb.name)
faults = str(gdb/'Provisional_Ruptures')
arcpy.conversion.JSONToFeatures(str(inputs['faultsPath']), faults, 'POLYLINE')
sites = str(gdb/'GNSS_Comparison')
arcpy.management.CopyFeatures(TASK['gnssFeatureClass'], sites)
arcpy.management.AddFields(sites, [('PairLOS_M','DOUBLE'), ('PairCoh','DOUBLE'),
    ('PairValid','SHORT'), ('PairResid_M','DOUBLE')])
observations = []
with arcpy.da.UpdateCursor(sites, ['Station','Role','SHAPE@XY','GNSS_LOS_M',
        'PairLOS_M','PairCoh','PairValid','PairResid_M']) as cursor:
    for row in cursor:
        px, py = row[2]
        location = f'{px} {py}'
        value = arcpy.management.GetCellValue(los_path, location)[0]
        corr = arcpy.management.GetCellValue(str(inputs['coherencePath']), location)[0]
        row[4] = None if value == 'NoData' else float(value)
        row[5] = None if corr == 'NoData' else float(corr)
        row[6] = int(row[4] is not None)
        row[7] = None if row[4] is None else row[4]-row[3]
        observations.append(dict(station=row[0], role=row[1], pairLOS=row[4],
            relativeGnssLOS=row[3], coherence=row[5], accepted=bool(row[6]), residualMeters=row[7]))
        cursor.updateRow(row)
template = Path(TASK['templatePath'])
before = hashlib.sha256(template.read_bytes()).hexdigest()
project = arcpy.mp.ArcGISProject(str(template))
for item in list(project.listMaps())+list(project.listLayouts()):
    project.deleteItem(item)
project.defaultGeodatabase = str(gdb)
map_ = project.createMap('Ridgecrest pair LOS and provisional surface ruptures', 'MAP')
map_.spatialReference = sr
for layer in list(map_.listLayers()):
    map_.removeLayer(layer)
for file in [los_path, faults, sites]:
    map_.addDataFromPath(file)
project_path = out/'deformation.aprx'
project.saveACopy(str(project_path))
assert hashlib.sha256(template.read_bytes()).hexdigest() == before
assert all(hashlib.sha256(inputs[k].read_bytes()).hexdigest() == h for k, h in hashes.items())
result = dict(status='native_outputs_require_independent_readback', wavelengthMeters=wavelength,
    referencePixel=[reference_row, reference_col], referencePhase=reference_phase,
    coherenceThreshold=threshold, direction='Meters toward satellite; not vertical displacement',
    formula='LOS = -(unwrapped_phase - reference_phase) * wavelength / (4*pi)',
    pair='2019-07-04T13:51:58Z to 2019-07-16T13:51:59Z', stations=observations,
    inputHashes=hashes, losPath=los_path, faults=faults, sites=sites,
    scope='Supplied geocoded HyP3 phase product; no native SLC interferogram or unwrapping claim',
    uncertainty='Single pair retains atmospheric, unwrapping and postseismic effects; GNSS residuals are observed.')
(out/'manifest.json').write_text(json.dumps(result, indent=2), encoding='utf8')
RESULT = result
OUTPUTS = [str(out/'manifest.json'), str(project_path), los_path, faults, sites]
