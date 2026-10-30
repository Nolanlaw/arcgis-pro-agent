"""Read pixels and georeferencing independently; never rerun the creating tools."""
from pathlib import Path
import json
import traceback
import netCDF4
import numpy as np

root = Path(TASK['inputs']['root'])
report = {'status': 'running', 'checks': []}
def check(name, condition, **facts):
    report['checks'].append({'name': name, 'passed': bool(condition), **facts})
    assert condition, (name, facts)

def read(name, expected_shape, expected_extent):
    path = str(root / (name + '.tif'))
    data = arcpy.RasterToNumPyArray(path)
    raster = arcpy.Raster(path)
    ext = raster.extent
    extent = [ext.XMin, ext.YMin, ext.XMax, ext.YMax]
    check(name + '-schema', data.shape == expected_shape and raster.spatialReference.factoryCode == 26909
        and abs(raster.meanCellWidth - 10) < 1e-8 and abs(raster.meanCellHeight - 10) < 1e-8
        and np.allclose(extent, expected_extent, atol=1e-6, rtol=0), shape=list(data.shape),
        wkid=raster.spatialReference.factoryCode, extent=extent)
    return data

try:
    expected = np.arange(1, 26, dtype=np.float32).reshape(5, 5)
    extent = [500000, 6000000, 500050, 6000050]
    for name, values in [('base', expected), ('doubled', expected * 2),
                          ('con', (expected > 13).astype(np.int32))]:
        data = read(name, (5, 5), extent)
        check(name + '-pixels', np.array_equal(data, values), minimum=float(data.min()), maximum=float(data.max()))
    focal = read('focal_mean', (5, 5), extent)
    expected_focal = np.array([[4, 4.5, 5.5, 6.5, 7], [6.5, 7, 8, 9, 9.5],
        [11.5, 12, 13, 14, 14.5], [16.5, 17, 18, 19, 19.5], [19, 19.5, 20.5, 21.5, 22]])
    check('focal-pixels', np.allclose(focal, expected_focal, atol=1e-6, rtol=0),
        centre=float(focal[2, 2]), centre_left=float(focal[2, 1]), corner=float(focal[0, 0]))
    mosaic = read('mosaic', (5, 10), [500000, 6000000, 500100, 6000050])
    check('mosaic-pixels', np.array_equal(mosaic, np.concatenate([expected, expected + 100], axis=1)),
        west_first=float(mosaic[0, 0]), east_first=float(mosaic[0, 5]), east_last=float(mosaic[-1, -1]))
    with netCDF4.Dataset(str(root / 'cube.nc'), 'r') as cube:
        values = cube.variables['temperature'][:]
        check('netcdf-both-times', values.shape == (2, 3, 4) and np.all(values[0] == 10)
            and np.all(values[1] == 20), shape=list(values.shape), time_values=cube.variables['time'][:].tolist())
    time1 = read('time1', (3, 4), [499995, 5999995, 500035, 6000025])
    check('netcdf-selected-time', np.all(time1 == 20), value=float(time1[0, 0]))
    report['status'] = 'passed'
except Exception:
    report.update(status='failed', error=traceback.format_exc())
    raise
finally:
    with Path(TASK['outputPath']).open('x', encoding='utf-8') as stream:
        json.dump(report, stream, indent=2)
RESULT = report

