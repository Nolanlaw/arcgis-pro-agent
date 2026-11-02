"""Read native MF6 binary output independently and compare analytic head/flux and GIS."""
from pathlib import Path
import json,math,sys
sys.path.insert(0,str(Path(TASK['libraryRoot']).resolve()))
import flopy,numpy as np
root=Path(TASK['inputRoot']).resolve();model=root/'model';m=json.loads((root/'manifest.json').read_text(encoding='utf8'))
head=flopy.utils.HeadFile(str(model/'linear.hds'),precision='double').get_data()
expected=np.broadcast_to(15-.1*np.arange(11),(2,3,11));error=float(np.max(np.abs(head-expected)));assert error<1e-8,error
budget=flopy.utils.CellBudgetFile(str(model/'linear.cbc'),precision='double');chd=budget.get_data(text='CHD')[0]
inflow=sum(float(q) for q in chd['q'] if q>0);outflow=-sum(float(q) for q in chd['q'] if q<0)
assert abs(inflow-18)<1e-7 and abs(outflow-18)<1e-7 and abs(inflow-outflow)<1e-8,(inflow,outflow)
rows=list(arcpy.da.SearchCursor(str(root/'groundwater.gdb/cells'),['Layer1','Row1','Column1','HeadM','K_M_Day','SHAPE@']))
assert len(rows)==66
for k,r,c,h,cond,geom in rows:
 assert abs(h-head[k-1,r-1,c-1])<1e-10 and cond==k
 assert math.dist((geom.centroid.X,geom.centroid.Y),(500005+10*(c-1),4000050-20*(r-1)))<1e-6
 assert abs(geom.extent.ZMin-(25-10*k))<1e-6 and abs(geom.area-200)<1e-6
for k in range(2):
 p=str(root/('head_layer%d.tif'%(k+1)));ras=arcpy.Raster(p);a=arcpy.RasterToNumPyArray(ras)
 assert a.shape==(3,11) and np.max(np.abs(a-head[k]))<1e-8
 assert ras.spatialReference.factoryCode==26909 and ras.meanCellWidth==10 and ras.meanCellHeight==20
assert 'Normal termination' in (root/'solver.log').read_text(encoding='utf8')
RESULT={'status':'passed','binaryHeadCells':66,'maxHeadErrorM':error,'inflowM3Day':inflow,'outflowM3Day':outflow,'budgetImbalanceM3Day':inflow-outflow,'nativeGISCellsAndLayerIndicesCorrect':True,'rastersNorthSouthAndCRSCorrect':True};OUTPUTS=[]
