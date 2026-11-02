"""Native chart objects and Data Engineering statistics on explicit controls."""
from pathlib import Path
import json

out=Path(TASK['outputPath']).resolve();out.mkdir(parents=True,exist_ok=False)
gdb=out/'charts.gdb';arcpy.management.CreateFileGDB(str(out),gdb.name)
sr=arcpy.SpatialReference(26909);points=str(gdb/'Observations')
arcpy.management.CreateFeatureclass(str(gdb),'Observations','POINT',spatial_reference=sr)
arcpy.management.AddField(points,'Category','TEXT',field_length=8)
arcpy.management.AddField(points,'Value','DOUBLE')
controls=[('A',1.),('A',2.),('B',3.),('B',None),('C',5.),('C',9.)]
with arcpy.da.InsertCursor(points,['SHAPE@XY','Category','Value']) as cursor:
 for i,(category,value) in enumerate(controls):cursor.insertRow(((500000+i*10,4000000+i*3),category,value))
polygons=str(gdb/'MergeControls');arcpy.management.CreateFeatureclass(str(gdb),'MergeControls','POLYGON',spatial_reference=sr)
arcpy.management.AddField(polygons,'ControlKey','TEXT',field_length=8)
with arcpy.da.InsertCursor(polygons,['SHAPE@','ControlKey']) as cursor:
 for i in range(2):
  x=500000+i*10;y=4000030
  ring=arcpy.Array([arcpy.Point(x,y),arcpy.Point(x,y+10),arcpy.Point(x+10,y+10),arcpy.Point(x+10,y),arcpy.Point(x,y)])
  cursor.insertRow((arcpy.Polygon(ring,sr),'P'+str(i+1)))
aprx=arcpy.mp.ArcGISProject(TASK['templatePath'])
for m in aprx.listMaps():aprx.deleteItem(m)
for layout in aprx.listLayouts():aprx.deleteItem(layout)
aprx.homeFolder=str(out);aprx.defaultGeodatabase=str(gdb)
aprx.updateFolderConnections([{'connectionString':str(out),'alias':'Chart controls','isHomeFolder':True}])
m=aprx.createMap('Chart engineering','MAP')
for layer in list(m.listLayers()):m.removeLayer(layer)
layer=m.addDataFromPath(points);m.addDataFromPath(polygons)
chart=arcpy.charts.Bar(x='Category',y='Value',aggregation='SUM',title='Sum by category',description='Six synthetic controls; one missing value.',dataSource=layer)
chart.addToLayer(layer)
chart.exportToSVG(str(out/'category-sums.svg'),800,500)
histogram=arcpy.charts.Histogram(x='Value',binCount=4,title='Value distribution',dataSource=layer)
histogram.addToLayer(layer)
histogram.exportToSVG(str(out/'value-histogram.svg'),800,500)
arcpy.management.FieldStatisticsToTable(points,['Category','Value'],str(gdb),[['NUMERIC','NumericAll'],['TEXT','TextAll']])
selection=arcpy.management.MakeFeatureLayer(points,'selected_controls').getOutput(0)
arcpy.management.SelectLayerByAttribute(selection,'NEW_SELECTION',"Category IN ('A','C')")
arcpy.management.FieldStatisticsToTable(selection,['Value'],str(gdb),[['NUMERIC','NumericSelected']])
layer.saveACopy(str(out/'observations.lyrx'))
project=out/'charts.aprx';aprx.saveACopy(str(project))
charts=layer.getDefinition('V3').charts
result={'status':'created','project':str(project),'geodatabase':str(gdb),'points':points,'mergeControls':polygons,'chartNames':[c.name for c in charts],'controls':controls,'selectedObjectIds':[1,2,5,6],'statisticsTables':['NumericAll','TextAll','NumericSelected']}
(out/'manifest.json').write_text(json.dumps(result,indent=2),encoding='utf8')
RESULT=result;OUTPUTS=[str(project),str(gdb),str(out/'category-sums.svg'),str(out/'value-histogram.svg')]
