"""Reuse mplstereonet notation/pole math and native 3D buffers/XYZM sections.

All observations are synthetic analytic controls. East/north/elevation metres,
geological dip down positive; desurvey dip up positive at its explicit boundary.
"""
from pathlib import Path
import sys,json,math
sys.path.insert(0,str(Path(TASK['libraryRoot']).resolve()))
import mplstereonet as ms
from mplstereonet.utilities import dip_direction2strike
from drillhole_reuse.trajectory import desurvey
out=Path(TASK['outputPath']).resolve();out.mkdir(parents=True,exist_ok=False)
gdb=str(out/'sections.gdb');arcpy.management.CreateFileGDB(str(out),'sections.gdb');sr=arcpy.SpatialReference(26909)
def table(name,cols):
 p=str(Path(gdb)/name);arcpy.management.CreateTable(gdb,name)
 for n,t in cols:arcpy.management.AddField(p,n,t)
 return p
cols=[('InputNotation','TEXT'),('StrikeRHR','DOUBLE'),('DipDown','DOUBLE'),('DipDirection','DOUBLE'),('NX','DOUBLE'),('NY','DOUBLE'),('NZ','DOUBLE')]
att=table('attitudes',cols);measurements=[]
for notation in ['RHR','LHR','DIP_DIRECTION','QUADRANT']:
 if notation=='RHR':strike,dip=ms.parse_strike_dip('0','60')
 elif notation=='LHR':strike,dip=ms.parse_strike_dip(str((180+180)%360),'60')
 elif notation=='DIP_DIRECTION':strike,dip=ms.parse_strike_dip(str(dip_direction2strike(90)),'60')
 else:strike,dip=ms.parse_strike_dip('N30E','45NW')
 plunge,bearing=ms.pole2plunge_bearing(strike,dip);plunge,bearing=float(plunge[0]),float(bearing[0])
 # Pole is lower hemisphere: reverse its down-pointing normal for Z-up.
 nx=-math.cos(math.radians(plunge))*math.sin(math.radians(bearing));ny=-math.cos(math.radians(plunge))*math.cos(math.radians(bearing));nz=math.sin(math.radians(plunge))
 measurements.append([notation,float(strike),float(dip),(float(strike)+90)%360,nx,ny,nz])
with arcpy.da.InsertCursor(att,[n for n,t in cols]) as c:
 for row in measurements:c.insertRow(row)
rejected=[]
for dip in [-5,95,float('nan')]:
 if not math.isfinite(dip) or not 0<=dip<=90:rejected.append(str(dip))
def plane(x,y):return 150-.1*(x-500000)-.2*(y-4000000)
curved=[(500000+30*math.cos(a*math.pi/32),4000000+30*math.sin(a*math.pi/32)) for a in range(17)]
paths={'east':[(500000,4000050),(500100,4000050)],'north':[(500050,4000000),(500050,4000100)],'curved':curved}
fc=str(Path(gdb)/'sections');arcpy.management.CreateFeatureclass(gdb,'sections','POLYLINE',has_z='ENABLED',has_m='ENABLED',spatial_reference=sr)
for n,t in [('SectionID','TEXT'),('SegmentID','LONG'),('Station0','DOUBLE'),('Station1','DOUBLE'),('Azimuth','DOUBLE'),('ApparentDip','DOUBLE')]:arcpy.management.AddField(fc,n,t)
with arcpy.da.InsertCursor(fc,['SHAPE@','SectionID','SegmentID','Station0','Station1','Azimuth','ApparentDip']) as c:
 for sid,path in paths.items():
  station=0
  for i,(a,b) in enumerate(zip(path,path[1:])):
   length=math.dist(a,b);z0,z1=plane(*a),plane(*b);az=math.degrees(math.atan2(b[0]-a[0],b[1]-a[1]))%360
   shape=arcpy.Polyline(arcpy.Array([arcpy.Point(*a,z0,station),arcpy.Point(*b,z1,station+length)]),sr,True,True)
   c.insertRow([shape,sid,i,station,station+length,az,math.degrees(math.atan2(z0-z1,length))]);station+=length
ties=table('fence_ties',[('SectionID','TEXT'),('StationM','DOUBLE'),('X','DOUBLE'),('Y','DOUBLE'),('ElevationM','DOUBLE'),('VE','DOUBLE'),('DisplayElevation','DOUBLE')])
with arcpy.da.InsertCursor(ties,['SectionID','StationM','X','Y','ElevationM','VE','DisplayElevation']) as c:
 for sid in ['east','north']:
  for ve in [1,3]:c.insertRow([sid,50,500050,4000050,135,ve,135*ve])
center=str(Path(gdb)/'interval_centrelines');arcpy.management.CreateFeatureclass(gdb,'interval_centrelines','POLYLINE',has_z='ENABLED',has_m='ENABLED',spatial_reference=sr)
for n,t in [('HoleID','TEXT'),('FromMD','DOUBLE'),('ToMD','DOUBLE'),('UnitName','TEXT')]:arcpy.management.AddField(center,n,t)
collar={'x':500000,'y':4000000,'z':150,'max_depth':28,'hole_path':'CURVED'};surveys=[{'depth':0,'dip':-90,'azimuth':45},{'depth':28,'dip':-60,'azimuth':45}]
with arcpy.da.InsertCursor(center,['SHAPE@','HoleID','FromMD','ToMD','UnitName']) as c:
 for hole,dx in [('CURVE',0),('VERTICAL',15)]:
  co={**collar,'x':collar['x']+dx,'hole_path':'CURVED' if hole=='CURVE' else 'VERTICAL'}
  for low,high,unit in [(0,10,'sand'),(10,20,'clay'),(20,28,'rock')]:
   depths=[low]+[low+.5*i for i in range(1,int((high-low)/.5))]+[high]
   points=[arcpy.Point(*desurvey(co,surveys,md)[:3],md) for md in depths]
   c.insertRow([arcpy.Polyline(arcpy.Array(points),sr,True,True),hole,low,high,unit])
tubes=str(Path(gdb)/'interval_tubes');arcpy.CheckOutExtension('3D');arcpy.ddd.Buffer3D(center,tubes,'0.5 Meters','STRAIGHT',20)
arcpy.ddd.IsClosed3D(tubes)
manifest={'crs':26909,'XYunits':'metres','Z':'elevation metres positive up','geologicalDip':'degrees positive down','desurveyDip':'degrees positive up','rawZUnchangedByVE':True,'radiusM':.5,'nativeBufferQuality':20,'collar':collar,'surveys':surveys,'rejectedDip':rejected,'plane':'z=150-0.1*(x-500000)-0.2*(y-4000000)','source':'mplstereonet0.6.3 parsing and lower-hemisphere poles; existing drillhole_reuse.trajectory; native Buffer3D'}
(out/'manifest.json').write_text(json.dumps(manifest,indent=2),encoding='utf8')
RESULT={'status':'created','gdb':gdb,'notationCases':4,'fences':3,'tubeIntervals':6,'radiusM':.5};OUTPUTS=[str(out)]
