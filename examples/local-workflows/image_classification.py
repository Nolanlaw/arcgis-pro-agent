"""Native supervised/SAM classification, segmentation and masked change controls."""
from pathlib import Path
import numpy as np,json,math
out=Path(TASK['outputPath']).resolve();out.mkdir(parents=True,exist_ok=False)
db=str(out/'classification.gdb');arcpy.management.CreateFileGDB(str(out),'classification.gdb');sr=arcpy.SpatialReference(26909)
labels=np.repeat(np.arange(1,4),4)[:,None]*np.ones((1,12),dtype=int)
spectra=np.array([[10,20,60,50,40,30],[30,40,20,60,80,20],[10,20,10,90,30,20]],dtype=np.float32)
multi=np.stack([spectra[labels-1,b] for b in range(6)]);multi[:,2,10]=-9999
def raster(name,a,nodata=-9999):
 p=str(out/name);r=arcpy.NumPyArrayToRaster(a,arcpy.Point(500000,4000000),10,10,nodata);r.save(p);arcpy.management.DefineProjection(p,sr);return p
ms=raster('six_bands.tif',multi)
train=str(Path(db)/'training');arcpy.management.CreateFeatureclass(db,'training','POLYGON',spatial_reference=sr);arcpy.management.AddFields(train,[['classname','TEXT','',30],['classvalue','LONG']])
with arcpy.da.InsertCursor(train,['SHAPE@','classname','classvalue']) as c:
 for i,name in enumerate(['iron_control','clay_control','vegetation_control']):
  ymin=4000000+(8-4*i)*10;ymax=ymin+40
  p=arcpy.Polygon(arcpy.Array([arcpy.Point(*xy) for xy in [(500000,ymin),(500050,ymin),(500050,ymax),(500000,ymax),(500000,ymin)]]),sr);c.insertRow([p,name,i+1])
arcpy.ia.TrainRandomTreesClassifier(ms,train,str(out/'forest.ecd'),max_num_trees=50,max_tree_depth=10,max_samples_per_class=100)
classified=arcpy.ia.ClassifyRaster(ms,str(out/'forest.ecd'));classified.save(str(out/'forest.tif'))
pred=arcpy.RasterToNumPyArray(str(out/'forest.tif'))
forest_ids=dict(arcpy.da.SearchCursor(str(out/'forest.tif'),['Value','Classvalue']))
hold=str(Path(db)/'withheld');arcpy.management.CreateFeatureclass(db,'withheld','POINT',spatial_reference=sr);arcpy.management.AddFields(hold,[['Classified','LONG'],['GrndTruth','LONG'],['Column0','LONG'],['Row0','LONG']])
with arcpy.da.InsertCursor(hold,['SHAPE@XY','Classified','GrndTruth','Column0','Row0']) as c:
 for row in range(12):
  for col in range(6,12):
   if (row,col)!=(2,10):c.insertRow([(500005+10*col,4000115-10*row),int(forest_ids[int(pred[row,col])]),int(labels[row,col]),col,row])
arcpy.ia.ComputeConfusionMatrix(hold,str(Path(db)/'confusion'))
rgb=raster('rgb.tif',np.maximum(multi[:3],0).astype('uint8'),0)
arcpy.gp.SegmentMeanShift_ia(rgb,str(out/'segments.tif'),20,10,2,'1 2 3')
nir=arcpy.management.MakeRasterLayer(ms,'nir_band',band_index='4').getOutput(0);red=arcpy.management.MakeRasterLayer(ms,'red_band',band_index='3').getOutput(0)
nir=arcpy.sa.Float('nir_band');red=arcpy.sa.Float('red_band');before=(nir-red)/(nir+red);after=(nir+10-red)/(nir+10+red)
before.save(str(out/'ndvi_before.tif'));after.save(str(out/'ndvi_after.tif'));(after-before).save(str(out/'ndvi_change.tif'))
waves=np.linspace(2000,2400,33);endmembers=np.array([.7-.3*np.exp(-.5*((waves-2200)/25)**2),.7-.3*np.exp(-.5*((waves-2325)/25)**2),np.full(33,.5)])
illum=np.linspace(.8,1.2,12)[None,:]*np.ones((12,1));hyper=np.stack([endmembers[labels-1,b]*illum for b in range(33)]).astype('float32');hyper[:,2,10]=-9999
hs=raster('hyperspectral_33.tif',hyper)
samples=str(Path(db)/'endmember_points');arcpy.management.CreateFeatureclass(db,'endmember_points','POINT',spatial_reference=sr);arcpy.management.AddFields(samples,[['classname','TEXT','',30],['classvalue','LONG']])
with arcpy.da.InsertCursor(samples,['SHAPE@XY','classname','classvalue']) as c:
 for i,name in enumerate(['absorption_2200nm','absorption_2325nm','flat']):c.insertRow([(500005,4000115-40*i),name,i+1])
sam=arcpy.ia.ClassifyRasterUsingSpectra(hs,samples,'SAM','.2',str(out/'sam_scores.tif'),str(out/'sam.ecd'));sam.save(str(out/'sam_classes.tif'))
arcpy.management.MakeRasterLayer(hs,'hyper_band_one',band_index='1')
arcpy.sa.Con(arcpy.sa.IsNull('hyper_band_one'),0,1).save(str(out/'valid_data_mask.tif'))
np.save(out/'illumination.npy',illum)
(out/'manifest.json').write_text(json.dumps({'CRS':26909,'bandOrder':['Blue','Green','Red','NIR','SWIR1','SWIR2'],'values':'Declared synthetic DN; no real-scene reflectance calibration claim','trainingColumns0':[0,4],'withheldColumns0':[6,11],'NoDataCellRowCol0':[2,10],'spectralWavelengthNM':waves.tolist(),'endmembers':'Analytic Gaussian absorptions2200/2325nm sigma25nm and flat. Multiplicative Lambertian illumination0.8..1.2; SAM should be invariant. Synthetic spectral controls are not field mineral identification.','changeDirection':'after minus before','confusionFields':[f.name for f in arcpy.ListFields(str(Path(db)/'confusion'))]},indent=2),encoding='utf8')
RESULT={'status':'created','withheld':71,'hyperspectralBands':33,'nativeTools':['RandomTrees','ComputeConfusionMatrix','SegmentMeanShift','ClassifyRasterUsingSpectra SAM','Raster algebra']};OUTPUTS=[str(out)]
