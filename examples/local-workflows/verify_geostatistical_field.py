"""Independent EBK3D holdout error, source disjointness and netCDF axes."""
from pathlib import Path
import json,math,numpy as np
from netCDF4 import Dataset
p=Path(TASK['inputRoot']);m=json.loads((p/'manifest.json').read_text(encoding='utf8'));g=p/'geostat.gdb'
assert len(m['trainIds'])==92 and len(m['holdoutIds'])==8;assert not set(m['trainIds'])&set(m['holdoutIds'])
names={f.name.lower():f.name for f in arcpy.ListFields(str(g/'validation'))}
pred=next((v for k,v in names.items() if k in ['predicted','prediction']),None);err=next((v for k,v in names.items() if k in ['error','errors']),None)
assert pred and err,names
rows=list(arcpy.da.SearchCursor(str(g/'validation'),['SampleID','SHAPE@XYZ','Signal',pred,err]));assert len(rows)==8
errors=[]
for sid,xyz,observed,predicted,native_error in rows:
 assert sid in m['holdoutIds'];x,y,z=xyz;truth=10+.02*(x-500000)+.03*(y-4000000)+.05*(z-100)
 assert abs(observed-truth)<1e-5
 error=predicted-truth;assert abs(error)<=m['holdoutMaxAbsTolerance'],(sid,error)
 assert abs(native_error-error)<1e-5 or abs(native_error+error)<1e-5,(native_error,error)
 errors.append(error)
with Dataset(p/'field.nc') as d:
 coords={n:np.asarray(v[:]) for n,v in d.variables.items() if len(v.dimensions)==1 and v.dimensions==(n,)}
 data={n:v for n,v in d.variables.items() if len(v.dimensions)==3}
 assert len(data)>=1 and len(coords)>=3,(list(d.variables),list(d.dimensions))
 descriptors={n:{'dims':v.dimensions,'shape':v.shape,'units':getattr(v,'units',None)} for n,v in d.variables.items()}
 assert any(np.ptp(a)>0 for a in coords.values())
 finite=sum(int(np.ma.count(v[:])) for v in data.values());assert finite>0
 # Exported XYZ and their unit/ordering metadata remain available for slicing.
 coordinate_metadata={n:{'first':float(a[0]),'last':float(a[-1]),'size':len(a)} for n,a in coords.items()}
 assert set(coords)=={'x','y','z'}
 assert np.array_equal(coords['x'],[500000,500010,500020,500030,500040]);assert np.array_equal(coords['y'],[4000000,4000010,4000020,4000030,4000040]);assert np.array_equal(coords['z'],[100,110,120,130])
 grid_error=0
 for variable in data.values():
  assert variable.dimensions==('z','y','x') and variable.units=='ppm'
  values=variable[:]
  for k,z in enumerate(coords['z']):
   for j,y in enumerate(coords['y']):
    for i,x in enumerate(coords['x']):
     truth=10+.02*(x-500000)+.03*(y-4000000)+.05*(z-100);diff=abs(float(values[k,j,i])-truth);assert diff<=m['holdoutMaxAbsTolerance'];grid_error=max(grid_error,diff)
RESULT={'status':'passed','withheld':len(rows),'maxAbsError':max(abs(v) for v in errors),'RMSE':math.sqrt(sum(v*v for v in errors)/len(errors)),'noTrainingHoldoutOverlap':True,'nativeCrossValidationRows':int(arcpy.management.GetCount(str(g/'cross_validation'))[0]),'netCDF':descriptors,'coordinates':coordinate_metadata,'gridCells':100,'gridMaxAbsErrorPPM':grid_error};OUTPUTS=[]
