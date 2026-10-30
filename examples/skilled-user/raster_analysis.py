"""Deterministic ArcPy raster example. Run with worker.script TASK globals."""
from pathlib import Path
import json
import traceback
import netCDF4
import numpy as np

out = Path(TASK['outputPath'])
out.mkdir(parents=True, exist_ok=False)
report = {'status': 'running', 'outputs': []}
sr = arcpy.SpatialReference(26909)
try:
    with arcpy.EnvManager(overwriteOutput=False, outputCoordinateSystem=sr, cellSize=10):
        base = np.arange(1, 26, dtype=np.float32).reshape(5, 5)
        for name, values, x in [('base', base, 500000), ('east', base + 100, 500050)]:
            target = str(out / (name + '.tif'))
            arcpy.NumPyArrayToRaster(values, arcpy.Point(x, 6000000), 10, 10).save(target)
            arcpy.management.DefineProjection(target, sr)
            report['outputs'].append(target)
        raster = arcpy.Raster(str(out / 'base.tif'))
        for name, result in [('doubled', arcpy.sa.Plus(raster, raster)),
                             ('con', arcpy.sa.Con(raster > 13, 1, 0)),
                             ('focal_mean', arcpy.sa.FocalStatistics(raster,
                                 arcpy.sa.NbrRectangle(3, 3, 'CELL'), 'MEAN', 'DATA'))]:
            target = str(out / (name + '.tif'))
            result.save(target)
            report['outputs'].append(target)
        arcpy.management.MosaicToNewRaster([str(out / 'base.tif'), str(out / 'east.tif')],
            str(out), 'mosaic.tif', sr, '32_BIT_FLOAT', 10, 1, 'LAST', 'FIRST')
        report['outputs'].append(str(out / 'mosaic.tif'))
        nc_path = out / 'cube.nc'
        with netCDF4.Dataset(str(nc_path), 'w', format='NETCDF4') as ds:
            for name, size in [('time', 2), ('y', 3), ('x', 4)]:
                ds.createDimension(name, size)
            time = ds.createVariable('time', 'f8', ('time',))
            time.units = 'days since 2026-01-01 00:00:00'
            time.calendar = 'standard'
            time.standard_name = 'time'
            time[:] = [1, 2]
            for name, values in [('x', [500000, 500010, 500020, 500030]),
                                 ('y', [6000020, 6000010, 6000000])]:
                var = ds.createVariable(name, 'f8', (name,))
                var.standard_name = 'projection_' + name + '_coordinate'
                var.units = 'm'
                var[:] = values
            crs = ds.createVariable('crs', 'i4')
            crs.grid_mapping_name = 'transverse_mercator'
            crs.epsg_code = 'EPSG:26909'
            crs.esri_pe_string = sr.exportToString()
            crs.spatial_ref = sr.exportToString()
            for name, value in {'semi_major_axis': 6378137., 'inverse_flattening': 298.257222101,
                    'latitude_of_projection_origin': 0., 'longitude_of_central_meridian': -129.,
                    'scale_factor_at_central_meridian': .9996, 'false_easting': 500000.,
                    'false_northing': 0.}.items():
                setattr(crs, name, value)
            temperature = ds.createVariable('temperature', 'f4', ('time', 'y', 'x'), fill_value=-9999.)
            temperature.grid_mapping = 'crs'
            # MakeNetCDFRasterLayer reads this from the data variable, unlike voxel import.
            temperature.esri_pe_string = sr.exportToString()
            temperature.units = 'degC'
            temperature[0, :, :] = 10.
            temperature[1, :, :] = 20.
            ds.Conventions = 'CF-1.8'
        report['outputs'].append(str(nc_path))
        # Let Pro supply its own date representation for the CF time dimension.
        selected_time = arcpy.NetCDFFileProperties(str(nc_path)).getDimensionValue('time', 1)
        layer_name = 'skilled_user_time_slice'
        arcpy.md.MakeNetCDFRasterLayer(str(nc_path), 'temperature', 'x', 'y', layer_name,
            dimension_values=[['time', selected_time]], value_selection_method='BY_VALUE')
        assert arcpy.Describe(layer_name).spatialReference.factoryCode == 26909, 'CF CRS unresolved'
        arcpy.management.CopyRaster(layer_name, str(out / 'time1.tif'))
        arcpy.management.Delete(layer_name)
        report['outputs'].append(str(out / 'time1.tif'))
        report.update(status='succeeded', selected_time=str(selected_time))
except Exception:
    report.update(status='failed', error=traceback.format_exc())
    raise
finally:
    with (out / 'report.json').open('x', encoding='utf-8') as stream:
        json.dump(report, stream, indent=2)
RESULT = report

