"""Reuse laspy/pyproj; native LASD class filters and DEM/DSM readback fixture."""
from pathlib import Path
import sys,json,hashlib,numpy as np
sys.path.insert(0,str(Path(TASK['libraryRoot']).resolve()))
import laspy,pyproj
out=Path(TASK['outputPath']).resolve();out.mkdir(parents=True,exist_ok=False)
header=laspy.LasHeader(point_format=6,version='1.4');header.scales=np.array([.001,.001,.001]);header.offsets=np.array([500000,4000000,0]);header.add_crs(pyproj.CRS.from_epsg(26909))
points=[]
for i in range(10):
 for j in range(10):
  x,y=500005+10*i,4000005+10*j;z=100+.1*i+.2*j;points.append((x,y,z,2))
  if 3<=i<=7 and 3<=j<=7:points.append((x,y,z+20,6))
for i in range(7):points.append((500005+i*10,4000005,200+i,7))
las=laspy.LasData(header);arr=np.array(points);las.x=arr[:,0];las.y=arr[:,1];las.z=arr[:,2];las.classification=arr[:,3].astype('uint8');las.return_number=np.ones(len(points),dtype='uint8');las.number_of_returns=np.ones(len(points),dtype='uint8')
source=out/'source.las';las.write(source);before=hashlib.sha256(source.read_bytes()).hexdigest()
sr=arcpy.SpatialReference(26909);arcpy.management.CreateLasDataset(str(source),str(out/'source.lasd'),compute_stats='COMPUTE_STATS',spatial_reference=sr)
arcpy.management.MakeLasDatasetLayer(str(out/'source.lasd'),'ground_las',class_code=[2]);arcpy.management.MakeLasDatasetLayer(str(out/'source.lasd'),'surface_las',class_code=[2,6])
snap=str(out/'reference.tif');arcpy.NumPyArrayToRaster(np.zeros((10,10),dtype='float32'),arcpy.Point(500000,4000000),10,10).save(snap);arcpy.management.DefineProjection(snap,sr)
arcpy.CheckOutExtension('3D')
with arcpy.EnvManager(snapRaster=snap,extent=snap,cellSize=10,outputCoordinateSystem=sr):
 arcpy.conversion.LasDatasetToRaster('ground_las',str(out/'dem.tif'),'ELEVATION','BINNING MINIMUM LINEAR','FLOAT','CELLSIZE',10,1)
 arcpy.conversion.LasDatasetToRaster('surface_las',str(out/'dsm.tif'),'ELEVATION','BINNING MAXIMUM LINEAR','FLOAT','CELLSIZE',10,1)
assert hashlib.sha256(source.read_bytes()).hexdigest()==before
manifest={'sourceHash':before,'crs':26909,'units':'projected metres, elevation positive up','classCounts':{'2':100,'6':25,'7':7},'LASVersion':'1.4','pointFormat':6,'DEMFilter':[2],'DSMFilter':[2,6],'noiseExcluded':[7],'sourceZRangeM':[100,206],'laspyVersion':laspy.__version__,'scope':'Known classified point cloud class/count/height transport; original LAS preserved','source':'laspy BSD, pyproj MIT, native CreateLasDataset/MakeLasDatasetLayer/LasDatasetToRaster'}
(out/'manifest.json').write_text(json.dumps(manifest,indent=2),encoding='utf8')
RESULT={'status':'created','points':len(points),'classCounts':manifest['classCounts'],'nativeGrids':[str(out/'dem.tif'),str(out/'dsm.tif')]};OUTPUTS=[str(out)]
