"""Synthetic single-user trace recipe. Runs via worker.script with TASK.outputPath.
Uses native Trace Network topology and JSON results, without a current map.
Only a NEW task output folder is accepted; no production data is read or edited.
"""
from pathlib import Path
import json

out=Path(TASK['outputPath']).resolve()
out.mkdir(parents=True,exist_ok=False)
gdb=str(out/'network.gdb')
arcpy.management.CreateFileGDB(str(out),'network.gdb')
sr=arcpy.SpatialReference(26909)
fd=str(Path(gdb)/'Hydro')
arcpy.management.CreateFeatureDataset(gdb,'Hydro',sr)
edges=str(Path(fd)/'Streams')
arcpy.management.CreateFeatureclass(fd,'Streams','POLYLINE',spatial_reference=sr)
arcpy.management.AddField(edges,'EdgeCode','LONG')
coordinates={1:((0,0),(10,0)),2:((10,0),(20,0)),3:((10,0),(10,10)),4:((20,0),(30,0))}
with arcpy.da.InsertCursor(edges,['SHAPE@','EdgeCode']) as cursor:
    for code,points in coordinates.items():
        cursor.insertRow([arcpy.Polyline(arcpy.Array([arcpy.Point(*p) for p in points]),sr),code])
arcpy.tn.CreateTraceNetwork(fd,'HydroNetwork',None,[['Streams','SIMPLE_EDGE']])
network=str(Path(fd)/'HydroNetwork')
arcpy.tn.EnableNetworkTopology(network)

def point(name,xy):
    p=str(Path(gdb)/name)
    arcpy.management.CreateFeatureclass(gdb,name,'POINT',spatial_reference=sr)
    with arcpy.da.InsertCursor(p,['SHAPE@XY']) as cur:cur.insertRow([xy])
    return p
start=point('start',(1,0))
end=point('end',(29,0))
barrier=point('barrier',(15,0))

def trace(name,kind,location=start,barriers=None):
    target=str(out/(name+'.json'))
    arcpy.tn.Trace(network,kind,location,barriers=barriers,include_barriers='EXCLUDE_BARRIERS',validate_consistency='VALIDATE_CONSISTENCY',result_types='ELEMENTS',out_json_file=target)
    assert Path(target).is_file(),name
    return target
files=[trace('connected','CONNECTED'),trace('downstream','DOWNSTREAM'),trace('upstream','UPSTREAM',end),trace('barrier','CONNECTED',barriers=barrier)]
field=next(f for f in arcpy.ListFields(edges) if f.name.upper()=='FLOWDIRECTION')
domain=next(d for d in arcpy.da.ListDomains(gdb) if d.name==field.domain)
against=next((k for k,v in domain.codedValues.items() if any(s in str(v).lower() for s in ('against','逆','反'))),None)
if against is None:raise ValueError('Cannot identify the native against-digitized flow code: '+str(domain.codedValues))
with arcpy.da.Editor(gdb):
    with arcpy.da.UpdateCursor(edges,['EdgeCode','FLOWDIRECTION']) as cur:
        for row in cur:
            if row[0]==3:row[1]=against;cur.updateRow(row)
dirty_error=None
try:trace('dirty_must_reject','DOWNSTREAM')
except arcpy.ExecuteError:dirty_error=arcpy.GetMessages(2)
assert dirty_error,'Dirty topology was accepted despite validate_consistency'
arcpy.tn.ValidateNetworkTopology(network)
files.append(trace('after_flow_edit','DOWNSTREAM'))
RESULT={'network':network,'edgeFeatures':edges,'jsonFiles':files,'flowDomain':domain.codedValues,'againstCode':against,'dirtyTraceRejected':dirty_error,'wkid':26909,'scope':'Synthetic 4-edge single-user network; no enterprise service or network diagram acceptance'}
(out/'recipe-result.json').write_text(json.dumps(RESULT,ensure_ascii=False,indent=2),encoding='utf-8')
OUTPUTS=[gdb,*files,str(out/'recipe-result.json')]
