"""Independent read-only assertions for trace_network.py's synthetic graph."""
from pathlib import Path
import json,math
out=Path(TASK['inputRoot']).resolve()
edges=str(out/'network.gdb'/'Hydro'/'Streams')
assert arcpy.Describe(edges).spatialReference.factoryCode==26909
rows=list(arcpy.da.SearchCursor(edges,['GlobalID','EdgeCode','FLOWDIRECTION','SHAPE@']))
assert len(rows)==4
lookup={str(g).strip('{}').lower():code for g,code,flow,shape in rows}
assert len(lookup)==4
for g,code,flow,shape in rows:
    assert math.isclose(shape.length,10,abs_tol=1e-6)
    assert flow==(2 if code==3 else 1)
expected={'connected':[1,2,3,4],'downstream':[1,2,3,4],'upstream':[1,2,4],'barrier':[1,3],'after_flow_edit':[1,2,4]}
actual={}
for name,wanted in expected.items():
    data=json.loads((out/(name+'.json')).read_text(encoding='utf-8'))
    stream_sources={int(k) for k,v in data['sourceMapping'].items() if v=='Streams'}
    selected=[e for e in data['elements'] if e['networkSourceId'] in stream_sources]
    found=sorted(lookup[e['globalId'].strip('{}').lower()] for e in selected)
    assert found==wanted,(name,found,wanted)
    assert all(math.isclose(e['positionFrom'],0) and math.isclose(e['positionTo'],1) for e in selected)
    actual[name]=found
receipt=json.loads((out/'recipe-result.json').read_text(encoding='utf-8'))
assert '002041' in receipt['dirtyTraceRejected']
RESULT={'actualEdges':actual,'expectedEdges':expected,'fourUniqueNativeGlobalIds':True,'allLengths':10,'wkid':26909,'dirtyTraceRejected':'ERROR 002041','modifiedFlow':{'edge':3,'direction':2},'scope':'Single-user native trace network on synthetic Y graph; no enterprise or diagram acceptance'}
OUTPUTS=[]
