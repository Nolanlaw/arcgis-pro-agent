"""Native SAM on the official georeferenced AVIRIS Cuprite/known-ROI sample.

Reuses GDAL for the documented rotated ENVI grid, ArcPy for classification,
geodatabase/confusion matrix and terrain algebra. External ROI labels are
held out spatially. Varnished tuff and silica are material classes, not five
claims of pure-mineral abundance. Raw tutorial data are not redistributed.
"""
from pathlib import Path
import hashlib
import json
import math
import re
import xml.etree.ElementTree as ET
import numpy as np
from matplotlib.path import Path as Ring
from osgeo import gdal

gdal.UseExceptions()
out = Path(TASK['outputPath'])
out.mkdir(parents=True, exist_ok=False)
source = Path(TASK['inputRoot'])
header = (source/'CupriteReflectance.hdr').read_text(encoding='utf8')
def vector(name, dtype):
    return np.array([dtype(v) for v in re.search(name+r'\s*=\s*\{(.*?)\}', header, re.S).group(1).split(',')])
wavelength = vector('wavelength', float)
good = vector('bbl', int)
selected = np.where((good == 1) & (wavelength >= 2048) & (wavelength <= 2400))[0]
assert len(selected) == 36 and int(good.sum()) == 170
original = source/'CupriteReflectance.dat'
raw_digest = hashlib.sha256(original.read_bytes()).hexdigest()
dataset = gdal.Open(str(original))
rotated_transform = dataset.GetGeoTransform()
assert abs(rotated_transform[2]) > 2 and dataset.RasterCount == 224
subset = gdal.Translate('', dataset, format='MEM', bandList=(selected+1).tolist())
cube_path = out/'SWIR_2048_2400nm.tif'
aligned = gdal.Warp(str(cube_path), subset, format='GTiff', dstSRS='EPSG:32611',
    xRes=15.5, yRes=15.5, resampleAlg='near', outputType=gdal.GDT_Float32,
    dstNodata=-9999, multithread=False)
cube = aligned.ReadAsArray()
gt = aligned.GetGeoTransform()
height, width = cube.shape[1:]
row_index, col_index = np.indices((height, width))
x = gt[0]+(col_index+.5)*gt[1]
y = gt[3]+(row_index+.5)*gt[5]
coordinates = np.column_stack([x.ravel(), y.ravel()])
valid = np.all(cube != -9999, axis=0) & np.all(np.isfinite(cube), axis=0) & (np.linalg.norm(cube, axis=0) > 0)
cube[:, ~valid] = -9999
for band in range(len(selected)):
    aligned.GetRasterBand(band+1).WriteArray(cube[band])
