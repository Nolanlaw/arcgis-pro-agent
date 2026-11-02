"""Reopen a stored native diagram and independently verify its graph."""
from pathlib import Path
import json,math
out=Path(TASK['inputRoot']).resolve();network=str(out/'network.gdb'/'Hydro'/'HydroNetwork')
reopened=out/'diagram-reopened.json'
assert not reopened.exists(),'Use a fresh task operation; do not overwrite prior evidence'
arcpy.nd.ExportDiagramContent(network,'SyntheticY',str(reopened),include_diagram_properties='INCLUDE_DIAGRAM_PROPERTIES',include_geometries='INCLUDE_GEOMETRIES',include_attributes='INCLUDE_ATTRIBUTES')
data=json.loads(reopened.read_text(encoding='utf-8'))
assert data['diagram']=='SyntheticY' and data['spatialRef']['wkid']==26909
assert len(data['junctions'])==5 and len(data['edges'])==4 and not data['containers']
assert data['diagramInfo']['junctionCount']==5 and data['diagramInfo']['edgeCount']==4
junctions={p['id']:p for p in data['junctions']}
ends={e['attributes']['EdgeCode']:{e['fromID'],e['toID']} for e in data['edges']}
assert set(ends)=={1,2,3,4}
adjacency={c:sorted(d for d,v in ends.items() if c!=d and nodes&v) for c,nodes in ends.items()}
assert adjacency=={1:[2,3],2:[1,3,4],3:[1,2],4:[2]},adjacency
for edge in data['edges']:
    assert edge['assocSourceID']==data['sourceMapping']['Streams']
    geometry=edge['geometry']['paths']
    assert len(geometry)==1 and len(geometry[0])>=2
    for index,key in [(0,'fromID'),(-1,'toID')]:
        point=junctions[edge[key]]['geometry']
        assert math.dist(geometry[0][index][:2],[point['x'],point['y']])<1e-6
previous=json.loads((out/'diagram.json').read_text(encoding='utf-8'))
for key in ('junctions','edges','containers','spatialRef'):assert data[key]==previous[key],key
attributes=[{'name':n.name,'usage':str(n.usageType)} for n in arcpy.Describe(network).networkAttributes]
RESULT={'storedAndReopened':True,'junctions':5,'edges':4,'adjacency':adjacency,'nativeGeometryEndpointsMatchJunctions':True,'sameLayoutAfterReopen':True,'wkid':26909,'networkAttributes':attributes}
OUTPUTS=[str(reopened)]
