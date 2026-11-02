"""Generate calibration from preserved source M values, then regenerate events."""
from pathlib import Path
import json
out=Path(TASK['outputPath']);out.mkdir(parents=True,exist_ok=False)
gdb=Path(TASK['gdbPath']);fd=gdb/'ControlLRS'
arcpy.CheckOutExtension('LocationReferencing')
steps=[]
def record(label):
 steps.append({'step':label,'messages':arcpy.GetMessages()})
 (out/'steps.json').write_text(json.dumps(steps,indent=2),encoding='utf8')
assert int(arcpy.management.GetCount(str(fd/'CalibrationPoint'))[0])==0
for name in ['RoutesM','RoutesKM']:
 arcpy.locref.GenerateCalibrationPoints(str(gdb/('Input'+name)),'RouteID','FromDate','ToDate',str(fd/'CalibrationPoint'),name,calibration_method='M_ON_ROUTE')
 record('calibration-'+name)
 arcpy.locref.GenerateRoutes(str(fd/name));record('generate-'+name)
for name in ['StayPoints','MovePoints']:
 arcpy.locref.GenerateEvents(str(fd/name));record('generate-'+name)
arcpy.locref.TranslateEventMeasures(str(fd/'StayPoints'),str(fd/'RoutesKM'),str(gdb/'BaselineEventsKM'),'ROUTE_ID');record('translate-km')
snapshot={}
for name in ['RoutesM','RoutesKM','CalibrationPoint','StayPoints','MovePoints','../BaselineEventsKM']:
 path=str(fd/name);fields=[f.name for f in arcpy.ListFields(path) if f.type not in ['Geometry','Blob','Raster']]
 snapshot[name]={'attributes':[dict(zip(fields,row)) for row in arcpy.da.SearchCursor(path,fields)],
 'geometry':[json.loads(row[0]) if row[0] else None for row in arcpy.da.SearchCursor(path,['SHAPE@JSON'])]}
result={'status':'calibration_baseline','snapshot':snapshot,'steps':steps}
(out/'snapshot.json').write_text(json.dumps(result,indent=2,default=str),encoding='utf8');RESULT=result;OUTPUTS=[str(out/'snapshot.json')]
