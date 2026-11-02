"""Length-weighted native trace on the existing synthetic network; new output only."""
from pathlib import Path
import json,math
source=Path(TASK['inputRoot']).resolve();out=Path(TASK['outputPath']).resolve();out.mkdir(parents=True,exist_ok=False)
network=str(source/'network.gdb'/'Hydro'/'HydroNetwork')
attribute=next(a.name for a in arcpy.Describe(network).networkAttributes if a.usageType=='ShapeLength')
arcpy.management.CreateFileGDB(str(out),'starts.gdb')
starts=str(out/'starts.gdb'/'starts')
arcpy.management.Merge([str(source/'network.gdb'/'start'),str(source/'network.gdb'/'end')],starts)
target=str(out/'shortest.json')
arcpy.tn.Trace(network,'SHORTEST_PATH',starts,shortest_path_network_attribute_name=attribute,validate_consistency='VALIDATE_CONSISTENCY',result_types='ELEMENTS',out_json_file=target)
data=json.loads(Path(target).read_text(encoding='utf-8'))
code_by_id={g.strip('{}').lower():(c,shape.length) for g,c,shape in arcpy.da.SearchCursor(str(source/'network.gdb'/'Hydro'/'Streams'),['GlobalID','EdgeCode','SHAPE@'])}
selected=[code_by_id[e['globalId'].strip('{}').lower()] for e in data['elements'] if str(e['networkSourceId']) in {k for k,v in data['sourceMapping'].items() if v=='Streams'}]
assert sorted(c for c,length in selected)==[1,2,4]
assert math.isclose(sum(length for c,length in selected),30,abs_tol=1e-6)
RESULT={'weightAttribute':attribute,'usageType':'ShapeLength','actualEdges':sorted(c for c,length in selected),'wholeFeatureLength':30,'scope':'Whole-feature ELEMENTS result; starting locations are internal to the first/last edge, so 30 is not asserted as an apportioned travel cost.'}
OUTPUTS=[target]
