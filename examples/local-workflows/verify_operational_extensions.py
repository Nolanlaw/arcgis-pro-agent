"""Hand grid and independently enumerated time-distance matches."""
from pathlib import Path
import json,math,datetime
root=Path(TASK['inputRoot']).resolve();db=root/'operations.gdb';m=json.loads((root/'manifest.json').read_text(encoding='utf8'))
grid=list(arcpy.da.SearchCursor(str(db/'grid'),['SHAPE@']));assert len(grid)==6,len(grid)
centres=sorted((round(g.centroid.X,5),round(g.centroid.Y,5)) for g, in grid)
expected=sorted((500005+10*x,4000005+10*y) for x in range(3) for y in range(2));assert centres==expected,(centres,expected)
assert all(abs(g.area-100)<1e-5 for g, in grid)
assert [r[0] for r in arcpy.da.SearchCursor(str(db/'primary_matches'),['TrackID'])]==['P1']
assert [r[0] for r in arcpy.da.SearchCursor(str(db/'comparison_matches'),['TrackID'])]==['C1']
tracks=list(arcpy.da.SearchCursor(str(db/'tracks'),['TrackID','WhenUTC','SHAPE@XY']));pairs=[]
for name,when,xy in tracks:
 for name2,when2,xy2 in tracks:
  if name!=name2 and abs((when2-when).total_seconds())<=1 and math.dist(xy,xy2)<=2:pairs.append((name,name2,when,when2,math.dist(xy,xy2),(when2-when).total_seconds()))
fields={f.name for f in arcpy.ListFields(str(db/'cotravelers'))}
distance_field='distance_diff' if 'distance_diff' in fields else 'distance_difference'
time_field='time_diff' if 'time_diff' in fields else 'time_difference'
rows=list(arcpy.da.SearchCursor(str(db/'cotravelers'),['traveler_id','cotraveler_id','traveler_time','cotraveler_time',distance_field,time_field]))
assert len(rows)==len(pairs)==10,(len(rows),len(pairs))
for a,b in zip(sorted(rows),sorted(pairs)):
 assert a[:4]==b[:4] and abs(a[4]-b[4])<1e-4 and abs(a[5]-b[5])<1e-8,(a,b)
summary=list(arcpy.da.SearchCursor(str(db/'cotravel_summary'),['traveler_id','cotraveler_id']));assert {frozenset(r) for r in summary}=={frozenset(['A','B'])},summary
assert len(tracks)==15 and int(arcpy.management.GetCount(str(db/'primary'))[0])==2 and int(arcpy.management.GetCount(str(db/'comparison'))[0])==3
project=arcpy.mp.ArcGISProject(str(root/'tracks.aprx'));assert project.listMaps('Fictional moving controls')[0].listLayers()[0].isTimeEnabled
RESULT={'status':'passed','DefenseGridCells':6,'CrimeSpaceTimeMatch':['P1','C1'],'AllSourceDirectedCotravelEvents':10,'independentDistancesM':1,'sourceRowsPreserved':20,'timeConfigurationReopened':True};OUTPUTS=[]