aligned.FlushCache()
aligned = subset = dataset = None
gdb = out/'alteration.gdb'
arcpy.management.CreateFileGDB(str(out), gdb.name)
sr = arcpy.SpatialReference(32611)
roi_fc = str(gdb/'PublishedMaterialROIs')
arcpy.management.CreateFeatureclass(str(gdb), 'PublishedMaterialROIs', 'POLYGON', spatial_reference=sr)
arcpy.management.AddFields(roi_fc, [['classname', 'TEXT', '', 40], ['classvalue', 'LONG'], ['PolygonIndex', 'LONG']])
endmember_fc = str(gdb/'TrainingEndmembers')
arcpy.management.CreateFeatureclass(str(gdb), 'TrainingEndmembers', 'POINT', spatial_reference=sr)
arcpy.management.AddFields(endmember_fc, [['classname', 'TEXT', '', 40], ['classvalue', 'LONG'], ['Row0', 'LONG'], ['Column0', 'LONG']])
holdout = []
classes = []
with arcpy.da.Editor(str(gdb)), \
     arcpy.da.InsertCursor(roi_fc, ['SHAPE@', 'classname', 'classvalue', 'PolygonIndex']) as roi_cursor, \
     arcpy.da.InsertCursor(endmember_fc, ['SHAPE@XY', 'classname', 'classvalue', 'Row0', 'Column0']) as end_cursor:
    for code, region in enumerate(ET.parse(source/'CupriteMineralROIs.xml').getroot().findall('Region'), 1):
        name = region.attrib['name']
        masks = []
        for index, polygon in enumerate(region.findall('./GeometryDef/Polygon')):
            vertices = np.fromstring(polygon.find('.//Coordinates').text, sep=' ').reshape(-1, 2)
            mask = Ring(vertices).contains_points(coordinates).reshape(height, width) & valid
            masks.append(mask)
            shape = arcpy.Polygon(arcpy.Array([arcpy.Point(*v) for v in vertices]), sr)
            roi_cursor.insertRow([shape, name, code, index])
        if len(masks) > 1:
            training = masks[0]
            testing = np.logical_or.reduce(masks[1:])
            split = 'whole published polygons held out'
        else:
            midpoint = (float(x[masks[0]].min())+float(x[masks[0]].max()))/2
            training = masks[0] & (x <= midpoint-15.5)
            testing = masks[0] & (x >= midpoint+15.5)
            split = 'published polygon split by a fixed 31m east-west gap'
        assert training.sum() >= 3 and testing.sum() >= 3, (name, training.sum(), testing.sum())
        train_rows, train_cols = np.where(training)
        spectra = cube[:, training].T.astype(float)
        mean = spectra.mean(axis=0)
        similarity = spectra@mean/(np.linalg.norm(spectra, axis=1)*np.linalg.norm(mean))
        index = int(np.argmax(similarity))
        rr, cc = int(train_rows[index]), int(train_cols[index])
        end_cursor.insertRow([(float(x[rr, cc]), float(y[rr, cc])), name, code, rr, cc])
        holdout.extend((int(r), int(c), code) for r, c in zip(*np.where(testing)))
        classes.append(dict(code=code, name=name, trainingPixels=int(training.sum()),
            withheldPixels=int(testing.sum()), endmemberRow=rr, endmemberColumn=cc, split=split))
arcpy.CheckOutExtension('ImageAnalyst')
with arcpy.EnvManager(processorType='CPU', parallelProcessingFactor='0', snapRaster=str(cube_path),
                      cellSize=15.5, extent=str(cube_path)):
    sam = arcpy.ia.ClassifyRasterUsingSpectra(str(cube_path), endmember_fc, 'SAM', '.2',
        str(out/'sam_scores.tif'), str(out/'sam.ecd'))
    sam.save(str(out/'sam_classes.tif'))
mapping = dict(arcpy.da.SearchCursor(str(out/'sam_classes.tif'), ['Value', 'Classvalue']))
predicted = arcpy.RasterToNumPyArray(str(out/'sam_classes.tif'), nodata_to_value=-9999)
held_fc = str(gdb/'WithheldPublishedLabels')
arcpy.management.CreateFeatureclass(str(gdb), 'WithheldPublishedLabels', 'POINT', spatial_reference=sr)
arcpy.management.AddFields(held_fc, [['Classified', 'LONG'], ['GrndTruth', 'LONG'], ['Row0', 'LONG'], ['Column0', 'LONG']])
with arcpy.da.InsertCursor(held_fc, ['SHAPE@XY', 'Classified', 'GrndTruth', 'Row0', 'Column0']) as cursor:
    for rr, cc, truth in holdout:
        cursor.insertRow([(float(x[rr, cc]), float(y[rr, cc])), int(mapping.get(int(predicted[rr, cc]), 0)), truth, rr, cc])
arcpy.ia.ComputeConfusionMatrix(held_fc, str(gdb/'NativeConfusion'))

