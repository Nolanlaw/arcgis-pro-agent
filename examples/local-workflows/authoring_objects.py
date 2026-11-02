"""Native grouped report and linked-layer chart baseline, using stock templates."""
from pathlib import Path
import inspect
import json

out=Path(TASK['outputPath']).resolve()
out.mkdir(parents=True,exist_ok=False)
gdb=str(out/'data.gdb')
arcpy.management.CreateFileGDB(str(out),'data.gdb')
fc=str(Path(gdb)/'controls')
arcpy.management.CreateFeatureclass(gdb,'controls','POINT',spatial_reference=arcpy.SpatialReference(26909))
for name,kind in [('SiteID','TEXT'),('Region','TEXT'),('DepthM','DOUBLE')]:
    arcpy.management.AddField(fc,name,kind)
with arcpy.da.InsertCursor(fc,['SHAPE@XY','SiteID','Region','DepthM']) as cursor:
    for index,(site,region,value) in enumerate([('N01','North',100),('N02','North',200),('N03','North',300),('S01','South',400),('S02','South',500)]):
        cursor.insertRow([(500000+index*10,4000000),site,region,value])
project_path=out/'authoring.aprx'
template=arcpy.mp.ArcGISProject(TASK['templatePath'])
template.saveACopy(str(project_path))
del template
project=arcpy.mp.ArcGISProject(str(project_path))
for item in [*project.listLayouts(),*project.listReports(),*project.listMaps()]:
    project.deleteItem(item)
project.defaultGeodatabase=gdb
map_object=project.createMap('Authoring controls','MAP')
for layer in map_object.listLayers():
    if layer.isBasemapLayer:
        map_object.removeLayer(layer)
layer=map_object.addDataFromPath(fc)
layer.name='Control observations'
fields=[{'fieldName':n,'groupField':n=='Region','sortInfo':'ASC'} for n in ['Region','SiteID','DepthM']]
statistics=[{'fieldName':'DepthM','statistic':'SUM'},{'fieldName':'SiteID','statistic':'COUNT'}]
report=project.createReport({'width':8.5,'height':11,'units':'INCH','margins':'NARROW'},layer,fields,statistics,'Grouped control report','ATTR_LIST_GROUP','BLACK_AND_WHITE')
pdf=arcpy.mp.CreateExportFormat('PDF',str(out/'grouped_report.pdf'))
pdf.embedFonts=True
report.export(pdf)
chart=arcpy.charts.Bar(x='Region',y='DepthM',aggregation='SUM',title='Depth by region',xTitle='Region',yTitle='Depth (m)',dataSource=layer,theme='Light')
chart.addToLayer(layer)
chart.exportToSVG(str(out/'depth_by_region.svg'),1200,800)
chart.exportToPNG(str(out/'depth_by_region.png'),1200,800)
project.save()
methods={}
for name in dir(report):
    if not name.startswith('_') and callable(getattr(report,name)):
        function=getattr(report,name)
        try:signature=str(inspect.signature(function))
        except Exception:signature=''
        methods[name]={'signature':signature,'doc':(function.__doc__ or '')[:3000]}
RESULT={'project':str(project_path),'report':report.name,'pageInfo':report.pageInfo,'reportMethods':methods,'sections':[{'name':s.name,'type':type(s).__name__} for s in report.listSections()],'expectedGroupSums':{'North':600,'South':900},'subreportAndLiveSelection':'require native SDK follow-through; this baseline is not full A019/A050 acceptance'}
(out/'native-objects.json').write_text(json.dumps(RESULT,ensure_ascii=False,indent=2),encoding='utf-8')
OUTPUTS=[str(project_path),str(out/'grouped_report.pdf'),str(out/'depth_by_region.png'),str(out/'depth_by_region.svg')]
