"""Independently reopen native attribute-rule results and retained error records."""
from pathlib import Path
import csv
import json
import math

root = Path(TASK['inputRoot']).resolve()
gdb = root/'rules.gdb'
fc = str(gdb/'controls')
data = list(arcpy.da.SearchCursor(fc,['SiteID','DepthM','DepthFt','DoubleDepth','Quality','ValidationStatus']))
assert len(data)==2
for site,depth,feet,double,quality,status in data:
    assert depth=={'C01':10.0,'C02':20.0}[site]
    assert math.isclose(feet,depth/0.3048,abs_tol=1e-8)
    assert double==depth*2 and quality==1 and status==0
before = str(gdb/'errors_before')
after = str(gdb/'GDB_ValidationPointErrors')
assert int(arcpy.management.GetCount(before)[0])==1
assert int(arcpy.management.GetCount(after)[0])==0
fields = {f.name.lower():f.name for f in arcpy.ListFields(before)}
number = fields['errornumber']
assert [r[0] for r in arcpy.da.SearchCursor(before,[number])] == [2002]
with (root/'attribute_rules.csv').open(encoding='utf-8-sig',newline='') as stream:
    exported=[{k.lower():v for k,v in r.items()} for r in csv.DictReader(stream)]
assert {r['name'] for r in exported}=={'DepthInFeet','DepthNonnegative','BatchDoubleDepth','QualityAccepted'}
execution=json.loads((root/'execution.json').read_text(encoding='utf-8'))
assert execution['constraint']=={'rejected':True,'rule':'DepthNonnegative','errorNumber':2001}
assert execution['errorsBefore']==1 and execution['errorsAfter']==0
RESULT={'status':'passed','rules':4,'immediateCalculationFeet':[r[2] for r in sorted(data)],'batchCalculation':[r[3] for r in sorted(data)],'constraintRejectedAtomically':True,'retainedInitialValidationErrors':1,'validationErrorsAfterRepair':0,'recordsPreserved':2,'independentReopen':True}
OUTPUTS=[]
