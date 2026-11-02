"""Independent readback of mixed-unit BIS sources and normalized elevation."""
from pathlib import Path
import hashlib
import json
import numpy as np

out = Path(TASK['outputPath'])
out.mkdir(parents=True, exist_ok=False)
case = Path(TASK['casePath'])
manifest = json.loads((case/'manifest.json').read_text(encoding='utf8'))
assert manifest['nativeVersion'] == '3.7'
catalog = {name: (unit, direction) for name, unit, direction in arcpy.da.SearchCursor(
    str(case/'bis.gdb/BisCatalog'), ['cd_itemname', 'VerticalUnits', 'Directionality'])}
assert catalog == {'depth_m_down': ('Meters', 'Positive Down'),
    'elevation_ft_up': ('Feet', 'Positive Up')}
assert all(hashlib.sha256(Path(v['path']).read_bytes()).hexdigest() == v['sha256'] for v in manifest['sources'])
native = arcpy.Raster(str(case/'bathymetry_m_positive_up.tif'))
array = arcpy.RasterToNumPyArray(native, nodata_to_value=-9999)
assert native.bandCount == 1 and array.shape == (20, 60)
assert native.spatialReference.factoryCode == 32611
assert native.meanCellWidth == native.meanCellHeight == 10
assert (native.extent.XMin, native.extent.YMin, native.extent.XMax, native.extent.YMax) == (500000, 4100000, 500600, 4100200)
expected = np.array([[-12-r/4-c/8 for c in range(20)] for r in range(20)], dtype=float)
errors = [float(np.max(np.abs(array[:, :20]-expected))),
    float(np.max(np.abs(array[:, 40:]-expected)))]
assert max(errors) < 2e-6, errors
assert np.all(array[:, 20:40] == -9999)
raw = arcpy.RasterToNumPyArray(str(case/'bis_raw_export.tif'), nodata_to_value=-9999)
raw_first = raw[0] if raw.ndim == 3 else raw
assert np.array_equal(raw_first[:, :20], -expected)
assert np.max(np.abs(raw_first[:, 40:]*.3048-expected)) < 2e-6
result = dict(status='passed', catalogRecords=2, mixedUnitsAndDirectionsPreserved=True,
    sourceFilesUnchanged=True, outputCRS=32611, outputCellSizeM=10,
    normalizedOutputBandCount=1, checkedElevationPixels=800, gapNoDataPixels=400,
    maximumNormalizationErrorM=max(errors), rawExportRequiresExplicitUnitConversion=True,
    verticalDatum='Analytic local depth datum; no tidal/ellipsoidal transformation claimed.',
    limitations='BIS unit/sign representative case only. S-57/S-100 and paper-chart production require their own acceptance.')
(out/'verification.json').write_text(json.dumps(result, indent=2), encoding='utf8')
RESULT = result
OUTPUTS = [str(out/'verification.json')]
