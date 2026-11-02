"""Native execution of formally generated models, with physical-data readback."""
from pathlib import Path
import json
from drillholes import dataset_digest
base=Path(TASK['inputRoot']).resolve()
source=str(Path(TASK['inputFeatures']).resolve())
assert int(arcpy.management.GetCount(source)[0])==2,'This synthetic verifier expects exactly two source features'
digest=dataset_digest(arcpy,source)
records=[]
for label,expected in [('zero',0),('one',1),('many',3),('nested',3)]:
    case=base/label
    module=arcpy.ImportToolbox(str(case/'workflow.atbx'),'generated'+label)
    if label=='nested':
        merged=str(case/'outputs.gdb/merged')
        result=module.Assemble(source,merged)
        assert int(arcpy.management.GetCount(merged)[0])==6
    else:
        result=module.FiniteCopies(source)
    with arcpy.EnvManager(workspace=str(case/'outputs.gdb')):
        classes=sorted(arcpy.ListFeatureClasses('piece_*'))
    assert len(classes)==expected,(label,classes)
    counts=[int(arcpy.management.GetCount(str(case/'outputs.gdb'/n))[0]) for n in classes]
    assert counts==[2]*expected,(label,counts)
    records.append({'case':label,'datasets':classes,'counts':counts,'rawModelResult':str(result.getOutput(0)),
                    'expectedNoOutput':expected==0,'messages':result.getMessages()})
for label,expected in [('condition_true','true_result'),('condition_false','false_result')]:
    case=base/label
    module=arcpy.ImportToolbox(str(case/'workflow.atbx'),'generated'+label)
    paths=[str(case/'outputs.gdb'/name) for name in ('true_result','false_result')]
    result=module.BranchCondition(source,*paths)
    existing=[name for name in ('true_result','false_result') if arcpy.Exists(str(case/'outputs.gdb'/name))]
    assert existing==[expected],(label,existing)
    assert int(arcpy.management.GetCount(str(case/'outputs.gdb'/expected))[0])==2
    records.append({'case':label,'datasets':existing,'count':2,'messages':result.getMessages()})
assert dataset_digest(arcpy,source)==digest
file=base/'acceptance.json'
file.write_text(json.dumps(records,ensure_ascii=False,indent=2),encoding='utf-8')
RESULT={'cases':[{k:v for k,v in record.items() if k!='messages'} for record in records],
        'sourceUnchanged':True,'note':'For zero iterations, the native raw result may retain a non-existing template path. Physical output count is checked; no phantom dataset is accepted.'}
OUTPUTS=[str(file)]
