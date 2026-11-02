"""Single-user native LRS calibration, event rules and temporal measure systems.

TASK: outputPath, componentRoot (this folder), templatePath.
No enterprise or feature-service claim is implied by this file-GDB case.
"""
from pathlib import Path
import datetime as dt
import json
import runpy
import xml.etree.ElementTree as ET

out=Path(TASK['outputPath']);out.mkdir(parents=True,exist_ok=False)
components=Path(TASK['componentRoot'])
def step(script, name, **kwargs):
    return runpy.run_path(str(components/script),init_globals={'arcpy':arcpy,
        'TASK':dict(outputPath=str(out/name),**kwargs)})
step('lrs_create_schema.py','schema')
gdb=out/'schema/lrs.gdb';fd=gdb/'ControlLRS'
step('lrs_load_controls.py','load',gdbPath=str(gdb))
step('lrs_generate_calibration.py','baseline',gdbPath=str(gdb))
route=[r[0] for r in arcpy.da.SearchCursor(str(fd/'RoutesM'),['SHAPE@','ToDate']) if r[1] is None]
assert len(route)==1
old_point=route[0].positionAlongLine(500.).firstPoint
assert abs(old_point.X-500500)<.001 and abs(old_point.M-500.)<.001
cp=str(fd/'CalibrationPoint')
geometry=arcpy.PointGeometry(arcpy.Point(old_point.X,old_point.Y,old_point.Z),arcpy.SpatialReference(26909),True)
# Inserting the target measure directly produces an identity old/new native log.
# Preserve the native old measure first, then change the value through its edit API.
with arcpy.da.Editor(str(gdb)):
    with arcpy.da.InsertCursor(cp,['SHAPE@','FromDate','ToDate','NetworkId','RouteId','Measure']) as cursor:
        oid=cursor.insertRow((geometry,dt.datetime(2021,1,1),None,1,'R1',old_point.M))
with arcpy.da.Editor(str(gdb)):
    with arcpy.da.UpdateCursor(cp,['Measure'],f'ObjectId = {oid}') as cursor:
        for row in cursor:
            assert row[0]==500.
            cursor.updateRow((800.,))
logs=[]
for oid,activity,blob in arcpy.da.SearchCursor(str(gdb/'Lrs_Edit_Log'),['OID@','ActivityType','EditData']):
    if activity!=2:continue
    xml=bytes(blob).decode('utf8');node=ET.fromstring(xml).find('.//CalibratedPortion')
    logs.append({'oid':oid,'calibratedPortion':node.attrib,'xml':xml})
assert any(float(x['calibratedPortion']['OldToMeasure'])==500. and
           float(x['calibratedPortion']['NewToMeasure'])==800. for x in logs),logs
(out/'calibration-log.json').write_text(json.dumps(logs,indent=2),encoding='utf8')
arcpy.locref.ApplyEventBehaviors(str(fd/'RoutesM'))
for name in ['StayPoints','MovePoints']:
    arcpy.locref.TranslateEventMeasures(str(fd/name),str(fd/'RoutesKM'),str(gdb/(name+'KM')),'ROUTE_ID')
arcpy.management.ExportXMLWorkspaceDocument(str(gdb),str(out/'schema.xml'),'SCHEMA_ONLY','BINARY','NO_METADATA')
aprx=arcpy.mp.ArcGISProject(TASK['templatePath'])
for m in list(aprx.listMaps()):aprx.deleteItem(m)
for l in list(aprx.listLayouts()):aprx.deleteItem(l)
m=aprx.createMap('LRS event calibration controls','MAP');m.spatialReference=arcpy.SpatialReference(26909)
for layer in list(m.listLayers()):m.removeLayer(layer)
for name in ['RoutesM','RoutesKM','CalibrationPoint','StayPoints','MovePoints']:m.addDataFromPath(str(fd/name))
aprx.saveACopy(str(out/'lrs.aprx'))
result={'status':'native_lrs_outputs_created','gdb':str(gdb),'project':str(out/'lrs.aprx'),
    'effectiveDate':'2021-01-01','oldMeasure':500.,'newMeasure':800.,
    'scope':'File geodatabase, calibration edit, StayPut/Move, metres/kilometres and time slices. Enterprise concurrency is a separate case.'}
(out/'manifest.json').write_text(json.dumps(result,indent=2),encoding='utf8');RESULT=result;OUTPUTS=[str(out/'manifest.json'),str(out/'lrs.aprx')]