# A separate declared analytic terrain control tests slope/aspect, correction
# direction and shadow masking. It is not a claim that the field cube's terrain
# illumination was independently measured or corrected.
arcpy.CheckOutExtension('Spatial')
terrain = out/'terrain-controls'
terrain.mkdir()
rr, cc = np.indices((20, 20))
rho = .35+.002*rr+.001*cc
sun_zenith, sun_azimuth = math.radians(30), math.radians(135)
for name, sx, sy in [('gentle', .1, .2), ('shadow', math.tan(math.radians(70))/math.sqrt(2), -math.tan(math.radians(70))/math.sqrt(2))]:
    dem = 100+sx*cc*10+sy*(19-rr)*10
    path = str(terrain/(name+'_dem.tif'))
    arcpy.NumPyArrayToRaster(dem.astype(np.float32), arcpy.Point(500000, 4100000), 10, 10).save(path)
    arcpy.management.DefineProjection(path, sr)
    slope = arcpy.sa.Slope(path, 'DEGREE', 1, 'PLANAR')*math.pi/180
    aspect = arcpy.sa.Aspect(path, 'PLANAR')*math.pi/180
    illumination = math.cos(sun_zenith)*arcpy.sa.Cos(slope)+math.sin(sun_zenith)*arcpy.sa.Sin(slope)*arcpy.sa.Cos(sun_azimuth-aspect)
    illumination.save(str(terrain/(name+'_illumination.tif')))
    analytic_slope = math.atan(math.hypot(sx, sy))
    analytic_aspect = math.atan2(-sx, -sy)
    analytic_illumination = math.cos(sun_zenith)*math.cos(analytic_slope)+math.sin(sun_zenith)*math.sin(analytic_slope)*math.cos(sun_azimuth-analytic_aspect)
    observed = rho*max(analytic_illumination, .01)/math.cos(sun_zenith)
    observed_path = str(terrain/(name+'_observed.tif'))
    arcpy.NumPyArrayToRaster(observed.astype(np.float32), arcpy.Point(500000, 4100000), 10, 10).save(observed_path)
    arcpy.management.DefineProjection(observed_path, sr)
    arcpy.sa.SetNull(illumination <= .15, arcpy.Raster(observed_path)*math.cos(sun_zenith)/illumination).save(str(terrain/(name+'_corrected.tif')))

project = arcpy.mp.ArcGISProject(TASK['templatePath'])
for item in list(project.listMaps())+list(project.listLayouts()):
    project.deleteItem(item)
project.defaultGeodatabase = str(gdb)
project.homeFolder = str(out)
for title, datasets in [('Cuprite known-material validation', [out/'sam_classes.tif', Path(roi_fc), Path(endmember_fc), Path(held_fc)]),
                        ('Analytic terrain correction controls', [terrain/'gentle_dem.tif', terrain/'gentle_corrected.tif'])]:
    map_ = project.createMap(title, 'MAP')
    map_.spatialReference = sr
    for layer in list(map_.listLayers()): map_.removeLayer(layer)
    for path in datasets: map_.addDataFromPath(str(path))
project.saveACopy(str(out/'alteration.aprx'))
assert hashlib.sha256(original.read_bytes()).hexdigest() == raw_digest
result = dict(status='native_outputs_created', source='NV5 official Hyperspectral tutorial; NASA/JPL-Caltech AVIRIS',
    sourceSHA256=raw_digest, originalBands=224, headerGoodBands=170, selectedBands0=selected.tolist(),
    wavelengthNM=wavelength[selected].tolist(), originalTransform=rotated_transform, gridTransform=gt,
    gridShape=[height, width], classes=classes, withheldCount=len(holdout), nativeClassMapping=mapping,
    reflectanceScale=10000, terrainControl='Analytic planes; cosine correction with illumination<=0.15 masked',
    scope='Published known-material ROIs with spatial holdouts; no independent new field survey or mineral-abundance claim',
    rawSourceUnchanged=True)
(out/'manifest.json').write_text(json.dumps(result, indent=2), encoding='utf8')
RESULT = result
OUTPUTS = [str(out/'manifest.json'), str(out/'alteration.aprx')]
