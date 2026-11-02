"""Independent network inversion, ERA5 reference and native GIS readback.

This verifier does not call MintPy inversion or the import adapter. It solves
the original eleven-edge date graph directly with NumPy and reopens all native
outputs. Actual GNSS residuals remain observations, not a fitted accuracy gate.
"""
from pathlib import Path
from datetime import datetime
import json
import math
import h5py
import numpy as np

out = Path(TASK['outputPath'])
out.mkdir(parents=True, exist_ok=False)
case = Path(TASK['casePath'])
inversion = Path(TASK['inversionPath'])
with h5py.File(inversion/'timeseries.h5') as file:
    raw = file['timeseries'][:]
    attrs = dict(file.attrs)
    dates = [d.decode() for d in file['date'][:]]
with h5py.File(inversion/'timeseries_ERA5.h5') as file:
    corrected = file['timeseries'][:]
with h5py.File(inversion/'inputs/ifgramStack.h5') as file:
    pairs = [[d.decode() for d in row] for row in file['date'][:]]
    phase = file['unwrapPhase'][:]
    assert np.all(file['dropIfgram'][:])
with h5py.File(inversion/'inputs/geometryGeo.h5') as file:
    water = file['waterMask'][:].astype(bool)
    incidence = file['incidenceAngle'][:]
with h5py.File(inversion/'temporalCoherence.h5') as file:
    temporal_coherence = file['temporalCoherence'][:]
with h5py.File(inversion/'maskTempCoh.h5') as file:
    temporal_mask = file['mask'][:].astype(bool)
assert np.array_equal(temporal_mask, temporal_coherence >= .7)
valid = temporal_mask & water & np.all(np.isfinite(corrected), axis=0)
ref_row, ref_col = int(attrs['REF_Y']), int(attrs['REF_X'])
assert valid[ref_row, ref_col]
assert dates == ['20190610', '20190622', '20190704', '20190716', '20190728', '20190809', '20190815']
assert raw.shape == (7, 1125, 1500) and len(pairs) == 11
design = np.zeros((len(pairs), len(dates)-1))
for edge, pair in enumerate(pairs):
    for day, coefficient in zip(pair, [-1, 1]):
        column = dates.index(day)-1
        if column >= 0:
            design[edge, column] = coefficient
assert np.linalg.matrix_rank(design) == 6
pixels = np.argwhere(valid & np.all(phase != 0, axis=0))
chosen = pixels[np.random.default_rng(867).choice(len(pixels), 257, replace=False)]
observed_phase = phase[:, chosen[:, 0], chosen[:, 1]].astype(float)
observed_phase -= phase[:, ref_row, ref_col, None].astype(float)
solution = np.linalg.lstsq(design, observed_phase, rcond=None)[0]
wavelength = float(attrs['WAVELENGTH'])
displacement = np.vstack([np.zeros((1, len(chosen))), -wavelength/(4*np.pi)*solution])
inversion_error = float(np.max(np.abs(displacement-raw[:, chosen[:, 0], chosen[:, 1]])))
assert inversion_error < 1e-6, inversion_error
coherence_expected = np.abs(np.mean(np.exp(1j*(observed_phase-design@solution)), axis=0))
coherence_error = float(np.max(np.abs(coherence_expected-temporal_coherence[chosen[:, 0], chosen[:, 1]])))
assert coherence_error < 1e-5, coherence_error

with h5py.File(TASK['era5Path']) as file:
    era_dates = [d.decode() for d in file['date'][:]]
    delay = file['timeseries'][:]
assert era_dates == dates and delay.shape == corrected.shape
delay = delay-delay[0:1]
delay = delay-delay[:, ref_row:ref_row+1, ref_col:ref_col+1]
expected_corrected = raw-delay
# MintPy diff preserves exactly-zero source phases, including the reference
# epoch and unobserved cells. Independently check that documented convention.
expected_corrected[raw == 0] = 0
assert np.count_nonzero(corrected[raw == 0]) == 0
era5_error = float(np.max(np.abs(expected_corrected-corrected)))
assert era5_error < 1e-6, era5_error
assert np.max(np.abs(corrected[:, ref_row, ref_col])) < 1e-6
assert np.max(np.abs(corrected[0])) < 1e-6

