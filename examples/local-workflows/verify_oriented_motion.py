"""Independent pinhole-camera, MISB time/position and actual decoded-frame checks."""
from pathlib import Path
import csv
import json
import math
import numpy as np
from PIL import Image

out=Path(TASK['outputPath']);out.mkdir(parents=True,exist_ok=False)
case=Path(TASK['casePath']);gdb=case/'imagery.gdb'
controls=json.loads(Path(TASK['controlsPath']).read_text(encoding='utf8'))
assert 'ellipsoid' in controls['verticalContract'].lower()
photo_errors=[]
footprints={name:geometry for name,geometry in arcpy.da.SearchCursor(str(gdb/'CameraFootprints'),['Name','SHAPE@'])}
with arcpy.da.SearchCursor(str(gdb/'CameraControls'),['Name','CameraHeading','SHAPE@']) as cursor:
 for name,heading,geometry in cursor:
  index=int(name.rsplit('-',1)[1]);p=geometry.firstPoint
  assert p.X==500000+300*index and p.Y==4982950 and p.Z==100
  width=100*math.tan(math.radians(30));height=100*math.tan(math.radians(20))
  expected=[];h=math.radians(heading)
  for right,up in [(-width,height),(width,height),(width,-height),(-width,-height)]:
   expected.append([p.X+right*math.cos(h)+up*math.sin(h),p.Y-right*math.sin(h)+up*math.cos(h)])
  actual=[[v.X,v.Y] for v in list(footprints[name].getPart(0)) if v is not None]
  error=max(min(math.dist(q,v) for v in actual) for q in expected)
  assert error<.001,(name,error)
  photo_errors.append(error)
frames=case/'extracted';images=sorted(frames.glob('extracted_*.png'))
assert len(images)==30
with (frames/'frames-utf8.csv').open(newline='',encoding='utf-8-sig') as handle:frame_rows=list(csv.DictReader(handle))
assert len(frame_rows)==30
native_fields=['FrameTime','PrecisionTimeStampMicroseconds','SensorLongitude','SensorLatitude','SensorEllipsoidHeight','SHAPE@JSON']
native=list(arcpy.da.SearchCursor(str(gdb/'FlightPositions'),native_fields));assert len(native)==30
native.sort(key=lambda r:r[0])
time_errors=[];position_errors=[];pixel_errors=[]
for index,(row,image,frame) in enumerate(zip(native,images,frame_rows)):
 elapsed,stamp,lon,lat,height,geometry=row;truth=controls['rows'][index];point=json.loads(geometry)
 time_errors.append(abs(stamp-truth['timestamp']));assert stamp==truth['timestamp'] and elapsed==100*index
 error=max(abs(lon-truth['longitude']),abs(lat-truth['latitude']))
 assert error<1e-7 and abs(height-truth['altitude'])<.16,(index,error,height)
 assert abs(point['x']-lon)<1e-8 and abs(point['y']-lat)<1e-8 and point['spatialReference']['wkid']==4326
 assert int(frame['Precision Time Stamp'])==stamp and Path(frame['Raster']).resolve()==image.resolve()
 rgb=np.asarray(Image.open(image).convert('RGB'));assert rgb.shape==(360,640,3)
 ys,xs=np.where((rgb[:,:,0]>150)&(rgb[:,:,1]<100)&(rgb[:,:,2]<100))
 assert len(xs)>1000
 pixel_error=abs(xs.mean()-(35+12*index));assert pixel_error<.75,(index,xs.mean())
 pixel_errors.append(pixel_error);position_errors.append(error)
# Local WGS84 radii are sufficient here: curvature error over58m is <1mm.
latitude=math.radians(45.);a=6378137.;e2=6.6943799901413165e-3
prime=a/math.sqrt(1-e2*math.sin(latitude)**2)
meridian=a*(1-e2)/(1-e2*math.sin(latitude)**2)**1.5
east_scale=math.pi/180*prime*math.cos(latitude);north_scale=math.pi/180*meridian
corner_errors=[]
corner_fields=[v for i in range(1,5) for v in [f'CornerLongitudePoint{i}',f'CornerLatitudePoint{i}']]
for row in arcpy.da.SearchCursor(str(gdb/'FrameFootprintsFromMetadata'),['FrameTime']+corner_fields+['SHAPE@JSON']):
 index=round(row[0]/100);truth=controls['rows'][index]
 expected=[];width=100*math.tan(math.radians(30));height=100*math.tan(math.radians(20))
 for east,north in [(height,width),(height,-width),(-height,-width),(-height,width)]:
  expected.append([truth['longitude']+east/east_scale,truth['latitude']+north/north_scale])
 actual=[[row[j],row[j+1]] for j in range(1,9,2)]
 error=max(min(math.hypot((q[0]-v[0])*east_scale,(q[1]-v[1])*north_scale) for v in actual) for q in expected)
 assert error<.2,(index,error)
 geometry=json.loads(row[-1]);vertices=geometry['rings'][0]
 assert len(vertices)==5 and geometry['spatialReference']['wkid']==4326
 assert max(min(math.dist(q,v) for v in vertices) for q in actual)<1e-8
 corner_errors.append(error)
assert len(corner_errors)==30
aprx=arcpy.mp.ArcGISProject(TASK.get('projectPath',str(case/'imagery.aprx')))
layers=aprx.listMaps()[0].listLayers()
assert len(layers)==5 and all(not layer.isBroken for layer in layers)
assert 'FrameFootprintsFromMetadata' in [layer.name for layer in layers]
result={'status':'passed','photos':2,'frames':30,'maximumPhotoCornerErrorMetres':max(photo_errors),
 'maximumVideoCornerErrorMetres':max(corner_errors),'maximumTimeErrorMicroseconds':max(time_errors),
 'maximumSensorCoordinateErrorDegrees':max(position_errors),'maximumFrameTargetErrorPixels':max(pixel_errors),
 'verticalContract':controls['verticalContract'],'projectLayers':len(layers),
 'scope':'Synthetic calibrated cameras and native H264/MISB video. Not satellite orbital propagation or surveyed field accuracy.'}
(out/'verification.json').write_text(json.dumps(result,indent=2),encoding='utf8');RESULT=result;OUTPUTS=[str(out/'verification.json')]
