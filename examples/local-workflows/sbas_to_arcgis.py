"""Import a geocoded MintPy LOS series and separately observed GNSS offsets.

The inversion belongs to MintPy; this adapter preserves its mask, dates and
reference. It never derives vertical motion from a single viewing direction.
Run through worker.script with explicit TASK paths and a new output directory.
"""
from pathlib import Path
from datetime import datetime, timezone
import hashlib
import json
import math
import re
import h5py
import numpy as np


def los_vector(incidence, heading):
    """Right-looking orbit; positive displacement points toward the satellite."""
    inc, az = math.radians(incidence), math.radians(90.0-heading)
    return np.array([-math.sin(inc)*math.sin(az),
                     math.sin(inc)*math.cos(az), math.cos(inc)])


out = Path(TASK['outputPath'])
out.mkdir(parents=True, exist_ok=False)
series_path = Path(TASK['timeseriesPath'])
geometry_path = Path(TASK['geometryPath'])
gnss = json.loads(Path(TASK['gnssPath']).read_text(encoding='utf8'))
reference_name = TASK['referenceStation'].lower()
with h5py.File(series_path) as source:
    attrs = dict(source.attrs)
    dates = [x.decode() for x in source['date'][:]]
    series = source['timeseries'][:]
with h5py.File(geometry_path) as source:
    incidence = source['incidenceAngle'][:]
    water_mask = source['waterMask'][:].astype(bool)
with h5py.File(TASK['maskPath']) as source:
    temporal_mask = source['mask'][:].astype(bool)
with h5py.File(TASK['coherencePath']) as source:
    temporal_coherence = source['temporalCoherence'][:]
assert attrs['UNIT'] == 'm' and attrs['REF_DATE'] == dates[0]
assert series.ndim == 3 and series.shape[1:] == incidence.shape
epsg = int(attrs['EPSG'])
x0, y0, dx, dy = [float(attrs[k]) for k in ('X_FIRST', 'Y_FIRST', 'X_STEP', 'Y_STEP')]
assert dx > 0 and dy < 0, 'This adapter requires a north-up geocoded grid'
ref_row, ref_col = int(attrs['REF_Y']), int(attrs['REF_X'])
valid = temporal_mask & water_mask & np.all(np.isfinite(series), axis=0)
assert valid[ref_row, ref_col] and np.max(np.abs(series[:, ref_row, ref_col])) < 1e-6
assert np.max(np.abs(series[0])) < 1e-6
sr = arcpy.SpatialReference(epsg)
gdb = out/'deformation.gdb'
arcpy.management.CreateFileGDB(str(out), gdb.name)
raster_dir = out/'rasters'
raster_dir.mkdir()
rasters = []
no_data = np.float32(-9999)
for index, date in enumerate(dates):
    raster_path = raster_dir/f'LOS_{date}.tif'
    values = np.where(valid, series[index], no_data).astype(np.float32)
    raster = arcpy.NumPyArrayToRaster(values, arcpy.Point(x0, y0+dy*series.shape[1]), dx, -dy, float(no_data))
    raster.save(str(raster_path))
    arcpy.management.DefineProjection(str(raster_path), sr)
    rasters.append(str(raster_path))

# These are real acquisition instants from the original product names. Dates
# alone would incorrectly place the July 4 acquisition after the first event.
acquisition = {}
for directory in Path(TASK['interferogramRoot']).glob('S1*'):
    for token in re.findall(r'\d{8}T\d{6}', directory.name):
        day = token[:8]
        instant = datetime.strptime(token, '%Y%m%dT%H%M%S').replace(tzinfo=timezone.utc)
        assert day not in acquisition or acquisition[day] == instant
        acquisition[day] = instant
assert set(dates) <= set(acquisition)
before = dates.index(TASK['comparisonBefore'])
after = dates.index(TASK['comparisonAfter'])
assert acquisition[dates[before]] < datetime(2019, 7, 4, 17, 33, 49, tzinfo=timezone.utc)
assert acquisition[dates[after]] > datetime(2019, 7, 6, 3, 19, 53, tzinfo=timezone.utc)

