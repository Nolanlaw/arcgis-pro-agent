"""Independent graph traversal, real domain/rule/geometry and dirty-state audit."""
from pathlib import Path
from collections import deque
import csv,json,math
root=Path(TASK['root']);m=json.loads((root/'manifest.json').read_text(encoding='utf8'));un=Path(m['network']);fd=un.parent
assert arcpy.Describe(str(un)).dataType=='UtilityNetwork' and arcpy.un.UtilityNetwork(str(un)).HasValidNetworkTopology()
assert arcpy.Describe(str(un)).spatialReference.factoryCode==26909
expected_nodes={'A':(500000,4000000),'B':(500010,4000000),'C':(500020,4000000),'D':(500010,4000020)}
expected_edges={'AB':('A','B'),'BC':('B','C'),'BD':('B','D')};features={};native_nodes={}
for name,gid,oid,group,kind,geometry in arcpy.da.SearchCursor(str(fd/'ElectricJunction'),['ControlName','GlobalID','OID@','ASSETGROUP','ASSETTYPE','SHAPE@']):
 assert group==kind==1 and (geometry.firstPoint.X,geometry.firstPoint.Y)==expected_nodes[name]
 native_nodes[name]=(geometry.firstPoint.X,geometry.firstPoint.Y);features[str(gid).strip('{}').lower()]={'name':name,'class':'ElectricJunction','oid':oid}
assert native_nodes==expected_nodes
native_edges={}
for name,gid,oid,group,kind,geometry in arcpy.da.SearchCursor(str(fd/'ElectricLine'),['ControlName','GlobalID','OID@','ASSETGROUP','ASSETTYPE','SHAPE@']):
 assert group==kind==1;a,b=expected_edges[name]
 assert (geometry.firstPoint.X,geometry.firstPoint.Y)==expected_nodes[a] and (geometry.lastPoint.X,geometry.lastPoint.Y)==expected_nodes[b]
 length=math.dist(expected_nodes[a],expected_nodes[b]);assert abs(geometry.length-length)<1e-9;native_edges[name]=(a,b,length)
 features[str(gid).strip('{}').lower()]={'name':name,'class':'ElectricLine','oid':oid}
assert len(features)==7 and len(native_edges)==3
for fc,label in [('ElectricJunction','Node'),('ElectricLine','Conductor')]:
 subtype=arcpy.da.ListSubtypes(str(fd/fc))[1];domain=subtype['FieldValues']['ASSETTYPE'][1];assert domain.codedValues[1]==label
rules=list(csv.DictReader((root/'rules.csv').open(encoding='utf-8-sig',newline='')));assert len(rules)==1
rule=rules[0];assert rule['RULETYPE']=='Junction Edge Connectivity' and rule['FROMFEATURECLASS']=='ElectricJunction' and rule['FROMASSETGROUP']=='Junction' and rule['FROMASSETTYPE']=='Node' and rule['TOFEATURECLASS']=='ElectricLine' and rule['TOASSETGROUP']=='Line' and rule['TOASSETTYPE']=='Conductor'
def graph_trace(barriers):
 seen={'A'};result={'A'};queue=deque(['A'])
 while queue:
  node=queue.popleft()
  if node in barriers:continue
  for edge,(a,b,length) in native_edges.items():
   if node not in [a,b]:continue
   other=b if node==a else a;result.add(edge);result.add(other)
   if other not in seen:seen.add(other);queue.append(other)
 return result
checks={}
for filename,barriers in [('connected.json',set()),('barrier.json',{'B'}),('validated_after_edit.json',set())]:
 data=json.loads((root/filename).read_text(encoding='utf8'));observed=[]
 for element in data['elements']:
  key=element['globalId'].strip('{}').lower();assert key in features;feature=features[key]
  assert data['sourceMapping'][str(element['networkSourceId'])]==feature['class'] and element['objectId']==feature['oid'];assert element['assetGroupCode']==element['assetTypeCode']==1;observed.append(feature['name'])
 assert len(observed)==len(set(observed)) and set(observed)==graph_trace(barriers),(filename,observed,graph_trace(barriers));checks[filename]=sorted(observed)
assert '002041' in m['dirtyTraceRejected'];d_id=next(g for g,f in features.items() if f['name']=='D');assert d_id in m['dirtyTraceRejected'].lower()
dirty=str(fd/('UN_'+str(arcpy.Describe(str(un)).DSID)+'_DirtyAreas'));assert arcpy.Exists(dirty) and int(arcpy.management.GetCount(dirty)[0])==0
locations={}
for name,target in [('Starting','A'),('Barrier','B')]:
 fc=str(root/'locations.gdb'/name);fields=[f.name for f in arcpy.ListFields(fc) if f.type not in ['Geometry','Blob','Raster']];rows=list(arcpy.da.SearchCursor(fc,fields+['SHAPE@XY']));assert len(rows)==1
 attributes=dict(zip(fields,rows[0][:-1]));gid=next(g for g,f in features.items() if f['name']==target);assert any(str(v).strip('{}').lower()==gid for v in attributes.values());assert tuple(rows[0][-1])==expected_nodes[target];locations[name]=attributes
RESULT={'status':'verified','nativeUtilityNetwork':str(un),'crs':26909,'junctions':4,'edges':3,'independentGraphTraces':checks,'actualRule':rule,'actualLocations':locations,'dirtyErrorCode':'002041','dirtyAreasAfterValidation':0,'changedBranchLengthM':native_edges['BD'][2]};OUTPUTS=[]
