"""Independent GDAL/NumPy phase conversion and native vector/project readback."""
from pathlib import Path
import json
import math
import numpy as np
from osgeo import gdal, osr

gdal.UseExceptions()
out = Path(TASK['outputPath'])
out.mkdir(parents=True, exist_ok=False)
case = Path(TASK['casePath'])
manifest = json.loads((case/'manifest.json').read_text(encoding='utf8'))
def read(file):
    ds = gdal.Open(str(file), gdal.GA_ReadOnly)
    band = ds.GetRasterBand(1)
    values = band.ReadAsArray()
    nodata = band.GetNoDataValue()
    meta = (ds.GetGeoTransform(), ds.GetProjection())
    ds = None
    return values, nodata, meta
phase, phase_nd, meta = read(TASK['phasePath'])
corr, corr_nd, corr_meta = read(TASK['coherencePath'])
water, water_nd, water_meta = read(TASK['waterMaskPath'])
actual, actual_nd, actual_meta = read(case/'LOS_toward_satellite_m.tif')
assert meta[0] == corr_meta[0] == water_meta[0] == actual_meta[0]
source_crs = osr.SpatialReference(wkt=meta[1])
for grid_meta in [corr_meta, water_meta, actual_meta]:
    assert source_crs.IsSame(osr.SpatialReference(wkt=grid_meta[1]))
assert phase.shape == corr.shape == water.shape == actual.shape
r, c = manifest['referencePixel']
wave = float(TASK['wavelengthMeters'])
assert wave == manifest['wavelengthMeters']
reference = float(phase[r, c])
assert abs(reference-manifest['referencePhase']) < 1e-6
valid = np.isfinite(phase) & (phase != phase_nd) & (corr >= .7) & (water == 1)
observed = np.isfinite(actual) & (actual != actual_nd)
assert np.array_equal(valid, observed)
expected = -(phase.astype(float)-reference)*wave/(4*np.pi)
max_error = float(np.abs(actual[valid]-expected[valid]).max())
assert max_error < 2e-6 and actual[r, c] == 0
assert ((expected[valid] > 0) & (phase[valid] < reference)).any()
assert ((expected[valid] < 0) & (phase[valid] > reference)).any()
faults = json.loads(Path(TASK['faultsPath']).read_text(encoding='utf8'))
native_faults = list(arcpy.da.SearchCursor(str(case/'deformation.gdb'/'Provisional_Ruptures'),
    ['GlobalID', 'SHAPE@JSON']))
source_by_id = {f['attributes']['GlobalID'].strip('{}').lower(): f for f in faults['features']}
assert len(native_faults) == len(source_by_id) > 0
geometry_error = 0.
for identity, geometry in native_faults:
    src = source_by_id[identity.strip('{}').lower()]['geometry']['paths']
    dst = json.loads(geometry)['paths']
    assert len(src) == len(dst)
    for a, b in zip(src, dst):
        assert len(a) == len(b)
        geometry_error = max(geometry_error, max(abs(p[i]-q[i]) for p, q in zip(a, b) for i in [0, 1]))
assert geometry_error < .001
rows = list(arcpy.da.SearchCursor(str(case/'deformation.gdb'/'GNSS_Comparison'),
    ['Station','Role','GridRow','GridCol','GNSS_LOS_M','PairLOS_M','PairCoh','PairValid','PairResid_M']))
residuals = []
for station, role, rr, cc, gnss, pair, coherence, admitted, residual in rows:
    assert bool(admitted) == bool(valid[rr, cc])
    assert abs(coherence-float(corr[rr, cc])) < 1e-7
    if admitted:
        assert abs(pair-float(actual[rr, cc])) < 1e-7
        assert abs(residual-(pair-gnss)) < 1e-9
        if role == 'withheld':
            residuals.append(residual)
project = arcpy.mp.ArcGISProject(str(case/'deformation.aprx'))
layers = [layer for m in project.listMaps() for layer in m.listLayers()]
assert len(layers) == 3 and not any(layer.isBroken for layer in layers)
result = dict(status='verified', nativeRasterPixels=int(valid.sum()),
    maskedPixels=int((~valid).sum()), maxPhaseConversionErrorMeters=max_error,
    referenceLOS=float(actual[r,c]), faultSegments=len(native_faults),
    maxFaultGeometryErrorMeters=geometry_error, stations=len(rows),
    withheldAccepted=len(residuals), withheldRMSEMeters=math.sqrt(np.mean(np.square(residuals))),
    unbrokenProjectLayers=len(layers),
    scope='Native raster algebra on a supplied unwrapped HyP3 pair, real provisional ruptures and GNSS controls; A047 raw-SLC chain remains separate.')
(out/'verification.json').write_text(json.dumps(result, indent=2), encoding='utf8')
RESULT = result
OUTPUTS = [str(out/'verification.json')]
