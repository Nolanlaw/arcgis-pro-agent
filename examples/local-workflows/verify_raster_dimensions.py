"""Independent array, CF calendar, saved function and affine holdout readback."""
from pathlib import Path
import json,hashlib,math,numpy as np
from netCDF4 import Dataset,num2date
p=Path(TASK['inputRoot']);m=json.loads((p/'manifest.json').read_text())
with Dataset(p/'analytic.nc') as d:
 assert d['signal'].dimensions==('time','depth','y','x');assert d['signal'].units=='nT';assert d['depth'].positive=='down';assert list(d['depth'][:])==[10,20]
 dates=[str(v)[:10] for v in num2date(d['time'][:],d['time'].units,d['time'].calendar)];assert dates==['2024-02-28','2024-02-29','2024-03-01']
 for ti,zi in m['netCDF']['selectedIndexPairs']:
  actual=arcpy.RasterToNumPyArray(str(p/('slice_%d_%d.tif'%(ti,zi))),nodata_to_value=-9999)
  expected=np.array([[1000*ti+100*zi+10*y+x for x in range(4)] for y in [2,1,0]],dtype='float32')
  if [ti,zi]==[1,1]:expected[1,2]=-9999
  assert np.array_equal(actual,expected),(ti,zi,actual,expected)
  r=arcpy.Raster(str(p/('slice_%d_%d.tif'%(ti,zi))));assert (r.width,r.height)==(4,3);assert abs(r.extent.XMin-500000)<1e-6;assert abs(r.extent.YMin-4000000)<1e-6
expected=np.array([[45,47,49,51],[25,27,29,31],[5,7,9,11]],dtype='float32')
assert np.array_equal(np.load(p/'virtual_samples.npy'),expected)
for name in ['function_saved.tif','function_reapplied.tif']:assert np.array_equal(arcpy.RasterToNumPyArray(str(p/name)),expected),name
rft=json.loads((p/'linear.rft.json').read_text(encoding='utf-8-sig'));assert 'x*2+5' in json.dumps(rft)
assert np.array_equal(arcpy.RasterToNumPyArray(str(p/'mosaic_saved.tif')),np.array([[20,21,22,23],[10,11,12,13],[0,1,2,3]]))
reg=arcpy.Raster(str(p/'registered.tif'));assert (reg.width,reg.height)==(10,10);assert reg.spatialReference.factoryCode==32614
raw=arcpy.RasterToNumPyArray(str(p/'scan_source.tif'));warped=arcpy.RasterToNumPyArray(reg);assert np.array_equal(raw,warped)
checks=[]
for x,y,ex,ey in m['independentCheckPoints']:
 # Recover each withheld cell from native georeferenced raster, not fit GCPs.
 col=int(x);row=9-int(y);value=int(raw[row,col]);rr,cc=np.argwhere(warped==value)[0]
 wx=reg.extent.XMin+(int(cc)+.5)*reg.meanCellWidth;wy=reg.extent.YMax-(int(rr)+.5)*reg.meanCellHeight
 error=math.hypot(wx-ex,wy-ey);assert error<=m['checkToleranceM'],error;checks.append(error)
for name,h in m['rawHashes'].items():assert hashlib.sha256((p/name).read_bytes()).hexdigest()==h
RESULT={'status':'passed','slicePixels':36,'axisOrder':'time-depth-y-x; native raster rows north→south','leapCalendar':dates,'depthPositive':'down','rasterFunctionParametersReapplied':True,'mosaicPixels':12,'holdoutErrorsM':checks,'sourceArraysUnchanged':True};OUTPUTS=[]
