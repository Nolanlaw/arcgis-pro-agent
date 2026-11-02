"""Native public Earth Search STAC query and bounded64-pixel COG window."""
from pathlib import Path
import json,requests,math,numpy as np
out=Path(TASK['outputPath']).resolve();out.mkdir(parents=True,exist_ok=False)
api='https://earth-search.aws.element84.com/v1';query={'collections':['sentinel-2-l2a'],'bbox':[-105.001,40,-105,40.001],'datetime':'2024-06-01T00:00:00Z/2024-06-10T23:59:59Z','limit':100}
response=requests.post(api+'/search',json=query,timeout=60);response.raise_for_status();search=response.json();features=search['features'];assert 0<len(features)<=20
(out/'search-response.json').write_text(json.dumps(search,indent=2),encoding='utf8')
arcpy.CheckOutExtension('ImageAnalyst')
rc=arcpy.ia.RasterCollection.fromSTACAPI(api,query,{'Name':'id','StdTime':'datetime','Spatial Reference':'proj:epsg','Extent':'bbox'},request_method='POST',request_params={'timeout':60},context={'assetManagement':['red'],'processingTemplate':None})
ids=list(rc.getFieldValues('Name'));assert sorted(ids)==sorted(f['id'] for f in features),(ids,[f['id'] for f in features])
first=list(rc)[0];r=first['Raster'];item=next(f for f in features if f['id']==first['Name']);assert r.bandCount==1
xy=arcpy.PointGeometry(arcpy.Point(-105.0005,40.0005),arcpy.SpatialReference(4326)).projectAs(r.spatialReference).firstPoint
col=int((xy.X-r.extent.XMin)/r.meanCellWidth);row=int((r.extent.YMax-xy.Y)/r.meanCellHeight)
x=r.extent.XMin+col*r.meanCellWidth;y=r.extent.YMax-(row+8)*r.meanCellHeight
samples=arcpy.RasterToNumPyArray(r,arcpy.Point(x,y),8,8,nodata_to_value=0);assert samples.shape==(8,8),samples.shape
np.save(out/'native_red_samples.npy',samples)
copy=arcpy.NumPyArrayToRaster(samples,arcpy.Point(x,y),r.meanCellWidth,r.meanCellHeight,0);copy.save(str(out/'red_subset.tif'));arcpy.management.DefineProjection(str(out/'red_subset.tif'),r.spatialReference)
manifest={'api':api,'query':query,'ids':ids,'selectedItem':item['id'],'asset':item['assets']['red'],'epsg':r.spatialReference.factoryCode,'bandCount':r.bandCount,'nativeNoData':r.noDataValue,'window':{'col':col,'row':row,'width':8,'height':8,'lowerLeft':[x,y]},'nativeExtent':[r.extent.XMin,r.extent.YMin,r.extent.XMax,r.extent.YMax],'cellM':[r.meanCellWidth,r.meanCellHeight],'processingTemplate':None,'scope':'Public fixed historical spatiotemporal query; only64 native pixels saved; no login or full scene download requested'}
(out/'manifest.json').write_text(json.dumps(manifest,indent=2,default=str),encoding='utf8')
RESULT={'status':'created','items':len(ids),'selected':item['id'],'pixels':64,'crs':manifest['epsg']};OUTPUTS=[str(out)]
