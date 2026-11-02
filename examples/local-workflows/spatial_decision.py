"""Native distance, optimal path, reclassification and weighted suitability case."""
from pathlib import Path
import numpy as np

out = Path(TASK['outputPath']).resolve()
out.mkdir(parents=True, exist_ok=False)
sr = arcpy.SpatialReference(26909)
origin = arcpy.Point(500000, 4000000)
nodata = -9999

def raster(name, values):
    target = str(out / (name + '.tif'))
    item = arcpy.NumPyArrayToRaster(np.asarray(values), origin, 10, 10, nodata)
    item.save(target)
    arcpy.management.DefineProjection(target, sr)
    return target

costs = np.full((3, 9), nodata, dtype=np.float64)
costs[1] = [1, 1, 2, 2, 4, 4, 2, 2, 1]
cost = raster('cost', costs)
source = np.full((3, 9), nodata, dtype=np.int32)
source[1, 0] = 1
sources = raster('source', source)
destination = np.full((3, 9), nodata, dtype=np.int32)
destination[1, 8] = 9
destinations = raster('destination', destination)
arcpy.management.CreateFileGDB(str(out), 'paths.gdb')
distance, back = str(out/'distance.tif'), str(out/'back_direction.tif')
path_raster, path_line = str(out/'optimal_path.tif'), str(out/'paths.gdb/optimal_path')
with arcpy.EnvManager(parallelProcessingFactor='1', extent=cost, snapRaster=cost, cellSize=10, outputCoordinateSystem=sr):
    arcpy.sa.DistanceAccumulation(sources, in_cost_raster=cost, out_back_direction_raster=back).save(distance)
    arcpy.sa.OptimalPathAsRaster(destinations, distance, back, 'Value', 'BEST_SINGLE').save(path_raster)
    arcpy.sa.OptimalPathAsLine(destinations, distance, back, path_line, 'Value', 'BEST_SINGLE')
    blocked_values = costs.copy()
    blocked_values[1, 4] = nodata
    blocked_cost = raster('blocked_cost', blocked_values)
    arcpy.sa.DistanceAccumulation(sources, in_cost_raster=blocked_cost).save(str(out/'blocked_distance.tif'))

criterion_a = raster('criterion_a', np.tile(np.array([1,2,3], dtype=np.int32), (3,1)))
criterion_b = raster('criterion_b', np.tile(np.array([3,2,1], dtype=np.int32), (3,1)))
mask_values = np.zeros((3,3), dtype=np.int32)
mask_values[1,1] = 1
prohibited = raster('prohibited', mask_values)
with arcpy.EnvManager(parallelProcessingFactor='1', extent=criterion_a, snapRaster=criterion_a, cellSize=10, outputCoordinateSystem=sr):
    a = arcpy.sa.Reclassify(criterion_a, 'Value', arcpy.sa.RemapValue([[1,10],[2,20],[3,30]]), 'NODATA')
    b = arcpy.sa.Reclassify(criterion_b, 'Value', arcpy.sa.RemapValue([[1,10],[2,20],[3,30]]), 'NODATA')
    a_path, b_path = str(out/'reclass_a.tif'), str(out/'reclass_b.tif')
    a.save(a_path)
    b.save(b_path)
    weighted = arcpy.sa.WeightedSum(arcpy.sa.WSTable([[a_path,'VALUE',0.25],[b_path,'VALUE',0.75]]))
    weighted.save(str(out/'weighted_before_mask.tif'))
    arcpy.sa.SetNull(prohibited, weighted, 'VALUE = 1').save(str(out/'suitability.tif'))
RESULT = {'distance':distance,'optimalPath':path_line,'suitability':str(out/'suitability.tif'),'tools':['DistanceAccumulation','OptimalPathAsRaster','OptimalPathAsLine','Reclassify','WeightedSum','SetNull'],'verification':'Independent literal expectations are in verify_spatial_decision.py'}
OUTPUTS = [distance, back, path_raster, path_line, str(out/'blocked_distance.tif'), str(out/'suitability.tif')]
