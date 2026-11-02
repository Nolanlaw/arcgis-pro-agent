"""Independent directed graph shortest paths, facility objective and VRP enumeration."""
from pathlib import Path
import json,heapq,itertools,math
p=Path(TASK['inputRoot']);g=p/'routing.gdb';m=json.loads((p/'manifest.json').read_text(encoding='utf8'))
graph={n:{} for n in 'ABCDE'}
for edge in ['AB','BC','BD','DE','EC']:
 a,b=edge;graph[a][b]=100
 if edge!='EC':graph[b][a]=100
def dist(a,b,blocked=False):
 q=[(0,a)];seen={}
 while q:
  d,n=heapq.heappop(q)
  if n in seen:continue
  seen[n]=d
  if n==b:return d
  for other,cost in graph[n].items():
   if blocked and {n,other}=={'B','C'}:continue
   heapq.heappush(q,(d+cost,other))
def costs(name,expected):
 fields=[f.name for f in arcpy.ListFields(str(g/name))];field=next((f for f in fields if f.lower()=='total_meters'),None) or next((f for f in fields if f.lower()=='total_distance'),None) or next((f for f in fields if f.lower()=='total_length'),None);assert field,fields
 vals=sorted(r[0] for r in arcpy.da.SearchCursor(str(g/name),[field]));assert len(vals)==len(expected),(name,vals)
 for a,b in zip(vals,sorted(expected)):assert abs(a-b)<1e-5,(name,vals,expected)
 return vals
native={}
for name,a,b,blocked in [('route','A','C',False),('route_direction','C','E',False),('route_barrier','A','C',True)]:native[name]=costs(name,[dist(a,b,blocked)])
native['closest']=costs('closest',[min(dist('A',n) for n in ['C','E'])])
native['od']=costs('od',[dist(a,b) for a in ['A','B'] for b in ['C','E']])
objective={f:sum(dist(f,d) for d in ['A','C','E']) for f in ['B','C']};assert objective=={'B':400,'C':500}
chosen=list(arcpy.da.SearchCursor(str(g/'location_facilities'),['Name','FacilityType']));assert ('B',3) in chosen,chosen
native['locationObjective']=costs('location_lines',[100,100,200])
fields=[f.name for f in arcpy.ListFields(str(g/'vrp_routes'))];assert 'TotalDistance' in fields and 'TotalTime' in fields,fields
vrp=list(arcpy.da.SearchCursor(str(g/'vrp_routes'),['TotalDistance','TotalTime','OrderCount']));assert len(vrp)==1
best=min(sum(dist(a,b) for a,b in zip(['A']+list(order),list(order)+['A'])) for order in itertools.permutations(['C','E']))
assert best==600 and abs(vrp[0][0]-best)<1e-5 and abs(vrp[0][1]-6)<1e-5 and vrp[0][2]==2,vrp
assert not m['solverResults']['unlocated']['solveSucceeded']
# Native service-area arcs must terminate at150m network cost, including DE midpoint.
pts=[]
for geom in (r[0] for r in arcpy.da.SearchCursor(str(g/'service_area'),['SHAPE@'])):
 for part in geom:
  for pt in part:
   if pt:pts.append((pt.X,pt.Y))
assert any(math.dist(pt,(500150,4000100))<.001 for pt in pts),pts
assert not any(math.dist(pt,(500200,4000100))<.001 for pt in pts),pts
RESULT={'status':'passed','nativeCostsM':native,'oneWayDetourM':300,'blockedRouteM':400,'facilityObjectivesM':objective,'chosenFacility':'B','VRPDistanceM':600,'VRPTimeMin':6,'unlocatedRejected':True,'serviceAreaBoundaryM':150};OUTPUTS=[]
