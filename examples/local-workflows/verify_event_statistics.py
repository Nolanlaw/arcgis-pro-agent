from pathlib import Path
import json,math,datetime,numpy as np
p=Path(TASK['inputRoot']);g=p/'statistics.gdb';m=json.loads((p/'manifest.json').read_text(encoding='utf8'))
rows=sorted(arcpy.da.SearchCursor(str(g/'controls'),['ObsID','SHAPE@XY','Magnitude','X1','X2','Response']));assert len(rows)==48
xy=np.array([r[1] for r in rows]);v=np.array([r[2] for r in rows]);n=len(v);delta=v-v.mean();distance=np.linalg.norm(xy[:,None,:]-xy[None,:,:],axis=2)
w=((distance>0)&(distance<=101)).astype(float);w/=w.sum(axis=1)[:,None];I=n/w.sum()*float(np.sum(w*delta[:,None]*delta[None,:])/np.sum(delta*delta))
from decimal import Decimal
nativeI=float(m['MoranOutputs'][0]);printed_quantum=10.0**Decimal(m['MoranOutputs'][0]).as_tuple().exponent;assert abs(nativeI-I)<=printed_quantum/2+1e-14,(nativeI,I,printed_quantum)
source_ids={r[0]:r[1] for r in arcpy.da.SearchCursor(str(g/'controls'),['OID@','ObsID'])}
hot={source_ids[r[0]]:r[1] for r in arcpy.da.SearchCursor(str(g/'hotspots'),['SOURCE_ID','GiZScore'])};gi_errors=[]
for i in range(n):
 wi=(distance[i]<=101).astype(float);numerator=float(wi@v-v.mean()*wi.sum());S=math.sqrt(float((v*v).mean()-v.mean()**2));denominator=S*math.sqrt((n*float(wi@wi)-wi.sum()**2)/(n-1));z=numerator/denominator;gi_errors.append(abs(hot[rows[i][0]]-z))
assert max(gi_errors)<1e-5,max(gi_errors)
ols_fields=[f.name for f in arcpy.ListFields(str(g/'ols'))];pred=next(f for f in ols_fields if f.lower() in ['predicted','prediction','estimated']);resid=next(f for f in ols_fields if f.lower() in ['residual','residuals'])
max_pred_error=0
for x1,x2,response,predicted,residual in arcpy.da.SearchCursor(str(g/'ols'),['X1','X2','Response',pred,resid]):
 expected=10+2*x1-3*x2;error=abs(predicted-expected);assert error<1e-8 and abs(residual-(response-predicted))<1e-8;max_pred_error=max(max_pred_error,error)
daily={r[0]:r[1] for r in arcpy.da.SearchCursor(str(g/'daily_counts'),['DayUTC','COUNT_EventID'])};assert daily=={'2024-02-28':1,'2024-02-29':8,'2024-03-01':8,'2024-03-02':8},daily
clusters={};noise=[]
for depth,xyz in arcpy.da.SearchCursor(str(g/'events'),['DepthKM','SHAPE@XYZ']):assert abs(xyz[2]+1000*depth)<1e-4
event_sources={r[0]:r[1:] for r in arcpy.da.SearchCursor(str(g/'events_xy'),['OID@','EventID','KnownGroup','WhenUTC','DepthKM','SHAPE@XY'])}
for source_id,label,xy in arcpy.da.SearchCursor(str(g/'clusters'),['SOURCE_ID','CLUSTER_ID','SHAPE@XY']):
 eid,known,date,depth,source_xy=event_sources[source_id]
 assert math.dist(xy,source_xy)<1e-4
 if known==-1:assert label==-1;noise.append(eid)
 else:assert label>=0;clusters.setdefault(known,set()).add(label)
assert len(clusters)==3 and all(len(v)==1 for v in clusters.values()) and len({next(iter(v)) for v in clusters.values()})==3 and noise==[999]
RESULT={'status':'passed','nativeMoranI':nativeI,'independentMoranI':float(I),'nativeMoranPrintedQuantum':printed_quantum,'maxGiStarZError':max(gi_errors),'maxOLSPredictionError':max_pred_error,'dailyUTCCounts':daily,'knownClusters':3,'noise':1,'depthKmToElevationMVerified':True,'leapDayPreserved':True};OUTPUTS=[]
