"""Independent affine/nearest-neighbour, spectral-vector and field-label checks."""
from pathlib import Path
import hashlib
import json
import math
import re
import xml.etree.ElementTree as ET
import numpy as np
from scipy.spatial import cKDTree
from osgeo import gdal, ogr, osr

out = Path(TASK['outputPath'])
out.mkdir(parents=True, exist_ok=False)
case = Path(TASK['casePath'])
source = Path(TASK['inputRoot'])
manifest = json.loads((case/'manifest.json').read_text(encoding='utf8'))
header = (source/'CupriteReflectance.hdr').read_text(encoding='utf8')
wave = np.fromstring(re.search(r'wavelength\s*=\s*\{(.*?)\}', header, re.S).group(1), sep=',')
bbl = np.fromstring(re.search(r'bbl\s*=\s*\{(.*?)\}', header, re.S).group(1), sep=',', dtype=int)
bands = np.flatnonzero((bbl == 1) & (wave >= 2048) & (wave <= 2400))
assert len(bands) == 36 and bands.tolist() == manifest['selectedBands0'] and bbl.sum() == 170
assert hashlib.sha256((source/'CupriteReflectance.dat').read_bytes()).hexdigest() == '4cd54e7ef001bb7bcacde51712d2d1d69a338893403303f7d1d1e0da98eb1666'
raw = np.memmap(source/'CupriteReflectance.dat', dtype='<i2', mode='r', shape=(522, 224, 601))
cube = arcpy.RasterToNumPyArray(str(case/'SWIR_2048_2400nm.tif'), nodata_to_value=-9999)
height, width = cube.shape[1:]
desc = arcpy.Raster(str(case/'SWIR_2048_2400nm.tif'))
assert desc.spatialReference.factoryCode == 32611 and desc.meanCellWidth == 15.5
rr, cc = np.indices((height, width))
x = desc.extent.XMin+(cc+.5)*15.5
y = desc.extent.YMax-(rr+.5)*15.5
# The published ENVI map info rotates the acquisition grid ten degrees. Do
# not treat it as an unrotated array or assign invented coordinates.
angle = math.radians(10)
ax, bx, ay, by = 15.5*math.cos(angle), 15.5*math.sin(angle), 15.5*math.sin(angle), -15.5*math.cos(angle)
determinant = ax*by-bx*ay
u = ((x-478277.713)*by-(y-4159251.903)*bx)/determinant
v = (-(x-478277.713)*ay+(y-4159251.903)*ax)/determinant
in_bounds = (u >= 0) & (u < 601) & (v >= 0) & (v < 522)
source_row, source_col = np.floor(v).astype(int), np.floor(u).astype(int)
expected = np.full(cube.shape, -9999, dtype=np.float32)
for index, band in enumerate(bands):
    expected[index, in_bounds] = raw[source_row[in_bounds], band, source_col[in_bounds]]
valid = in_bounds & (np.linalg.norm(expected, axis=0) > 0)
expected[:, ~valid] = -9999
assert np.array_equal(cube, expected), int(np.count_nonzero(cube != expected))

regions = list(ET.parse(source/'CupriteMineralROIs.xml').getroot().findall('Region'))
def polygon_mask(vertices):
    # OGR/GDAL centre-cell rasterization independently checks the producer's
    # matplotlib point-in-polygon selection, without adding a Pro dependency.
    spatial = osr.SpatialReference()
    spatial.ImportFromEPSG(32611)
    vector = ogr.GetDriverByName('Memory').CreateDataSource('')
    layer = vector.CreateLayer('roi', spatial, ogr.wkbPolygon)
    ring = ogr.Geometry(ogr.wkbLinearRing)
    for px, py in vertices: ring.AddPoint(float(px), float(py))
    polygon = ogr.Geometry(ogr.wkbPolygon)
    polygon.AddGeometry(ring)
    feature = ogr.Feature(layer.GetLayerDefn())
    feature.SetGeometry(polygon)
    layer.CreateFeature(feature)
    raster = gdal.GetDriverByName('MEM').Create('', width, height, 1, gdal.GDT_Byte)
    raster.SetGeoTransform((desc.extent.XMin, 15.5, 0, desc.extent.YMax, 0, -15.5))
    raster.SetProjection(spatial.ExportToWkt())
    assert gdal.RasterizeLayer(raster, [1], layer, burn_values=[1]) == 0
    return raster.ReadAsArray().astype(bool)
gdb = case/'alteration.gdb'
endpoints = {code: (row, col, name, xy) for name, code, row, col, xy in arcpy.da.SearchCursor(
    str(gdb/'TrainingEndmembers'), ['classname', 'classvalue', 'Row0', 'Column0', 'SHAPE@XY'])}
assert len(endpoints) == 5
held_expected = []
gaps = []
for code, region in enumerate(regions, 1):
    masks = []
    for polygon in region.findall('./GeometryDef/Polygon'):
        vertices = np.fromstring(polygon.find('.//Coordinates').text, sep=' ').reshape(-1, 2)
        masks.append(polygon_mask(vertices) & valid)
    if len(masks) > 1:
        train, held = masks[0], np.logical_or.reduce(masks[1:])
    else:
        midpoint = (x[masks[0]].max()+x[masks[0]].min())/2
        train, held = masks[0] & (x <= midpoint-15.5), masks[0] & (x >= midpoint+15.5)
    er, ec, name, xy = endpoints[code]
    assert name == region.attrib['name'] and train[er, ec] and not held[er, ec]
    assert math.dist(xy, (x[er, ec], y[er, ec])) < .0001
    distances = cKDTree(np.column_stack([x[train], y[train]])).query(np.column_stack([x[held], y[held]]))[0]
    gaps.append(float(distances.min()))
    assert gaps[-1] >= 31-1e-6
    held_expected.extend((int(row), int(col), code) for row, col in zip(*np.where(held)))
