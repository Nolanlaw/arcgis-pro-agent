"""Create native single-user LRS schema before loading temporal route controls."""
from pathlib import Path
import json
out=Path(TASK['outputPath']);out.mkdir(parents=True,exist_ok=False)
gdb=out/'lrs.gdb';arcpy.management.CreateFileGDB(str(out),gdb.name)
license_status=arcpy.CheckOutExtension('LocationReferencing')
lrs=arcpy.locref.CreateLRS(str(gdb),'ControlLRS','Centerline','CalibrationPoint','Redline','CenterlineSequence',arcpy.SpatialReference(26909))
arcpy.env.workspace=str(gdb)
datasets=arcpy.ListDatasets() or []
network_results=[]
for name,unit in [('RoutesM','METERS'),('RoutesKM','KILOMETERS')]:
 result=arcpy.locref.CreateLRSNetwork(str(gdb),'ControlLRS',name,'RouteID','RouteName','FromDate','ToDate',measure_unit=unit)
 network_results.append({'name':name,'unit':unit,'outputs':[str(result.getOutput(i)) for i in range(result.outputCount)]})
walk=[]
for directory,_,names in arcpy.da.Walk(str(gdb),datatype=['FeatureClass','Table']):
 for name in names:
  path=str(Path(directory)/name)
  walk.append({'path':path,'fields':[{'name':f.name,'type':f.type,'length':f.length,'domain':f.domain} for f in arcpy.ListFields(path)],'dataType':arcpy.Describe(path).dataType})
report={'status':'native_schema_created_not_business_verified','license':license_status,'gdb':str(gdb),'datasets':datasets,'networks':network_results,'items':walk}
(out/'schema.json').write_text(json.dumps(report,indent=2),encoding='utf8');RESULT=report;OUTPUTS=[str(gdb),str(out/'schema.json')]
