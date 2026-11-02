"""Independent native attributes, CF axes/missingness and exported contour plane."""
from pathlib import Path
from netCDF4 import Dataset
import numpy as np,json,hashlib,datetime,sys
r=Path(TASK['inputRoot']).resolve();m=json.loads((r/'manifest.json').read_text(encoding='utf8'))
assert hashlib.sha256((r/'controls.nc').read_bytes()).hexdigest()==m['sourceSHA256']
rows=sorted(arcpy.da.SearchCursor(str(r/'controls.gdb/events'),['ControlID','WhenUTC','DepthM']))
assert len(rows)==4
date_error=max(abs((t-(datetime.datetime(2024,2,29,12)+datetime.timedelta(seconds=10*i))).total_seconds()) for i,(_,t,_) in enumerate(rows))
assert date_error<0.001,rows  # FileGDB DATE/OLE conversion, millisecond contract.
for i,(identity,t,depth) in enumerate(rows):assert identity==i+1 and depth==i*10,rows
with Dataset(str(r/'controls.nc')) as ds:
 assert ds['scalar'].dimensions==('z','y','x')
 assert ds['scalar'].shape==(4,4,5)
 assert np.array_equal(ds['x'][:],np.arange(5)*10+500005) and np.array_equal(ds['y'][:],np.arange(4)*20+4000005) and np.array_equal(ds['z'][:],np.arange(4)*5)
 data=ds['scalar'][:];assert np.ma.getmaskarray(data).sum()==1 and data.mask[2,1,3]
 for k in range(4):
  for j in range(4):
   for i in range(5):
    if (k,j,i)!=(2,1,3):assert data[k,j,i]==10*i+40*j+15*k and ds['unit'][k,j,i]==(1 if 10*i+40*j+15*k<90 else 2)
lf=arcpy.mp.LayerFile(str(r/'voxels.lyrx'));assert len(lf.listLayers())==1 and not lf.listLayers()[0].isBroken
p=arcpy.mp.ArcGISProject(str(r/'temporal.aprx'));ly=p.listMaps('Temporal controls')[0].listLayers()[0];cim=ly.getDefinition('V3')
assert ly.isTimeEnabled and cim.featureTable.rangeDefinitions[0].fieldName=='DepthM' and cim.featureTable.activeRangeName=='Depth'
if TASK.get('libraryRoot'):sys.path.insert(0,TASK['libraryRoot'])
import pyvista as pv
surface=pv.read(str(r/'scalar90.vtp'));pts=surface.points
residual=pts[:,0]-500005+2*(pts[:,1]-4000005)+3*pts[:,2]-90
assert len(pts)>0 and float(np.max(np.abs(residual)))<1e-5
RESULT={'status':'passed','UTCDateMaxRoundtripErrorSeconds':date_error,'CFDimensionsZYX':[4,4,5],'spacingXYZ':[10,20,5],'validVoxels':79,'missingVoxels':1,'categoricalValuesChecked':79,'contourVertices':len(pts),'contourPlaneMaxError':float(np.max(np.abs(residual))),'nativeTimeAndRangeReopened':True,'sourceHashUnchanged':True};OUTPUTS=[]
