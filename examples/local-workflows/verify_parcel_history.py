"""Reopen the native parcel fabric and verify its complete split/merge lineage."""
from pathlib import Path
import json, math

root=Path(TASK['root']); db=str(root/'parcel.gdb')
out=Path(TASK['outputPath']); out.mkdir(parents=True,exist_ok=False)
clean=lambda v:str(v).strip('{}').lower() if v else None
classes={name:str(Path(folder)/name) for folder,_,names in arcpy.da.Walk(db,datatype='FeatureClass') for name in names}
records={name:clean(gid) for name,gid in arcpy.da.SearchCursor(classes['ControlFabric_记录'],['Name','GlobalID'])}
assert set(records)=={'Original survey','Split control record','Merge control record'},records
rows=[{'oid':oid,'gid':clean(gid),'created':clean(created),'retired':clean(retired),'area':geom.area,'geometry':json.loads(geom.JSON)} for oid,gid,created,retired,geom in arcpy.da.SearchCursor(classes['Lots'],['OID@','GlobalID','CreatedByRecord','RetiredByRecord','SHAPE@'])]
assert len(rows)==4 and len({r['gid'] for r in rows})==4
original=[r for r in rows if r['created']==records['Original survey']]
split=[r for r in rows if r['created']==records['Split control record']]
merged=[r for r in rows if r['created']==records['Merge control record']]
assert len(original)==1 and len(split)==2 and len(merged)==1
assert original[0]['retired']==records['Split control record']
assert all(r['retired']==records['Merge control record'] for r in split)
assert merged[0]['retired'] is None
assert all(r['retired'] is not None for r in original+split)

def shoelace(ring):
 x,y=ring[0][:2]
 return abs(sum((p[0]-x)*(q[1]-y)-(q[0]-x)*(p[1]-y) for p,q in zip(ring,ring[1:])))/2

def clipped_area(ring,left):
 vertices=ring[:-1]; clipped=[]
 for p,q in zip(vertices,vertices[1:]+vertices[:1]):
  inside=lambda x:x<=500040 if left else x>=500040
  if inside(p[0]):clipped.append(p[:2])
  if inside(p[0])!=inside(q[0]):
   t=(500040-p[0])/(q[0]-p[0]);clipped.append([500040,p[1]+t*(q[1]-p[1])])
 return shoelace(clipped+[clipped[0]])

ring=original[0]['geometry']['rings'][0]
expected=sorted([clipped_area(ring,True),clipped_area(ring,False)])
actual=sorted(r['area'] for r in split)
for value,target in zip(actual,expected):assert abs(value-target)<0.02,(value,target)
merged_area=shoelace(merged[0]['geometry']['rings'][0])
assert abs(merged_area-sum(actual))<0.03
assert abs(merged_area-original[0]['area'])<0.03
sr=arcpy.Describe(classes['Lots']).spatialReference;assert sr.factoryCode==26909 and sr.XYTolerance==0.001
result={'status':'verified','source':db,'crs':sr.factoryCode,'records':records,'historicParcelCount':3,'currentParcelCount':1,'expectedSplitAreasM2':expected,'actualSplitAreasM2':actual,'mergedAreaM2':merged_area,'rows':rows,'scope':'Native persisted split/merge record lineage and independent polygon clipping/area; weighted adjustment verified separately.'}
(out/'verification.json').write_text(json.dumps(result,indent=2),encoding='utf8')
RESULT=result;OUTPUTS=[str(out)]
