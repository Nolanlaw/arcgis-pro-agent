"""Native BIS unit/sign controls without modifying the installed schema.

Run with worker.script and a new outputPath. The analytic rasters deliberately
use different units and signs. BIS stores references to the source files, so
retain the inputs folder beside the resulting geodatabases.
"""
from pathlib import Path
import hashlib
import json
import numpy as np

out = Path(TASK['outputPath'])
out.mkdir(parents=True, exist_ok=False)
inputs = out/'inputs'
inputs.mkdir()
proxy = out/'proxy'
proxy.mkdir()
sr = arcpy.SpatialReference(32611)
schema = Path(arcpy.GetInstallInfo()['InstallDir'])/'Resources/Bathymetry/BisCatalog_schema_MGDB.geodatabase/main.BisCatalog_schema'
if not arcpy.Exists(str(schema)):
    raise RuntimeError('The installed ArcGIS Bathymetry BIS catalog template is required.')
gdb, delivery = out/'bis.gdb', out/'products.gdb'
arcpy.management.CreateFileGDB(str(out), gdb.name)
arcpy.management.CreateFileGDB(str(out), delivery.name)
arcpy.bathymetry.CreateBIS(str(gdb), str(schema), str(proxy), sr)
row, col = np.indices((20, 20))
depth_m = (12+row*.25+col*.125).astype(np.float32)
sources = []
with arcpy.EnvManager(parallelProcessingFactor='0', pyramid='NONE'):
    for name, values, units, direction, x in [
        ('depth_m_down', depth_m, 'METERS', 'POSITIVE_DOWN', 500000),
        ('elevation_ft_up', -depth_m/np.float32(.3048), 'FEET', 'POSITIVE_UP', 500400),
    ]:
        target = inputs/(name+'.tif')
        raster = arcpy.NumPyArrayToRaster(values, arcpy.Point(x, 4100000), 10, 10)
        raster.save(str(target))
        arcpy.management.DefineProjection(str(target), sr)
        digest = hashlib.sha256(target.read_bytes()).hexdigest()
        arcpy.bathymetry.AddDataToBIS(str(gdb), [str(target)],
            input_types=['RASTER_DATASET'], footprint_type='ENVELOPE',
            vertical_units=units, directionality=direction,
            update_overviews='NOT_UPDATE_OVERVIEWS')
        sources.append(dict(path=str(target), sha256=digest, units=units,
            direction=direction, minimum=float(values.min()), maximum=float(values.max())))
    mosaic = str(delivery/'Bathymetry')
    arcpy.bathymetry.BISToMosaicDataset(str(gdb), mosaic, sr, create_overviews='NO_OVERVIEWS')
    arcpy.management.CopyRaster(mosaic, str(out/'bis_raw_export.tif'), pixel_type='32_BIT_FLOAT')
    # A BIS catalogs units and direction; exporting its raw mosaic does not
    # promise that mixed inputs have already been converted to one convention.
    # Convert each source from the catalog metadata before combining elevations.
    metadata = {name: (unit, direction) for name, unit, direction in arcpy.da.SearchCursor(
        str(gdb/'BisCatalog'), ['cd_itemname', 'VerticalUnits', 'Directionality'])}
    factors = {'Meters': 1.0, 'Feet': .3048, 'US Survey Feet': 1200/3937, 'Fathoms': 1.8288}
    normalized = []
    for source in sources:
        path = Path(source['path'])
        unit, direction = metadata[path.stem]
        if direction not in ['Positive Up', 'Positive Down']:
            raise ValueError('Unrecognized BIS directionality: '+str(direction))
        factor = factors[unit] * (-1 if direction == 'Positive Down' else 1)
        converted = inputs/(path.stem+'_m_up.tif')
        (arcpy.Raster(str(path))*factor).save(str(converted))
        normalized.append(str(converted))
    arcpy.management.MosaicToNewRaster(normalized, str(out), 'bathymetry_m_positive_up.tif',
        coordinate_system_for_the_raster=sr, pixel_type='32_BIT_FLOAT',
        cellsize=10, number_of_bands=1, mosaic_method='LAST')
assert all(hashlib.sha256(Path(v['path']).read_bytes()).hexdigest() == v['sha256'] for v in sources)
result = dict(status='native_outputs_created', bis=str(gdb), mosaic=mosaic,
    nativeVersion=arcpy.GetInstallInfo()['Version'], schema=str(schema),
    coordinateSystem=sr.factoryCode, sources=sources,
    verticalDatum='Analytic local depth datum only; no invented tidal/ellipsoidal transformation.',
    sourceFilesUnchanged=True)
(out/'manifest.json').write_text(json.dumps(result, indent=2), encoding='utf8')
RESULT = result
OUTPUTS = [str(out/'manifest.json'), str(gdb), mosaic, str(out/'bathymetry_m_positive_up.tif')]
