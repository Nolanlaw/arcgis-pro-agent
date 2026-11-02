"""Single-user utility network with real rules, branch, barrier and dirty edit."""
from pathlib import Path
import json
def populate_existing(un,out):
 un=str(Path(un).resolve());fd=Path(un).parent;db=str(fd.parent);sr=arcpy.Describe(un).spatialReference
 junction=str(fd/'ElectricJunction');lines=str(fd/'ElectricLine')
 assert arcpy.un.UtilityNetwork(un).HasValidNetworkTopology(),'Enable topology in the real Pro host before population'
 loaded=TASK.get('resumeLoaded',False);counts=[int(arcpy.management.GetCount(p)[0]) for p in [junction,lines]]
 assert counts==([4,3] if loaded else [0,0]),'Reconcile existing data; never replay population'
 arcpy.un.ExportRules(un,'ALL',str(out/'rules.csv'))
 nodes={'A':(500000,4000000),'B':(500010,4000000),'C':(500020,4000000),'D':(500010,4000010)}
 edges={'AB':('A','B'),'BC':('B','C'),'BD':('B','D')}
 def geom_line(a,b):return arcpy.Polyline(arcpy.Array([arcpy.Point(*nodes[a],0,0),arcpy.Point(*nodes[b],0,0)]),sr,True,True)
 def transaction(fn):
  editor=arcpy.da.Editor(db);editor.startEditing(False,False);editor.startOperation()
  try:fn();editor.stopOperation();editor.stopEditing(True)
  except Exception:editor.abortOperation();editor.stopEditing(False);raise
 def insert():
  with arcpy.da.InsertCursor(junction,['SHAPE@','ASSETGROUP','ASSETTYPE','ControlName']) as c:
   for n,xy in nodes.items():c.insertRow([arcpy.PointGeometry(arcpy.Point(*xy,0,0),sr,True,True),1,1,n])
  with arcpy.da.InsertCursor(lines,['SHAPE@','ASSETGROUP','ASSETTYPE','ControlName']) as c:
   for n,(a,b) in edges.items():c.insertRow([geom_line(a,b),1,1,n])
 if not loaded:transaction(insert)
 else:
  actual={n:(g.firstPoint.X,g.firstPoint.Y) for n,g in arcpy.da.SearchCursor(junction,['ControlName','SHAPE@'])}
  assert actual==nodes and {n for n, in arcpy.da.SearchCursor(lines,['ControlName'])}==set(edges),'Loaded controls changed'
 arcpy.un.ValidateNetworkTopology(un)
 ids={n:str(gid) for n,gid in arcpy.da.SearchCursor(junction,['ControlName','GLOBALID'])}
 arcpy.management.CreateFileGDB(str(out),'locations.gdb')
 start=str(out/'locations.gdb'/'Starting');barrier=str(out/'locations.gdb'/'Barrier')
 with arcpy.EnvManager(outputZFlag='Enabled'):
  arcpy.un.AddTraceLocations(un,start,trace_locations=[['ElectricJunction',ids['A'],'(1/Single Terminal)',0.5]])
  arcpy.un.AddTraceLocations(un,barrier,trace_locations=[['ElectricJunction',ids['B'],'(1/Single Terminal)',0.5]])
 def trace(name,barriers=None):
  path=out/(name+'.json');arcpy.un.Trace(un,'CONNECTED',start,barriers,domain_network='Electric',include_barriers='INCLUDE_BARRIERS',validate_consistency='VALIDATE_CONSISTENCY',result_types=['ELEMENTS'],out_json_file=str(path));return path
 trace('connected');trace('barrier',barrier)
 def move_node():
  with arcpy.da.UpdateCursor(junction,['ControlName','SHAPE@']) as c:
   for row in c:
    if row[0]=='D':row[1]=arcpy.PointGeometry(arcpy.Point(500010,4000020,0,0),sr,True,True);c.updateRow(row)
 transaction(move_node)
 dirty_error=None
 try:trace('dirty_should_reject')
 except arcpy.ExecuteError:dirty_error=arcpy.GetMessages(2)
 assert dirty_error,'Consistency-checked trace unexpectedly accepted a dirty network'
 nodes['D']=(500010,4000020)
 def move_edge():
  with arcpy.da.UpdateCursor(lines,['ControlName','SHAPE@']) as c:
   for row in c:
    if row[0]=='BD':row[1]=geom_line('B','D');c.updateRow(row)
 transaction(move_edge);arcpy.un.ValidateNetworkTopology(un);trace('validated_after_edit')
 features={}
 for path in [junction,lines]:
  for n,gid,oid in arcpy.da.SearchCursor(path,['ControlName','GLOBALID','OID@']):features[str(gid).lower()]={'name':n,'oid':oid,'class':Path(path).name}
 (out/'manifest.json').write_text(json.dumps({'network':un,'crs':26909,'features':features,'nodes':nodes,'edges':edges,'nativeRules':['Junction/Node -> Line/Conductor junction-edge connectivity'],'dirtyTraceRejected':dirty_error,'sourceScope':'New synthetic file geodatabase only'},indent=2),encoding='utf8')
 return {'status':'created','nativeUtilityNetwork':un,'junctions':4,'edges':3,'dirtyTraceRejected':True},[str(out)]
 

