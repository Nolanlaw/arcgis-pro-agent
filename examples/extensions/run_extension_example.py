"""Run one synthetic case through worker.script; supply caseName and outputPath."""
import json,sys,traceback
from pathlib import Path
import arcpy
sys.path.insert(0,str(Path(__file__).resolve().parent))
import extension_cases
supported={name:getattr(extension_cases,name) for name in ('reviewer','locatext','location_referencing','publisher')}
name=TASK['caseName'];output=Path(TASK['outputPath']).resolve()
if name not in supported:raise ValueError('Choose reviewer, locatext, location_referencing or publisher')
output.mkdir(parents=True,exist_ok=False)
report={'case':name,'phase':'before_tool','licenseNote':'Pro 3.7 does not require legacy CheckOutExtension/CheckInExtension; native tools enforce authorization'}
target=output/'report.json'
target.write_text(json.dumps(report,indent=2),encoding='utf-8')
try:
    with arcpy.EnvManager(overwriteOutput=False,workspace=str(output),scratchWorkspace=str(output),parallelProcessingFactor='0'):
        report['result']=supported[name](output)
    report.update(phase='completed',status='passed')
except Exception as error:
    report.update(status='failed',error=str(error),traceback=traceback.format_exc())
    target.write_text(json.dumps(report,indent=2,default=str),encoding='utf-8')
    raise
target.write_text(json.dumps(report,indent=2,default=str),encoding='utf-8')
RESULT=report;OUTPUTS=[str(target)]
