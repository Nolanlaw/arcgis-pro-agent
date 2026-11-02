"""Three-page print atlas and native offline GIS packages from synthetic controls."""
from pathlib import Path
import json,shutil
out=Path(TASK['outputPath']).resolve();out.mkdir(parents=True,exist_ok=False)
gdb=str(out/'atlas.gdb');arcpy.management.CreateFileGDB(str(out),'atlas.gdb');sr=arcpy.SpatialReference(26909)
def rect(x,y,w,h):return arcpy.Polygon(arcpy.Array([arcpy.Point(a,b) for a,b in [(x,y),(x+w,y),(x+w,y+h),(x,y+h),(x,y)]]))
controls=str(Path(gdb)/'controls');pages=str(Path(gdb)/'pages')
arcpy.management.CreateFeatureclass(gdb,'controls','POINT',spatial_reference=sr);arcpy.management.AddFields(controls,[['ClassName','TEXT','',20],['ValueNum','LONG']])
arcpy.management.CreateFeatureclass(gdb,'pages','POLYGON',spatial_reference=sr);arcpy.management.AddFields(pages,[['Sheet','TEXT','',20],['PageNo','LONG']])
with arcpy.da.InsertCursor(controls,['SHAPE@XY','ClassName','ValueNum']) as c:
 for i,name in enumerate(['Alpha','Beta','Gamma']):
  for j in range(2):c.insertRow([(500000+1000*i+10*j,4000000+10*j),name,100*(i+1)+j])
with arcpy.da.InsertCursor(pages,['SHAPE@','Sheet','PageNo']) as c:
 for i,name in enumerate(['West','Centre','East']):
  c.insertRow([arcpy.Polygon(rect(499900+1000*i,3999900,220,220).getPart(0),sr),name,i+1])
template=arcpy.mp.ArcGISProject(TASK['projectTemplate']);template.saveACopy(str(out/'atlas.aprx'));del template
project=arcpy.mp.ArcGISProject(str(out/'atlas.aprx'))
for item in [*project.listLayouts(),*project.listMaps(),*project.listReports()]:project.deleteItem(item)
project.defaultGeodatabase=gdb;mp=project.createMap('Print controls','MAP')
for l in list(mp.listLayers()):mp.removeLayer(l)
mp.spatialReference=sr;mp.setColorModel('CMYK');ly=mp.addDataFromPath(controls);ly.name='Control category'
sym=ly.symbology;sym.updateRenderer('UniqueValueRenderer');sym.renderer.fields=['ClassName']
for group in sym.renderer.groups:
 for item in group.items:
  v=item.values[0][0];item.label=v;item.symbol.color={'CMYK':{'Alpha':[80,20,0,0,100],'Beta':[0,70,80,0,100],'Gamma':[40,0,90,0,100]}[v]};item.symbol.size=9
ly.symbology=sym
index=mp.addDataFromPath(pages);index.visible=False
layout=project.createLayout(8.5,11,'INCH','Three sheet atlas');layout.setColorModel('CMYK')
frame=layout.createMapFrame(rect(.5,2,7.5,8),mp,'Main map')
series=layout.createSpatialMapSeries(frame,index,'Sheet',sort_field='PageNo')
cim=layout.getDefinition('V3');cim.mapSeries.extentOptions='BestFit';cim.mapSeries.margin=5;layout.setDefinition(cim)
title=project.createTextElement(layout,arcpy.Point(.5,10.5),'POINT','Atlas — <dyn type="page" property="name"/>',18,'Arial','Regular',name='Sheet title')
legend=layout.createMapSurroundElement(rect(.5,.55,7.5,1.1),'LEGEND',frame,name='Visible category')
for item in legend.items:item.showVisibleFeatures=True;item.showFeatureCount=True
project.updateStyles(list(dict.fromkeys([*project.styles,'ArcGIS 2D'])))
grids=project.listStyleItems('ArcGIS 2D','GRID','*')
assert grids,'ArcGIS 2D grid styles are required'
frame.addGrid(next((g for g in grids if 'measur' in g.name.lower()),grids[0]))
table=layout.createTableFrameElement(rect(5,.5,3,1.2),frame,ly,['ClassName','ValueNum'],name='Visible observations');table.setQuery('VISIBLE_ROWS')
pdf=arcpy.mp.CreateExportFormat('PDF',str(out/'atlas.pdf'));pdf.resolution=120;pdf.embedFonts=True;pdf.embedColorProfile=True;pdf.georefInfo=True
series.export(pdf)
page_readback=[]
for i in [1,2,3]:
 series.currentPageNumber=i;page_readback.append({'number':i,'name':series.pageRow.Sheet,'extent':frame.camera.getExtent().JSON})
series.currentPageNumber=1;project.save()
mp.exportToMAPX(str(out/'atlas.mapx'));layout.exportToPAGX(str(out/'atlas.pagx'))
packages=out/'packages';packages.mkdir()
arcpy.management.PackageLayer(ly,str(packages/'controls.lpkx'),summary='Six synthetic controls',tags='acceptance,synthetic',version='CURRENT')
arcpy.management.PackageMap(mp,str(packages/'atlas.mpkx'),reference_all_data='NOT_REFERENCED',summary='Three synthetic sheets',tags='acceptance,synthetic',version='CURRENT')
arcpy.management.PackageProject(str(out/'atlas.aprx'),str(packages/'atlas.ppkx'),'EXTERNAL','PROJECT_PACKAGE',summary='Synthetic offline atlas',tags='acceptance,synthetic',version='CURRENT')
# MAPX and PAGX intentionally require data. Include that dependency in a small
# explicit bundle; the reader relocates connections under the chosen new root.
bundle=out/'definition_bundle';bundle.mkdir();arcpy.management.Copy(gdb,str(bundle/'atlas.gdb'))
for name in ['atlas.mapx','atlas.pagx']:shutil.copyfile(out/name,bundle/name)
for name in ['atlas.mapx','atlas.pagx']:
 path=bundle/name;document=json.loads(path.read_text(encoding='utf-8-sig'))
 def bind_portable(value):
  if isinstance(value,dict):
   if value.get('workspaceFactory')=='FileGDB' and value.get('dataset') in ['controls','pages']:
    value['workspaceConnectionString']='DATABASE=.\\atlas.gdb'
   for child in value.values():bind_portable(child)
  elif isinstance(value,list):
   for child in value:bind_portable(child)
 bind_portable(document);path.write_text(json.dumps(document,ensure_ascii=False),encoding='utf8')
(bundle/'connections.json').write_text(json.dumps({'sourceDatabase':gdb,'relativeDatabase':'atlas.gdb'},indent=2),encoding='utf8')
(out/'manifest.json').write_text(json.dumps({'pages':page_readback,'colorModel':'CMYK','embedFonts':True,'embedColorProfile':True,'pageSizeInches':[8.5,11],'classes':['Alpha','Beta','Gamma'],'definitionBundle':'MAPX/PAGX plus explicit data; portable importer rebinds only this declared data connection'},indent=2),encoding='utf8')
RESULT={'status':'created','pageCount':3,'nativePackages':['lpkx','mpkx','ppkx'],'definitionBundle':True};OUTPUTS=[str(out)]
