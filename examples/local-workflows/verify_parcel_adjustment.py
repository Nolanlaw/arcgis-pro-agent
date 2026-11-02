"""Independent GRS80 distance/angle least squares versus native parcel results."""
from pathlib import Path
import json,math,sys
import numpy as np
from scipy.optimize import least_squares
sys.path.insert(0,TASK['pythonLibs'])
from pyproj import Transformer,Geod
root=Path(TASK['root']);db=str(root/'parcel.gdb');out=Path(TASK['outputPath']);out.mkdir(parents=True,exist_ok=False)
classes={}
for p,dirs,names in arcpy.da.Walk(db,datatype='FeatureClass'):
 for name in names:classes[name]=str(Path(p)/name)
points=classes['ControlFabric_点'];adjusted=classes['ControlFabric_校正点'];obs=classes['Lots线__L_'];adj_lines=classes['ControlFabric_校正线']
reference=arcpy.Describe(points).spatialReference;assert reference.factoryCode==26909
distance_tolerance=float(reference.XYTolerance);assert distance_tolerance==0.001
rows={str(gid).strip('{}').lower():{'oid':oid,'xy':xy,'fixed':fixed,'constraint':constraint,'controlX':x,'controlY':y} for oid,gid,xy,fixed,constraint,x,y in arcpy.da.SearchCursor(points,['OID@','GlobalID','SHAPE@XY','IsFixed','AdjustmentConstraint','X','Y'])};assert len(rows)==4
anchors=[r for r in rows.values() if r['fixed']==1];assert len(anchors)==2 and all(r['constraint']==2 for r in anchors)
anchors.sort(key=lambda r:r['xy'][0]);a,b=[r['xy'] for r in anchors];assert a==(500000.,4000000.) and b==(500100.,4000000.)
source_obs={key:{'id':str(gid).strip('{}').lower(),'direction':direction,'distance':distance} for key,gid,direction,distance in arcpy.da.SearchCursor(obs,['ControlKey','GlobalID','Direction','Distance'])}
assert [source_obs['L'+str(i)]['distance'] for i in range(1,5)]==[100.02,50.,100.,50.]
closure=[sum(r['distance']*math.sin(math.radians(r['direction'])) for r in source_obs.values()),sum(r['distance']*math.cos(math.radians(r['direction'])) for r in source_obs.values())]
np.testing.assert_allclose(closure,[0.02,0],atol=1e-10)
transform=Transformer.from_crs(26909,4269,always_xy=True);geod=Geod(ellps='GRS80')
def geometry(x):return np.array([[0.,0.],[100.,0.],x[:2],x[2:]])+np.array(a)
def residual(x):
 xy=geometry(x);lon,lat=transform.transform(xy[:,0],xy[:,1]);dist=[];angles=[]
 for i in range(4):
  j=(i+1)%4;k=(i-1)%4;forward,_,length=geod.inv(lon[i],lat[i],lon[j],lat[j]);backward,_,_=geod.inv(lon[i],lat[i],lon[k],lat[k])
  dist.append((length-source_obs['L'+str(i+1)]['distance'])/0.15)
  angle=(forward-backward)%360;difference=(angle-90+180)%360-180;angles.append(difference/(math.sqrt(2)*30/3600))
 return np.array(dist+angles)
def jacobian(x):
 columns=[]
 for i in range(4):
  shift=np.zeros(4);shift[i]=0.001;columns.append((residual(x+shift)-residual(x-shift))/0.002)
 return np.array(columns).T
solution=least_squares(residual,np.array([100.,50.,0.,50.]),jac=jacobian,xtol=1e-12,ftol=1e-12,gtol=1e-12,max_nfev=200);assert solution.success,solution.message
expected=geometry(solution.x);assert np.linalg.matrix_rank(jacobian(solution.x))==4
native_adjusted={str(gid).strip('{}').lower():{'xy':(x,y),'update':update} for gid,x,y,update in arcpy.da.SearchCursor(adjusted,['PointID','AdjustedX','AdjustedY','UpdateSource'])}
comparisons=[]
for gid,row in rows.items():
 if row['fixed']:continue
 index=2 if row['xy'][0]>500050 else 3;assert gid in native_adjusted
 independent_error=float(np.linalg.norm(np.array(native_adjusted[gid]['xy'])-expected[index]));assert independent_error<0.0005,(row,native_adjusted[gid],expected[index].tolist(),independent_error)
 apply_error=float(np.linalg.norm(np.array(row['xy'])-native_adjusted[gid]['xy']));assert apply_error<0.00015
 comparisons.append({'pointGlobalId':gid,'independentXY':expected[index].tolist(),'nativeAdjustedXY':native_adjusted[gid]['xy'],'appliedXY':row['xy'],'independentErrorM':independent_error,'nativeQuantizationErrorM':apply_error})
distance_rows={str(line).strip('{}').lower():(observed,adjusted_value,correction) for line,kind,observed,adjusted_value,correction in arcpy.da.SearchCursor(adj_lines,['LineID','MeasurementType','Measurement','AdjustedMeasurement','MeasurementCorrection']) if kind==2}
lon,lat=transform.transform(expected[:,0],expected[:,1]);distance_checks=[]
for i in range(4):
 source=source_obs['L'+str(i+1)];observed,native_distance,correction=distance_rows[source['id']];j=(i+1)%4;_,_,value=geod.inv(lon[i],lat[i],lon[j],lat[j]);assert observed==source['distance'];assert abs(value-native_distance)<distance_tolerance and abs(correction-(native_distance-observed))<0.0001,(source,value,native_distance,correction,distance_tolerance)
 distance_checks.append({'line':'L'+str(i+1),'observed':observed,'independentAdjustedM':value,'nativeAdjustedM':native_distance,'nativeCorrectionM':correction})
sigma=float(np.linalg.norm(residual(solution.x))/math.sqrt(4))
result={'status':'verified','closureM':closure,'fixedAnchors':a+b,'independentMethod':'GRS80 geodesic distances and four90deg direction-set angles; distance sigma0.15m; direction sigma sqrt(2)*30arcsec; four free XY unknowns and eight measurements','degreesOfFreedom':4,'independentSigma':sigma,'pointChecks':comparisons,'distanceChecks':distance_checks,'scope':'Synthetic controls, independent geodetic adjustment and actual native application. Retain native low-sigma warning; no survey accuracy certification.'}
(out/'verification.json').write_text(json.dumps(result,indent=2),encoding='utf8');RESULT=result;OUTPUTS=[str(out)]