rows = []
for original in gnss['stations']:
    point = arcpy.PointGeometry(arcpy.Point(original['longitude'], original['latitude']), arcpy.SpatialReference(4326)).projectAs(sr)
    x, y = point.firstPoint.X, point.firstPoint.Y
    col, row = math.floor((x-x0)/dx), math.floor((y-y0)/dy)
    if not (0 <= row < series.shape[1] and 0 <= col < series.shape[2]):
        continue
    unit = los_vector(float(incidence[row, col]), float(attrs['HEADING']))
    enu = np.array([original[key] for key in ('eastM', 'northM', 'upM')])
    # This is a descriptive dispersion proxy. Correlated component/reference
    # errors and the SAR/postseismic time difference preclude an SE claim.
    component_dispersion = np.array([sum(original['events'][event][key]['tailMADM']**2
        for event in original['events']) for key in ('east', 'north', 'up')])
    rows.append(dict(station=original['station'], x=x, y=y, row=row, col=col,
        eastM=original['eastM'], northM=original['northM'], upM=original['upM'],
        gnssLOS=float(unit@enu), tailDispersionM=float(np.sqrt((unit**2)@component_dispersion)),
        incidenceDeg=float(incidence[row, col]), temporalCoherence=float(temporal_coherence[row, col]),
        accepted=bool(valid[row, col]), original=original))
reference = next(row for row in rows if row['station'] == reference_name)
assert (reference['row'], reference['col']) == (ref_row, ref_col)
for row in rows:
    row['relativeGnssLOS'] = row['gnssLOS']-reference['gnssLOS']
    row['sarLOS'] = float(series[after, row['row'], row['col']]-series[before, row['row'], row['col']])
    row['residualM'] = row['sarLOS']-row['relativeGnssLOS']
    row['role'] = 'reference' if row is reference else 'withheld'

sites = str(gdb/'GNSS_Comparison')
arcpy.management.CreateFeatureclass(str(gdb), 'GNSS_Comparison', 'POINT', spatial_reference=sr)
site_fields = [('Station', 'TEXT'), ('Role', 'TEXT'), ('EastM', 'DOUBLE'), ('NorthM', 'DOUBLE'),
    ('UpM', 'DOUBLE'), ('GNSS_LOS_M', 'DOUBLE'), ('SAR_LOS_M', 'DOUBLE'), ('ResidualM', 'DOUBLE'),
    ('TailDispM', 'DOUBLE'), ('TempCoh', 'DOUBLE'), ('MaskValid', 'SHORT'), ('GridRow', 'LONG'), ('GridCol', 'LONG')]
arcpy.management.AddFields(sites, site_fields)
with arcpy.da.InsertCursor(sites, ['SHAPE@XY']+[f[0] for f in site_fields]) as cursor:
    for row in rows:
        cursor.insertRow([(row['x'], row['y']), row['station'], row['role'], row['eastM'], row['northM'], row['upM'],
            row['relativeGnssLOS'], row['sarLOS'], row['residualM'], row['tailDispersionM'], row['temporalCoherence'],
            int(row['accepted']), row['row'], row['col']])
epochs = str(gdb/'SAR_Epochs')
arcpy.management.CreateFeatureclass(str(gdb), 'SAR_Epochs', 'POINT', spatial_reference=sr)
epoch_fields = [('Station', 'TEXT'), ('AcquiredUTC', 'DATE'), ('AcqUTCText', 'TEXT'), ('LOS_M', 'DOUBLE'),
    ('GapDays', 'LONG'), ('GapSeconds', 'LONG'), ('MaskValid', 'SHORT')]
arcpy.management.AddFields(epochs, epoch_fields)
with arcpy.da.InsertCursor(epochs, ['SHAPE@XY']+[f[0] for f in epoch_fields]) as cursor:
    for row in rows:
        for index, date in enumerate(dates):
            gap = 0 if not index else (acquisition[date].date()-acquisition[dates[index-1]].date()).days
            seconds = 0 if not index else int((acquisition[date]-acquisition[dates[index-1]]).total_seconds())
            cursor.insertRow([(row['x'], row['y']), row['station'], acquisition[date].replace(tzinfo=None),
                acquisition[date].isoformat(), float(series[index, row['row'], row['col']]) if row['accepted'] else None,
                gap, seconds, int(row['accepted'])])