assert len(held_expected) == 251
references = np.array([cube[:, endpoints[i][0], endpoints[i][1]] for i in range(1, 6)], dtype=float)
spectra = cube[:, valid].astype(float)
# NumPy's explicit contraction avoids an optional threadpoolctl dependency in
# the stock Pro environment and does not dispatch a multithreaded BLAS GEMM.
cosine = np.einsum('ij,jk->ik', references, spectra, optimize=False)/(np.linalg.norm(references, axis=1)[:, None]*np.linalg.norm(spectra, axis=0)[None, :])
scores = arcpy.RasterToNumPyArray(str(case/'sam_scores.tif'), nodata_to_value=-9999)
assert scores.shape == (5, height, width)
score_error = float(np.max(np.abs(scores[:, valid]-(1+cosine)/2)))
assert score_error < 2e-6, score_error
assert np.all(scores[:, ~valid] == -9999)
predicted = np.full((height, width), -9999, dtype=int)
predicted[valid] = np.argmax(cosine, axis=0)+1
predicted[valid & (np.max(scores, axis=0) < (1+math.cos(.2))/2)] = 99
raw_classes = arcpy.RasterToNumPyArray(str(case/'sam_classes.tif'), nodata_to_value=-9999)
mapping = dict(arcpy.da.SearchCursor(str(case/'sam_classes.tif'), ['Value', 'Classvalue']))
semantic = np.full(raw_classes.shape, -9999, dtype=int)
for value, code in mapping.items(): semantic[raw_classes == value] = code
assert np.array_equal(semantic, predicted), int(np.count_nonzero(semantic != predicted))
held_native = list(arcpy.da.SearchCursor(str(gdb/'WithheldPublishedLabels'), ['Row0', 'Column0', 'GrndTruth', 'Classified']))
assert {(r, c, t) for r, c, t, p in held_native} == set(held_expected)
matrix = np.zeros((5, 5), dtype=int)
for row, col, truth, actual in held_native:
    assert actual == predicted[row, col] and actual in range(1, 6)
    matrix[actual-1, truth-1] += 1
native_matrix = {row[0]: row[1:] for row in arcpy.da.SearchCursor(str(gdb/'NativeConfusion'), ['ClassValue']+[f'C_{i}' for i in range(1, 6)])}
for code in range(1, 6):
    assert list(native_matrix[f'C_{code}']) == matrix[code-1].tolist()
accuracy = float(np.trace(matrix)/matrix.sum())
assert matrix.sum() == 251

terrain = case/'terrain-controls'
gentle = arcpy.RasterToNumPyArray(str(terrain/'gentle_corrected.tif'), nodata_to_value=-9999)
rho = .35+.002*np.indices((20, 20))[0]+.001*np.indices((20, 20))[1]
terrain_error = float(np.max(np.abs(gentle[1:-1, 1:-1]-rho[1:-1, 1:-1])))
assert terrain_error < 1e-5, terrain_error
illumination = arcpy.RasterToNumPyArray(str(terrain/'gentle_illumination.tif'), nodata_to_value=-9999)
gradient = np.array([.1, .2])
slope = math.atan(np.linalg.norm(gradient))
aspect = math.atan2(-gradient[0], -gradient[1])
expected_i = math.cos(math.radians(30))*math.cos(slope)+math.sin(math.radians(30))*math.sin(slope)*math.cos(math.radians(135)-aspect)
illumination_error = float(np.max(np.abs(illumination[1:-1, 1:-1]-expected_i)))
assert illumination_error < 1e-5
shadow = arcpy.RasterToNumPyArray(str(terrain/'shadow_corrected.tif'), nodata_to_value=-9999)
assert np.all(shadow[1:-1, 1:-1] == -9999)
project = arcpy.mp.ArcGISProject(str(case/'alteration.aprx'))
maps = project.listMaps()
layers = [layer for map_ in maps for layer in map_.listLayers()]
assert len(maps) == 2 and len(layers) == 6 and all(not layer.isBroken for layer in layers)
result = dict(status='passed', sourceRawShape=[224, 522, 601], nativeGridShape=[height, width],
    checkedSpectralValues=int(cube.size), affineNearestNeighbourExact=True, bands=36,
    validPixels=int(valid.sum()), maximumSAMScoreError=score_error,
    nativeClassesMatchIndependentDotProducts=True, minimumTrainingHoldoutSeparationM=min(gaps),
    withheldPublishedLabels=251, confusionRowsPredictedColumnsTruth=matrix.tolist(), observedAccuracy=accuracy,
    maximumTerrainCorrectionReflectanceError=terrain_error, maximumTerrainIlluminationError=illumination_error,
    shadowNoDataInteriorPixels=324, maps=2, layers=6,
    limitations='Known-material tutorial polygons, not a new independent field campaign. Terrain correction is a separate analytic control. Silica/tuff classes are not quantitative mineral abundances.')
(out/'verification.json').write_text(json.dumps(result, indent=2), encoding='utf8')
RESULT = result
OUTPUTS = [str(out/'verification.json')]
