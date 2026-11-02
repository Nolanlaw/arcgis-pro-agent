"""Independent Cartesian planes, arc positions, stations and native tube readback."""
from pathlib import Path
import json,math,numpy as np
p=Path(TASK['inputRoot']);g=p/'sections.gdb';m=json.loads((p/'manifest.json').read_text())
def near(a,b,t=1e-6):assert abs(a-b)<=t,(a,b,t)
rows={r[0]:r[1:] for r in arcpy.da.SearchCursor(str(g/'attitudes'),['InputNotation','StrikeRHR','DipDown','DipDirection','NX','NY','NZ'])}
for notation in ['RHR','LHR','DIP_DIRECTION']:
 for a,b in zip(rows[notation],[0,60,90,math.sqrt(3)/2,0,.5]):near(a,b)
for a,b in zip(rows['QUADRANT'],[210,45,300,-math.sqrt(6)/4,math.sqrt(2)/4,math.sqrt(2)/2]):near(a,b)
native_sr=arcpy.Describe(str(g/'sections')).spatialReference
m_tolerance=max(native_sr.MResolution/2,1e-8)
xy_tolerance=max(math.sqrt(2)*native_sr.XYResolution,1e-8)
plane_tolerance=max(native_sr.ZResolution/2+.15*native_sr.XYResolution,1e-8)
arc_tolerance=max(math.sqrt(2*(native_sr.XYResolution/2)**2+(native_sr.ZResolution/2)**2)+1e-8,1e-8)
sections={}
for shape,sid,seg,lo,hi,az,app in arcpy.da.SearchCursor(str(g/'sections'),['SHAPE@','SectionID','SegmentID','Station0','Station1','Azimuth','ApparentDip']):
 a,b=shape.firstPoint,shape.lastPoint
 near(a.M,lo,m_tolerance);near(b.M,hi,m_tolerance);near(math.hypot(b.X-a.X,b.Y-a.Y),hi-lo,xy_tolerance)
 for pt in [a,b]:near(pt.Z,150-.1*(pt.X-500000)-.2*(pt.Y-4000000),plane_tolerance)
 expected=math.degrees(math.atan(.1*math.sin(math.radians(az))+.2*math.cos(math.radians(az))))
 near(app,expected);sections.setdefault(sid,[]).append((seg,lo,hi))
for sid,segments in sections.items():
 segments.sort()
 for a,b in zip(segments,segments[1:]):near(a[2],b[1])
assert len(sections['curved'])==16
ties=list(arcpy.da.SearchCursor(str(g/'fence_ties'),['SectionID','StationM','X','Y','ElevationM','VE','DisplayElevation']))
assert len(ties)==4
for sid,station,x,y,z,ve,display in ties:assert [station,x,y,z]==[50,500050,4000050,135];near(display,z*ve)
centres={};max_arc_error=0
k=math.pi/168
for geom,hole,low,high in arcpy.da.SearchCursor(str(g/'interval_centrelines'),['SHAPE@','HoleID','FromMD','ToMD']):
 pts=[pt for part in geom for pt in part if pt];centres[(hole,low,high)]=np.array([(pt.X,pt.Y,pt.Z) for pt in pts])
 near(pts[0].M,low);near(pts[-1].M,high)
 for pt in pts:
  d=pt.M
  xyz=(500000+(1-math.cos(k*d))/(k*math.sqrt(2)),4000000+(1-math.cos(k*d))/(k*math.sqrt(2)),150-math.sin(k*d)/k) if hole=='CURVE' else (500015,4000000,150-d)
  err=math.dist((pt.X,pt.Y,pt.Z),xyz);max_arc_error=max(max_arc_error,err);assert err<=arc_tolerance,(err,arc_tolerance)
assert len(centres)==6
fields=[f.name for f in arcpy.ListFields(str(g/'interval_tubes'))]
closed=next(f for f in fields if f.lower()=='isclosed')
def coordinates(value):
 if isinstance(value,list):
  if len(value)>=3 and all(isinstance(v,(int,float)) for v in value[:3]):yield value[:3]
  else:
   for child in value:yield from coordinates(child)
 elif isinstance(value,dict):
  for key,child in value.items():
   if key in ['rings','triangleFans','triangleStrips','triangles']:yield from coordinates(child)
max_radius_error=0;count=0
for geom,hole,low,high,isclosed in arcpy.da.SearchCursor(str(g/'interval_tubes'),['SHAPE@','HoleID','FromMD','ToMD',closed]):
 assert str(isclosed).lower() in ['yes','1','true'],isclosed
 curve=centres[(hole,low,high)];a=curve[:-1];v=np.diff(curve,axis=0);vv=np.einsum('ij,ij->i',v,v)
 distances=[]
 for pt in [(p.X,p.Y,p.Z) for part in geom for p in part if p]:
  t=np.clip(np.einsum('ij,ij->i',np.array(pt)-a,v)/vv,0,1)
  distances.append(float(np.linalg.norm(np.array(pt)-(a+t[:,None]*v),axis=1).min()))
 assert distances and max(distances)<.502,(hole,low,max(distances))
 near(max(distances),.5,.002);max_radius_error=max(max_radius_error,abs(max(distances)-.5));count+=1
assert count==6
RESULT={'status':'passed','notationCases':4,'trueDipDeg':math.degrees(math.atan(math.sqrt(.05))),'curvedSegments':16,'fenceTieElevationM':135,'displayVE':[1,3],'tubeIntervals':count,'maxArcErrorM':max_arc_error,'maxRadiusErrorM':max_radius_error,'nativeResolution':{'XY':native_sr.XYResolution,'Z':native_sr.ZResolution,'M':native_sr.MResolution,'arcQuantizationBound':arc_tolerance},'sourcesRemainZUp':True};OUTPUTS=[]
