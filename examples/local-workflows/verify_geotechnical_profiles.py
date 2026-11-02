from pathlib import Path
import json,math
p=Path(TASK['inputRoot']);g=p/'profiles.gdb';m=json.loads((p/'manifest.json').read_text(encoding='utf8'))
slope=list(arcpy.da.SearchCursor(str(g/'slope_controls'),['CaseID','PorePressureKPA','FactorSafety','NormalKPA','DrivingKPA']));assert len(slope)==2;factors=[]
for name,u,fs,n,tau in slope:
 # Independent free-body computation from weight of the vertical-depth prism.
 weight=20*5*math.sqrt(3)/2;normal=weight*math.sqrt(3)/2;driving=weight/2;expected=(10+(normal-u)*math.tan(math.radians(35)))/driving
 assert abs(fs-expected)<1e-12 and abs(n-normal)<1e-10 and abs(tau-driving)<1e-10;factors.append(fs)
ballistic=sorted(arcpy.da.SearchCursor(str(g/'ballistic_controls'),['TimeS','StationM','SHAPE@XYZ']));assert len(ballistic)==21
for t,s,xyz in ballistic:assert abs(xyz[0]-(500000+10*t))<1e-4 and abs(xyz[2]-(170-4.905*t*t))<1e-4
last=ballistic[-1];assert abs(last[0]-math.sqrt(40/9.81))<1e-10 and abs(last[2][2]-150)<1e-4
wells=list(arcpy.da.SearchCursor(str(g/'well_tops'),['WellID','Horizon','RawTWT','TimeUnit','TWTSeconds','DepthM','DatumElevM','SHAPE@XYZ']));assert len(wells)==6
for well,horizon,raw,unit,t,depth,datum,xyz in wells:
 expected_depth=100 if horizon=='T1' else 400;expected_time=.1 if horizon=='T1' else .3
 assert abs(depth-expected_depth)<1e-8 and abs(t-expected_time)<1e-10 and abs(xyz[2]-(150-expected_depth))<1e-4 and datum==150
 assert abs(raw/(1000 if unit=='ms' else 1)-t)<1e-12
mag=sorted(arcpy.da.SearchCursor(str(g/'magnetic_profile'),['StationM','SignalNT','SHAPE@XYZ']));assert len(mag)==4
for i,(s,v,xyz) in enumerate(mag):assert s==i*10 and v==10+i and xyz[:2]==(500005+i*10,4000015)
assert m['unknownTimeUnitRejected']
RESULT={'status':'passed','nativeFactorsSafety':factors,'ballisticImpactTimeS':last[0],'ballisticRangeM':last[1],'wellTops':6,'horizonDepthM':[100,400],'horizonElevationM':[50,-250],'secondsAndMillisecondsExplicit':True,'magneticProfileNT':[r[1] for r in mag],'profileStationM':[r[0] for r in mag]};OUTPUTS=[]