offsets = str(gdb/'GNSS_EventOffsets')
arcpy.management.CreateTable(str(gdb), 'GNSS_EventOffsets')
offset_fields = [('Station', 'TEXT'), ('Event', 'TEXT'), ('Component', 'TEXT'), ('OffsetM', 'DOUBLE'),
    ('TailMADM', 'DOUBLE'), ('StartUTC', 'DATE'), ('EndUTC', 'DATE'), ('Source', 'TEXT', '', 250)]
arcpy.management.AddFields(offsets, offset_fields)
with arcpy.da.InsertCursor(offsets, [f[0] for f in offset_fields]) as cursor:
    for row in rows:
        for event, components in row['original']['events'].items():
            for component, record in components.items():
                cursor.insertRow([row['station'], event, component, record['offsetM'], record['tailMADM'],
                    datetime.fromisoformat(record['startUTC'].replace('Z', '+00:00')).replace(tzinfo=None),
                    datetime.fromisoformat(record['endUTC'].replace('Z', '+00:00')).replace(tzinfo=None), record['source']])

template = Path(TASK['templatePath'])
template_digest = hashlib.sha256(template.read_bytes()).hexdigest()
project = arcpy.mp.ArcGISProject(str(template))
for item in list(project.listMaps())+list(project.listLayouts()):
    project.deleteItem(item)
project.defaultGeodatabase = str(gdb)
project.homeFolder = str(out)
map_ = project.createMap('LOS toward satellite — ERA5 corrected', 'MAP')
map_.spatialReference = sr
for layer in list(map_.listLayers()):
    map_.removeLayer(layer)
for raster in rasters:
    layer = map_.addDataFromPath(raster)
    layer.visible = raster == rasters[-1]
map_.addDataFromPath(sites)
time_map = project.createMap('SAR acquisition epochs — no gap interpolation', 'MAP')
time_map.spatialReference = sr
for layer in list(time_map.listLayers()):
    time_map.removeLayer(layer)
time_layer = time_map.addDataFromPath(epochs)
time_layer.enableTime('AcquiredUTC')
time_map.addTable(arcpy.mp.Table(offsets))
project_path = out/'deformation.aprx'
project.saveACopy(str(project_path))
assert hashlib.sha256(template.read_bytes()).hexdigest() == template_digest
withheld = [r['residualM'] for r in rows if r['role'] == 'withheld' and r['accepted']]
result = dict(status='native_outputs_created', epochs=dates,
    acquisitionUTC={d: acquisition[d].isoformat() for d in dates},
    grid=dict(epsg=epsg, width=series.shape[2], height=series.shape[1], x0=x0, y0=y0, dx=dx, dy=dy),
    validPixels=int(valid.sum()), noDataPixels=int((~valid).sum()), referenceStation=reference_name,
    referencePixel=[ref_row, ref_col], referenceDate=dates[0], stationCount=len(rows),
    sarEpochRows=len(rows)*len(dates), gnssComponentRows=sum(len(c) for r in rows for c in r['original']['events'].values()),
    comparisonDates=[dates[before], dates[after]], withheldCount=len(withheld),
    withheldRMSEM=float(np.sqrt(np.mean(np.array(withheld)**2))),
    withheldResidualsM={r['station']: r['residualM'] for r in rows if r['role'] == 'withheld'},
    mask='Original temporal-coherence mask AND water mask AND finite data; excluded pixels become NoData',
    direction='Meters toward satellite, not vertical displacement',
    temporalScope='Seven SAR acquisitions; two GNSS coseismic waveforms. The later SAR epoch includes postseismic motion.',
    uncertainty='GNSS tail MAD is descriptive dispersion, not independent-sample standard error; SAR errors remain unquantified.',
    gnssPositionAssumption=gnss['positionAssumption'],
    algorithm='MintPy 1.6.4 SBAS inversion plus supplied ERA5 differencing; no PS or raw-SLC processing claimed',
    sources=['10.5281/zenodo.11049257', '10.5281/zenodo.3366342'],
    sourceTemplateUnchanged=True)
(out/'manifest.json').write_text(json.dumps(result, indent=2), encoding='utf8')
RESULT = result
OUTPUTS = [str(project_path), str(out/'manifest.json'), sites, epochs, offsets]+rasters