# Check every imported pixel, including excluded pixels; an RGB image or a
# successful export cannot establish displacement values, NoData or direction.
raster_errors = []
x0, y0, dx, dy = [float(attrs[k]) for k in ('X_FIRST', 'Y_FIRST', 'X_STEP', 'Y_STEP')]
for index, day in enumerate(dates):
    path = str(case/'rasters'/f'LOS_{day}.tif')
    desc = arcpy.Describe(path)
    assert desc.spatialReference.factoryCode == 32611
    assert desc.width == 1500 and desc.height == 1125 and desc.bandCount == 1
    assert desc.meanCellWidth == 80 and desc.meanCellHeight == 80
    assert (desc.extent.XMin, desc.extent.YMax) == (x0, y0)
    assert (desc.extent.XMax, desc.extent.YMin) == (x0+1500*dx, y0+1125*dy)
    actual = arcpy.RasterToNumPyArray(path, nodata_to_value=-9999)
    assert np.array_equal(actual == -9999, ~valid)
    error = float(np.max(np.abs(actual[valid]-corrected[index][valid])))
    assert error == 0, (day, error)
    raster_errors.append(error)

originals = {r['station']: r for r in json.loads(Path(TASK['gnssPath']).read_text(encoding='utf8'))['stations']}
gdb = case/'deformation.gdb'
fields = ['Station', 'Role', 'SHAPE@XY', 'EastM', 'NorthM', 'UpM', 'GNSS_LOS_M', 'SAR_LOS_M',
          'ResidualM', 'TailDispM', 'TempCoh', 'MaskValid', 'GridRow', 'GridCol']
sites = list(arcpy.da.SearchCursor(str(gdb/'GNSS_Comparison'), fields))
assert len(sites) == 7 and {r[0] for r in sites} == set(originals)
heading = math.radians(float(attrs['HEADING']))
projected = {}
coordinate_errors = []
for record in sites:
    name, role, xy, east, north, up, gnss_los, sar_los, residual, dispersion, coh, accepted, row, col = record
    original = originals[name]
    assert (east, north, up) == tuple(original[k] for k in ['eastM', 'northM', 'upM'])
    point = arcpy.PointGeometry(arcpy.Point(original['longitude'], original['latitude']), arcpy.SpatialReference(4326)).projectAs(arcpy.SpatialReference(32611))
    coord_error = math.dist(xy, (point.firstPoint.X, point.firstPoint.Y))
    assert coord_error <= .0001
    coordinate_errors.append(coord_error)
    assert (row, col) == (math.floor((xy[1]-y0)/dy), math.floor((xy[0]-x0)/dx))
    inc = math.radians(float(incidence[row, col]))
    vector = np.array([-math.sin(inc)*math.cos(heading), math.sin(inc)*math.sin(heading), math.cos(inc)])
    assert vector[0] > 0 and vector[1] < 0 and vector[2] > 0
    projected[name] = float(vector@np.array([east, north, up]))
    assert accepted == int(valid[row, col]) and coh == float(temporal_coherence[row, col])
    assert abs(sar_los-float(corrected[3, row, col]-corrected[2, row, col])) < 1e-9
    assert role == ('reference' if name == 'p616' else 'withheld')
    assert dispersion > 0
residuals = {}
for record in sites:
    name, role, _, _, _, _, gnss_los, sar_los, residual = record[:9]
    assert abs(gnss_los-(projected[name]-projected['p616'])) < 1e-12
    assert abs(residual-(sar_los-gnss_los)) < 1e-12
    if role == 'withheld':
        residuals[name] = residual
assert len(residuals) == 6

instants = ['2019-06-10T13:51:56', '2019-06-22T13:51:57', '2019-07-04T13:51:58',
            '2019-07-16T13:51:59', '2019-07-28T13:51:59', '2019-08-09T13:52:00', '2019-08-15T13:51:19']
