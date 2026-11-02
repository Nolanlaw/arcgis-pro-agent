"""Explicit force-balance, ballistic, time-depth and magnetic-profile controls.

These are stated analytic benchmarks. Physical site parameters, complex rock
contacts, velocities and inversion assumptions are never inferred from a map.
"""
from pathlib import Path
import json,math,hashlib
out=Path(TASK['outputPath']).resolve();out.mkdir(parents=True,exist_ok=False)
gdb=str(out/'profiles.gdb');arcpy.management.CreateFileGDB(str(out),'profiles.gdb');sr=arcpy.SpatialReference(26909)
def table(name,cols,geometry=None):
 p=str(Path(gdb)/name)
 if geometry:arcpy.management.CreateFeatureclass(gdb,name,geometry,has_z='ENABLED',spatial_reference=sr)
 else:arcpy.management.CreateTable(gdb,name)
 for n,t in cols:arcpy.management.AddField(p,n,t)
 return p
# Per1m2 of slope face: prism vertical thickness5m gives volume5cos(beta),
# weight gamma*volume, normal Wcos(beta), downslope Wsin(beta).
fs=table('slope_controls',[('CaseID','TEXT'),('BetaDeg','DOUBLE'),('PhiDeg','DOUBLE'),('CohesionKPA','DOUBLE'),('UnitWeightKN','DOUBLE'),('VerticalDepthM','DOUBLE'),('PorePressureKPA','DOUBLE'),('NormalKPA','DOUBLE'),('DrivingKPA','DOUBLE'),('FactorSafety','DOUBLE')],'POINT')
with arcpy.da.InsertCursor(fs,['SHAPE@XYZ','CaseID','BetaDeg','PhiDeg','CohesionKPA','UnitWeightKN','VerticalDepthM','PorePressureKPA','NormalKPA','DrivingKPA','FactorSafety']) as c:
 for i,u in enumerate([0,25]):
  beta,phi=math.radians(30),math.radians(35);normal=20*5*math.cos(beta)**2;driving=20*5*math.sin(beta)*math.cos(beta);fos=(10+(normal-u)*math.tan(phi))/driving
  c.insertRow([(500000+i*100,4000000,150),'dry' if u==0 else 'wet',30,35,10,20,5,u,normal,driving,fos])
duration=math.sqrt(40/9.81);fall=table('ballistic_controls',[('TimeS','DOUBLE'),('StationM','DOUBLE')],'POINT')
with arcpy.da.InsertCursor(fall,['SHAPE@XYZ','TimeS','StationM']) as c:
 for i in range(21):
  t=duration*i/20;x=10*t;z=170-9.81*t*t/2;c.insertRow([(500000+x,4000100,z),t,x])
arcpy.management.PointsToLine(fall,str(Path(gdb)/'ballistic_path'),Sort_Field='TimeS')
def depth(t,unit):
 if unit not in ['s','ms']:raise ValueError('Explicit s or ms time unit required')
 seconds=t/(1000 if unit=='ms' else 1)
 if not math.isfinite(seconds) or seconds<0:raise ValueError('Time must be finite and nonnegative')
 return seconds*2000/2 if seconds<=.1 else 100+(seconds-.1)*3000/2
wells=table('well_tops',[('WellID','TEXT'),('Horizon','TEXT'),('RawTWT','DOUBLE'),('TimeUnit','TEXT'),('TWTSeconds','DOUBLE'),('DepthM','DOUBLE'),('DatumElevM','DOUBLE')],'POINT')
with arcpy.da.InsertCursor(wells,['SHAPE@XYZ','WellID','Horizon','RawTWT','TimeUnit','TWTSeconds','DepthM','DatumElevM']) as c:
 for i in range(3):
  for horizon,t,unit in [('T1',.1,'s'),('T2',300,'ms')]:
   dep=depth(t,unit);seconds=t/(1000 if unit=='ms' else 1);c.insertRow([(500000+100*i,4000200,150-dep),'W'+str(i+1),horizon,t,unit,seconds,dep,150])
arcpy.management.PointsToLine(wells,str(Path(gdb)/'depth_horizons'),'Horizon','WellID')
rejected=None
try:depth(.1,'unknown')
except ValueError as e:rejected=str(e)
assert rejected
mag=table('magnetic_profile',[('StationM','DOUBLE'),('SignalNT','DOUBLE')],'POINT')
raster=Path(TASK['rasterRoot'])/'slice_0_0.tif';before=hashlib.sha256(raster.read_bytes()).hexdigest()
with arcpy.da.InsertCursor(mag,['SHAPE@XYZ','StationM','SignalNT']) as c:
 for i in range(4):
  x,y=500005+i*10,4000015;value=float(arcpy.management.GetCellValue(str(raster),f'{x} {y}').getOutput(0));c.insertRow([(x,y,150),i*10,value])
assert hashlib.sha256(raster.read_bytes()).hexdigest()==before
manifest={'crs':26909,'units':{'XY':'m','Z':'elevation m up','pressure':'kPa','unitWeight':'kN/m3','time':'s normalized from explicit s/ms','magneticSignal':'nT'},'mechanicalBenchmark':'Unit area slope prism; vertical depth5m, beta30deg, phi35deg, effective cohesion10kPa, total unit weight20kN/m3, pore pressure0/25kPa; FS=resisting shear/driving shear','ballistic':'horizontal launch10m/s from elevation170m onto flat150m datum; gravity9.81m/s2; no collision loss or terrain response implied','velocityModel':[{'topDepthM':0,'bottomDepthM':100,'velocityMS':2000},{'topDepthM':100,'bottomDepthM':500,'velocityMS':3000}],'twoWayTime':True,'timeDatumS':0,'elevationDatumM':150,'unknownTimeUnitRejected':rejected,'magneticSourceHash':before,'scope':['Analytic controls, not site-specific design conclusions','No geophysical inversion invoked; native magnetic grid/profile exchange is tested']}
(out/'manifest.json').write_text(json.dumps(manifest,indent=2),encoding='utf8')
RESULT={'status':'created','slopeCases':2,'wellTops':6,'magneticProfilePoints':4,'ballisticPoints':21};OUTPUTS=[str(out)]
