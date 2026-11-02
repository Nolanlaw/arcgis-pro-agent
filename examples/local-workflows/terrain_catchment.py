"""Native terrain, D8 catchment, swath and explicit weighted flood screening.

Use a reviewed small public DEM; retain source provenance and sink treatment.
This screening index is dimensionless, not a shallow-water simulation.
"""
from pathlib import Path
import json
import numpy as np

out=Path(TASK['outputPath']).resolve();out.mkdir(parents=True,exist_ok=False)
source=Path(TASK['demPath']).resolve()
sr=arcpy.SpatialReference(32614)
arcpy.CheckOutExtension('Spatial')
arcpy.env.parallelProcessingFactor='1'
projected=str(out/'projected.tif')
arcpy.management.ProjectRaster(str(source),projected,sr,'BILINEAR',90)
full=arcpy.Raster(projected)
# Keep a documented central window, bounded independently of download size.
w,h=min(151,full.width),min(151,full.height)
cell=float(full.meanCellWidth)
ll=arcpy.Point(full.extent.XMin+((full.width-w)//2)*cell,full.extent.YMin+((full.height-h)//2)*cell)
arr=arcpy.RasterToNumPyArray(full,ll,w,h,nodata_to_value=-9999).astype('float64')
dem=str(out/'dem.tif');r=arcpy.NumPyArrayToRaster(arr,ll,cell,cell,-9999);r.save(dem)
arcpy.management.DefineProjection(dem,sr)
gdb=str(out/'terrain.gdb');arcpy.management.CreateFileGDB(str(out),'terrain.gdb')
with arcpy.EnvManager(snapRaster=dem,extent=dem,cellSize=cell,outputCoordinateSystem=sr,parallelProcessingFactor='1'):
    filled=arcpy.sa.Fill(dem);filled.save(str(out/'filled.tif'))
    direction=arcpy.sa.FlowDirection(filled,'NORMAL');direction.save(str(out/'direction.tif'))
    acc=arcpy.sa.FlowAccumulation(direction,None,'FLOAT','D8');acc.save(str(out/'accumulation.tif'))
    slope=arcpy.sa.Slope(filled,'DEGREE',1,'PLANAR');slope.save(str(out/'slope.tif'))
    arcpy.sa.Aspect(filled).save(str(out/'aspect.tif'))
    arcpy.sa.Hillshade(filled).save(str(out/'hillshade.tif'))
    arcpy.sa.Curvature(filled).save(str(out/'curvature.tif'))
    arcpy.sa.FocalStatistics(filled,arcpy.sa.NbrRectangle(3,3,'CELL'),'RANGE','DATA').save(str(out/'relief.tif'))
    values=arcpy.RasterToNumPyArray(acc,nodata_to_value=-9999)
    row,col=np.unravel_index(np.argmax(values),values.shape)
    outlet_values=np.full(values.shape,-9999,dtype='int32');outlet_values[row,col]=1
    outlet=arcpy.NumPyArrayToRaster(outlet_values,ll,cell,cell,-9999);outlet.save(str(out/'outlet.tif'))
    arcpy.management.DefineProjection(str(out/'outlet.tif'),sr)
    arcpy.sa.Watershed(direction,str(out/'outlet.tif'),'VALUE').save(str(out/'watershed.tif'))
    stream=arcpy.sa.SetNull(acc<max(5,float(values.max())*.02),1)
    stream.save(str(out/'stream.tif'))
    arcpy.sa.StreamOrder(stream,direction,'STRAHLER').save(str(out/'stream_order.tif'))
    arcpy.sa.StreamToFeature(stream,direction,str(Path(gdb)/'streams'),'NO_SIMPLIFY')
    arcpy.sa.SetNull(slope<=0,arcpy.sa.Ln((acc+1)*cell/arcpy.sa.Tan(slope*np.pi/180))).save(str(out/'twi.tif'))
    valid=arr[arr!=-9999];lo=float(valid.min());hi=float(valid.max())
    if hi<=lo:raise ValueError('DEM has no vertical relief')
    screening=.6*(hi-arcpy.Raster(dem))/(hi-lo)+.4*arcpy.sa.Ln(acc+1)/np.log(float(values.max())+1)
    screening.save(str(out/'flood_screening.tif'))
    # Along-map x chainage; each zone spans the full bounded y window.
    zones=np.broadcast_to(np.arange(w,dtype='int32')//20+1,(h,w)).copy()
    z=arcpy.NumPyArrayToRaster(zones,ll,cell,cell);z.save(str(out/'swath_zones.tif'))
    arcpy.management.DefineProjection(str(out/'swath_zones.tif'),sr)
    arcpy.sa.ZonalStatisticsAsTable(str(out/'swath_zones.tif'),'VALUE',dem,str(Path(gdb)/'swath'),'DATA','ALL')
    arcpy.management.AddField(str(Path(gdb)/'swath'),'ChainageM','DOUBLE')
    with arcpy.da.UpdateCursor(str(Path(gdb)/'swath'),['VALUE','ChainageM']) as rows:
        for v,m in rows:rows.updateRow([v,((v-1)*20+min(20,w-(v-1)*20)/2)*cell])
# A separate, exactly soluble step has its OWN extent and alignment. A stale
# DEM extent would exclude this geographically separate control completely.
with arcpy.EnvManager(snapRaster=None,extent=arcpy.Extent(500000,4000000,500200,4000120),cellSize=10,outputCoordinateSystem=sr):
    control=np.tile(np.repeat([100.,200.],10),(12,1))
    cr=arcpy.NumPyArrayToRaster(control,arcpy.Point(500000,4000000),10,10);cr.save(str(out/'step.tif'))
    arcpy.management.DefineProjection(str(out/'step.tif'),sr)
    cz=arcpy.NumPyArrayToRaster(np.tile(np.repeat([1,2],10),(12,1)).astype('int32'),arcpy.Point(500000,4000000),10,10)
    cz.save(str(out/'step_zones.tif'));arcpy.management.DefineProjection(str(out/'step_zones.tif'),sr)
    arcpy.sa.ZonalStatisticsAsTable(str(out/'step_zones.tif'),'VALUE',str(out/'step.tif'),str(Path(gdb)/'step_stats'),'DATA','ALL')
f=arcpy.RasterToNumPyArray(str(out/'filled.tif'),nodata_to_value=-9999)
mask=(arr!=-9999)&(f!=-9999)
manifest={'source':str(source),'sourceProvenance':str(source.parent/'provenance.json'),'sourceCRS':arcpy.Describe(str(source)).spatialReference.exportToString(),
 'outputWkid':32614,'cellSizeM':cell,'window':[w,h],'origin':[ll.X,ll.Y],'outletRowCol':[int(row),int(col)],
 'sinkTreatment':{'method':'Fill, all sinks in bounded window','raisedCellCount':int(np.count_nonzero(f[mask]>arr[mask]+1e-6)),'maxRaiseM':float((f[mask]-arr[mask]).max())},
 'hypsometricIntegral':float((valid.mean()-lo)/(hi-lo)),'swathZoneWidthCells':20,
 'floodScreening':{'weights':[.6,.4],'factors':['inverse relative elevation','log-normalized upstream cells'],'interpretation':'dimensionless screening; no SWE flow depth or inundation claim'},
 'boundary':'Clipped window boundaries truncate upstream area; D8/TWI is a topographic proxy, not measured recharge.'}
(out/'manifest.json').write_text(json.dumps(manifest,indent=2),encoding='utf-8')
RESULT=manifest;OUTPUTS=[dem,str(out/'filled.tif'),str(out/'watershed.tif'),str(Path(gdb)/'streams'),str(Path(gdb)/'swath'),str(out/'manifest.json')]
