"""Independent hand-calculated checks of the native spatial decision outputs."""
from pathlib import Path
import numpy as np

root = Path(TASK['inputRoot']).resolve()

def read(name, shape):
    path = str(root/(name+'.tif'))
    desc = arcpy.Describe(path)
    assert desc.spatialReference.factoryCode == 26909
    assert (desc.width,desc.height) == (shape[1],shape[0])
    assert desc.meanCellWidth == 10 and desc.meanCellHeight == 10
    assert desc.extent.XMin == 500000 and desc.extent.YMin == 4000000
    return arcpy.RasterToNumPyArray(path, nodata_to_value=-9999)

distance = read('distance',(3,9))
assert np.all(distance[[0,2],:] == -9999)
# Modern DistanceAccumulation uses the evaluated cell's slope/cost, not the
# legacy pairwise average. In this 1D corridor D[i]=D[i-1]+10*C[i].
# https://doc.esri.com/en/arcgis-pro/latest/tool-reference/spatial-analyst/distance-accumulation-algorithm.html
assert np.allclose(distance[1], [0,10,30,50,90,130,150,170,180], atol=1e-5)
path = read('optimal_path',(3,9))
assert np.all(path[[0,2],:] == -9999) and np.all(path[1] != -9999)
lines = list(arcpy.da.SearchCursor(str(root/'paths.gdb/optimal_path'), ['SHAPE@','PathCost']))
assert len(lines) == 1
geometry, cost = lines[0]
assert abs(geometry.length-80.0)<1e-5 and abs(cost-180.0)<1e-5
endpoints = {(round(geometry.firstPoint.X,6),round(geometry.firstPoint.Y,6)),(round(geometry.lastPoint.X,6),round(geometry.lastPoint.Y,6))}
assert endpoints == {(500005.0,4000015.0),(500085.0,4000015.0)}
blocked = read('blocked_distance',(3,9))
assert np.allclose(blocked[1,:4],[0,10,30,50],atol=1e-5)
assert np.all(blocked[1,4:] == -9999), 'Barrier must leave the destination unreachable'
assert np.array_equal(read('reclass_a',(3,3)), [[10,20,30],[10,20,30],[10,20,30]])
assert np.array_equal(read('reclass_b',(3,3)), [[30,20,10],[30,20,10],[30,20,10]])
weighted = read('weighted_before_mask',(3,3))
assert np.allclose(weighted, [[25,20,15],[25,20,15],[25,20,15]], atol=1e-6)
suitability = read('suitability',(3,3))
assert np.allclose(suitability, [[25,20,15],[25,-9999,15],[25,20,15]], atol=1e-6)
RESULT = {'status':'passed','distanceCellsVerified':27,'destinationCost':180.0,'pathLength':80.0,'blockedDestinationNoData':True,'suitabilityCellsVerified':9,'weights':[0.25,0.75],'prohibitedCellNoData':True,'crs':26909,'cellSize':10,'independentReopen':True}
OUTPUTS = []
