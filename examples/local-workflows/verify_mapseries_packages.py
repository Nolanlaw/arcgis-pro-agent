"""Reopen three pages, extract all packages elsewhere and rebind a relocated definition bundle."""
from pathlib import Path
import json,shutil,uuid
root=Path(TASK['inputRoot']).resolve();project=arcpy.mp.ArcGISProject(str(root/'atlas.aprx'));layout=project.listLayouts('Three sheet atlas')[0];series=layout.mapSeries
assert series.enabled and series.pageCount==3 and layout.pageWidth==8.5 and layout.pageHeight==11
assert layout.colorModel=='CMYK' and layout.listElements('MAPFRAME_ELEMENT')[0].map.colorModel=='CMYK'
frame=layout.listElements('MAPFRAME_ELEMENT')[0];xs=[];names=[]
for i in [1,2,3]:
 series.currentPageNumber=i;names.append(series.pageRow.Sheet);e=frame.camera.getExtent();xs.append((e.XMin+e.XMax)/2)
assert names==['West','Centre','East'] and abs(xs[1]-xs[0]-1000)<1e-6 and abs(xs[2]-xs[1]-1000)<1e-6
legend=layout.listElements('LEGEND_ELEMENT')[0];assert all(i.showVisibleFeatures and i.showFeatureCount for i in legend.items)
assert layout.listElements('TABLEFRAME_ELEMENT') and frame.getDefinition('V3').grids
expected=[('Alpha',100),('Alpha',101),('Beta',200),('Beta',201),('Gamma',300),('Gamma',301)]
checks=[];readback=root/('readback_'+uuid.uuid4().hex[:12]);readback.mkdir()
for ext in ['lpkx','mpkx','ppkx']:
 target=readback/('offline_'+ext);arcpy.management.ExtractPackage(str(next((root/'packages').glob('*.'+ext))),str(target))
 matches=[]
 for db in target.rglob('*.gdb'):
  for folder,dirs,files in arcpy.da.Walk(str(db),datatype='FeatureClass'):
   for name in files:
    p=str(Path(folder)/name);fields={f.name for f in arcpy.ListFields(p)}
    if {'ClassName','ValueNum'}<=fields:
     rows=sorted(arcpy.da.SearchCursor(p,['ClassName','ValueNum']));assert rows==expected,(ext,rows);matches.append(p)
 assert matches,(ext,str(target))
 checks.append({'package':ext,'controlRows':6,'relocatedDatasets':len(matches)})
 if ext=='ppkx':
  saved=next(target.rglob('*.aprx'));reopen=arcpy.mp.ArcGISProject(str(saved));assert not reopen.listBrokenDataSources()
  assert reopen.listLayouts('Three sheet atlas')[0].mapSeries.pageCount==3
relocated=readback/'relocated_definition';shutil.copytree(root/'definition_bundle',relocated)
template=arcpy.mp.ArcGISProject(str(root/'atlas.aprx'));template.saveACopy(str(relocated/'import.aprx'));del template
other=arcpy.mp.ArcGISProject(str(relocated/'import.aprx'))
for item in [*other.listLayouts(),*other.listMaps()]:other.deleteItem(item)
other.importDocument(str(relocated/'atlas.mapx'));other.importDocument(str(relocated/'atlas.pagx'))
for mp in other.listMaps():
 for layer in mp.listLayers():
  if layer.supports('CONNECTIONPROPERTIES'):
   cp=layer.connectionProperties
   if cp.get('connection_info',{}).get('database','').replace('\\','/').split('/')[-1].lower()=='atlas.gdb':
    import copy
    replacement=copy.deepcopy(cp);replacement['connection_info']['database']=str(relocated/'atlas.gdb');layer.updateConnectionProperties(cp,replacement,validate=True)
other.defaultGeodatabase=str(relocated/'atlas.gdb');other.save();del other
other=arcpy.mp.ArcGISProject(str(relocated/'import.aprx'));assert not other.listBrokenDataSources(),[{'name':x.name,'source':x.dataSource,'connection':x.connectionProperties} for x in other.listBrokenDataSources()]
for mp in other.listMaps():
 for ly in mp.listLayers():
  if ly.supports('DATASOURCE'):assert Path(ly.dataSource).is_relative_to(relocated),ly.dataSource
assert other.listLayouts('Three sheet atlas')[0].mapSeries.pageCount==3
RESULT={'status':'passed','nativeThreePageNames':names,'pageCentreDistancesM':[xs[1]-xs[0],xs[2]-xs[1]],'CMYKSaved':True,'legendVisibleFeatureFilterSaved':True,'offlinePackages':checks,'MAPXPAGXRelocatedWithExplicitData':True};OUTPUTS=[]
