"""Independent D8 graph, pixel derivatives, swath and weighting readback."""
from pathlib import Path
from collections import deque
import math
import json
import numpy as np

root=Path(TASK['inputRoot']).resolve()
def read(name):return arcpy.RasterToNumPyArray(str(root/(name+'.tif')),nodata_to_value=-9999).astype('float64')
dem,filled,direction,acc=map(read,['dem','filled','direction','accumulation'])
valid=dem!=-9999;h,w=dem.shape
assert (h,w)==filled.shape==direction.shape==acc.shape
assert np.all(filled[valid]>=dem[valid]-1e-6)
r=arcpy.Raster(str(root/'dem.tif'));cell=float(r.meanCellWidth)
assert r.spatialReference.factoryCode==32614 and cell==float(r.meanCellHeight)==90
offsets={1:(0,1),2:(1,1),4:(1,0),8:(1,-1),16:(0,-1),32:(-1,-1),64:(-1,0),128:(-1,1)}
next_node={};indegree=np.zeros((h,w),dtype='int32')
for i,j in np.argwhere(valid):
    offset=offsets.get(int(direction[i,j]))
    if offset:
        y,x=i+offset[0],j+offset[1]
        if 0<=y<h and 0<=x<w and valid[y,x]:next_node[(int(i),int(j))]=(int(y),int(x));indegree[y,x]+=1
expected=np.zeros((h,w));queue=deque(map(tuple,np.argwhere(valid&(indegree==0))));processed=0
while queue:
    node=queue.popleft();processed+=1
    target=next_node.get(node)
    if target:
        expected[target]+=expected[node]+1;indegree[target]-=1
        if indegree[target]==0:queue.append(target)
assert processed==int(valid.sum()),'D8 graph contains a cycle'
assert np.allclose(acc[valid],expected[valid],atol=.001)
outlet_array=read('outlet');outlet=tuple(np.argwhere(outlet_array==1)[0]);assert expected[outlet]==expected[valid].max()
belongs={outlet};reverse={}
for node,target in next_node.items():reverse.setdefault(target,[]).append(node)
queue=deque([outlet])
while queue:
    for node in reverse.get(queue.popleft(),[]):
        belongs.add(node);queue.append(node)
actual=read('watershed');assert set(map(tuple,np.argwhere(actual==1)))==belongs
# Horn's planar 3x3 gradient at all fully populated interior cells.
a,b,c=filled[:-2,:-2],filled[:-2,1:-1],filled[:-2,2:]
d,f=filled[1:-1,:-2],filled[1:-1,2:]
g,hg,k=filled[2:,:-2],filled[2:,1:-1],filled[2:,2:]
ok=(a!=-9999)&(b!=-9999)&(c!=-9999)&(d!=-9999)&(f!=-9999)&(g!=-9999)&(hg!=-9999)&(k!=-9999)
dx=((c+2*f+k)-(a+2*d+g))/(8*cell);dy=((g+2*hg+k)-(a+2*b+c))/(8*cell)
expected_slope=np.degrees(np.arctan(np.hypot(dx,dy)));slope=read('slope')
assert int(ok.sum())>10
assert np.max(np.abs(slope[1:-1,1:-1][ok]-expected_slope[ok]))<.002
twi=read('twi');m=valid&(slope>0)&(twi!=-9999)
assert np.allclose(twi[m],np.log((expected[m]+1)*cell/np.tan(np.radians(slope[m]))),atol=.0001)
flo=read('flood_screening');z=dem[valid]
score=.6*(z.max()-dem)/(z.max()-z.min())+.4*np.log(expected+1)/math.log(expected[valid].max()+1)
assert np.allclose(flo[valid],score[valid],atol=1e-5)
zones=read('swath_zones')
table=str(root/'terrain.gdb/swath')
for zone,count,minimum,maximum,mean,chainage in arcpy.da.SearchCursor(table,['VALUE','COUNT','MIN','MAX','MEAN','ChainageM']):
    v=dem[(zones==zone)&valid]
    assert count==len(v) and np.allclose([minimum,maximum,mean],[v.min(),v.max(),v.mean()],atol=.0001)
    assert chainage==((zone-1)*20+min(20,w-(zone-1)*20)/2)*cell
control=list(arcpy.da.SearchCursor(str(root/'terrain.gdb/step_stats'),['VALUE','COUNT','MIN','MAX','MEAN']))
assert sorted(control)==[(1,120,100.,100.,100.),(2,120,200.,200.,200.)],repr(control)
manifest=json.loads((root/'manifest.json').read_text(encoding='utf-8'))
assert abs(manifest['hypsometricIntegral']-(z.mean()-z.min())/(z.max()-z.min()))<1e-12
assert int(arcpy.management.GetCount(str(root/'terrain.gdb/streams'))[0])>0
RESULT={'status':'passed','cells':int(valid.sum()),'graphProcessed':processed,'watershedCells':len(belongs),'maxAccumulation':float(expected.max()),
 'maxSlopeErrorDegrees':float(np.max(np.abs(slope[1:-1,1:-1][ok]-expected_slope[ok]))),'controlZones':control,'hypsometricIntegral':manifest['hypsometricIntegral'],
 'screeningWeights':[.6,.4],'SWEClaim':False,'boundary':manifest['boundary']};OUTPUTS=[]
