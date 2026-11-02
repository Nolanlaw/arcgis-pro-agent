"""Copy an accepted synthetic authoring project and add a native subreport source."""
from pathlib import Path
import json

out=Path(TASK['outputPath']).resolve()
out.mkdir(parents=True,exist_ok=False)
source=arcpy.mp.ArcGISProject(TASK['sourceProject'])
source.saveACopy(str(out/'native_objects.aprx'))
del source
project=arcpy.mp.ArcGISProject(str(out/'native_objects.aprx'))
gdb=str(out/'summary.gdb')
arcpy.management.CreateFileGDB(str(out),'summary.gdb')
table=str(Path(gdb)/'regional_summary')
arcpy.management.CreateTable(gdb,'regional_summary')
arcpy.management.AddField(table,'Region','TEXT',field_length=20)
arcpy.management.AddField(table,'DepthSum','DOUBLE')
layer=project.listMaps('Authoring controls')[0].listLayers('Control observations')[0]
totals={}
for region,depth in arcpy.da.SearchCursor(layer,['Region','DepthM']):
    totals[region]=totals.get(region,0)+depth
with arcpy.da.InsertCursor(table,['Region','DepthSum']) as rows:
    for row in sorted(totals.items()): rows.insertRow(row)
report=project.createReport({'width':8.5,'height':11,'units':'INCH','margins':'NARROW'},table,
    fields=[{'fieldName':'Region','sortInfo':'ASC'},{'fieldName':'DepthSum'}],
    name='Regional summary',template='ATTR_LIST',styling='BLACK_AND_WHITE')
project.save()
RESULT={'project':project.filePath,'reports':[r.name for r in project.listReports()],'totals':totals}
OUTPUTS=[project.filePath,table]