expected_instants = [datetime.fromisoformat(t) for t in instants]
native_epochs = list(arcpy.da.SearchCursor(str(gdb/'SAR_Epochs'), ['Station', 'AcquiredUTC', 'LOS_M', 'GapDays', 'MaskValid', 'AcqUTCText', 'GapSeconds']))
assert len(native_epochs) == 49
site_index = {r[0]: (r[-2], r[-1]) for r in sites}
date_errors = []
for name in originals:
    records = sorted([r for r in native_epochs if r[0] == name], key=lambda r:r[1])
    errors = [abs((r[1]-expected).total_seconds()) for r, expected in zip(records, expected_instants)]
    assert max(errors) <= .000002, errors
    date_errors.extend(errors)
    assert [r[5] for r in records] == [t+'+00:00' for t in instants]
    assert [r[3] for r in records] == [0]+[(b.date()-a.date()).days for a, b in zip(expected_instants, expected_instants[1:])]
    assert [r[6] for r in records] == [0]+[int((b-a).total_seconds()) for a, b in zip(expected_instants, expected_instants[1:])]
    row, col = site_index[name]
    assert [r[2] for r in records] == corrected[:, row, col].astype(float).tolist()
native_offsets = list(arcpy.da.SearchCursor(str(gdb/'GNSS_EventOffsets'), ['Station', 'Event', 'Component', 'OffsetM', 'TailMADM', 'Source']))
assert len(native_offsets) == 42
for name, event, component, offset, mad, source in native_offsets:
    record = originals[name]['events'][event][component]
    assert (offset, mad, source) == (record['offsetM'], record['tailMADM'], record['source'])

project = arcpy.mp.ArcGISProject(str(case/'deformation.aprx'))
maps = project.listMaps()
layers = [layer for map_ in maps for layer in map_.listLayers()]
assert len(maps) == 2 and len(layers) == 9 and all(not layer.isBroken for layer in layers)
time_layer = next(layer for layer in layers if layer.name == 'SAR_Epochs')
assert time_layer.isTimeEnabled and time_layer.time.startTimeField == 'AcquiredUTC'
assert time_layer.time.startTime == expected_instants[0] and time_layer.time.endTime == expected_instants[-1]
# A fixed neighbourhood tests spatial referencing without declaring an entire
# seismically active area motionless or using withheld GNSS to fit a ramp.
nearby = corrected[:, ref_row-5:ref_row+6, ref_col-5:ref_col+6]
nearby_mask = valid[ref_row-5:ref_row+6, ref_col-5:ref_col+6]
result = dict(status='passed', interferograms=11, acquisitions=7, designRank=6,
    independentlySolvedPixels=len(chosen), maximumInversionErrorM=inversion_error,
    maximumTemporalCoherenceError=coherence_error, maximumERA5ReferenceErrorM=era5_error,
    nativeRasterPixelsChecked=7*1125*1500, maximumNativeRasterErrorM=max(raster_errors),
    validPixels=int(valid.sum()), noDataPixels=int((~valid).sum()),
    maximumNativeCoordinateErrorM=max(coordinate_errors), stationCount=7, withheldCount=6,
    withheldResidualsM=residuals, withheldRMSEM=float(np.sqrt(np.mean(np.square(list(residuals.values()))))),
    referenceNeighbourhoodPixels=int(nearby_mask.sum()),
    referenceNeighbourhoodMedianByEpochM=np.median(nearby[:, nearby_mask], axis=1).tolist(),
    nativeTimeEnabled=True, sarEpochRecords=49, gnssEventComponentRecords=42,
    maximumNativeDateRoundingMicroseconds=max(date_errors)*1e6, exactOriginalUTCPreserved=True,
    scope='SBAS with supplied ERA5 and independent coseismic GNSS; no PS algorithm, raw-SLC chain or vertical displacement claim',
    timeLimitation='July 4 SAR is before M6.4. July 16 is after both events and includes postseismic motion. GNSS is not resampled onto SAR epochs.')
(out/'verification.json').write_text(json.dumps(result, indent=2), encoding='utf8')
RESULT = result
OUTPUTS = [str(out/'verification.json')]