def run():
 out=Path(TASK['outputPath']).resolve();out.mkdir(parents=True,exist_ok=False)
 if TASK.get('networkPath'):return populate_existing(TASK['networkPath'],out)
 db=str(out/'utility.gdb');arcpy.management.CreateFileGDB(str(out),'utility.gdb');sr=arcpy.SpatialReference(26909)
 arcpy.management.CreateFeatureDataset(db,'Utility',sr);fd=str(Path(db)/'Utility')
 territory=str(Path(fd)/'Territory');arcpy.management.CreateFeatureclass(fd,'Territory','POLYGON',has_m='ENABLED',has_z='ENABLED',spatial_reference=sr)
 with arcpy.da.InsertCursor(territory,['SHAPE@']) as c:c.insertRow([arcpy.Polygon(arcpy.Array([arcpy.Point(x,y,0,0) for x,y in [(499900,3999900),(500100,3999900),(500100,4000100),(499900,4000100),(499900,3999900)]]),sr,True,True)])
 un=str(Path(fd)/TASK.get('networkName','ControlUN'))
 assert arcpy.Exists(territory) and int(arcpy.management.GetCount(territory)[0])==1
 territory_layer=arcpy.management.MakeFeatureLayer(territory,'control_service_territory').getOutput(0)
 arcpy.un.CreateUtilityNetwork(fd,Path(un).name,territory_layer,'CURRENT');arcpy.un.AddDomainNetwork(un,'Electric','PARTITIONED','SOURCE')
 junction=str(Path(fd)/'ElectricJunction');lines=str(Path(fd)/'ElectricLine')
 for path,group,kind in [(junction,'Junction','Node'),(lines,'Line','Conductor')]:
  arcpy.management.AddSubtype(path,1,group);domain='Control'+kind;arcpy.management.CreateDomain(db,domain,domain,'SHORT','CODED');arcpy.management.AddCodedValueToDomain(db,domain,1,kind);arcpy.management.AssignDomainToField(path,'ASSETTYPE',domain,1);arcpy.management.AddField(path,'ControlName','TEXT',field_length=20)
 arcpy.un.AddRule(un,'JUNCTION_EDGE_CONNECTIVITY',junction,'Junction','Node',lines,'Line','Conductor')
 if TASK.get('schemaOnly'):
  (out/'schema.json').write_text(json.dumps({'network':un,'junction':junction,'lines':lines,'stage':'native topology enable pending','rule':'JUNCTION_EDGE_CONNECTIVITY','sourceScope':'New empty synthetic file geodatabase'},indent=2),encoding='utf8')
  return {'status':'schema_created','network':un,'topologyEnabled':False},[str(out)]
 arcpy.un.EnableNetworkTopology(un)
 assert arcpy.un.UtilityNetwork(un).HasValidNetworkTopology()
 return populate_existing(un,out)

RESULT,OUTPUTS=run()
