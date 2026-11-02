"""Import the original public ArcMap tutorial document, preserving its content."""
from pathlib import Path
import json, hashlib

out=Path(TASK['outputPath']);out.mkdir(parents=True,exist_ok=False)
source=Path(TASK['sourceDocument']).resolve();assert source.suffix.lower()=='.mxd'
aprx=arcpy.mp.ArcGISProject(TASK['templatePath'])
for m in aprx.listMaps():aprx.deleteItem(m)
for layout in aprx.listLayouts():aprx.deleteItem(layout)
gdb=out/'migration.gdb';arcpy.management.CreateFileGDB(str(out),gdb.name)
aprx.homeFolder=str(out);aprx.defaultGeodatabase=str(gdb)
aprx.updateFolderConnections([{'connectionString':str(out),'alias':'Migration controls','isHomeFolder':True}])
aprx.importDocument(str(source))
maps=aprx.listMaps();layouts=aprx.listLayouts()
assert {m.name for m in maps}=={'Kelburn','Wellington'} and len(layouts)==1
inventory=[]
definitions=out/'definitions';definitions.mkdir()
for map_index,m in enumerate(maps):
 layers=[]
 for layer_index,layer in enumerate(m.listLayers()):
  item={'name':layer.name,'broken':layer.isBroken,'feature':layer.isFeatureLayer,'basemap':layer.isBasemapLayer}
  if layer.isFeatureLayer:
   saved_layer=definitions/f'map{map_index}_layer{layer_index}.lyrx';layer.saveACopy(str(saved_layer))
   cim=json.loads(saved_layer.read_text(encoding='utf-8-sig'))['layerDefinitions'][0]
   item.update(uri=layer.URI,source=layer.dataSource,count=int(arcpy.management.GetCount(layer).getOutput(0)),cim=cim)
  layers.append(item)
 inventory.append({'name':m.name,'wkid':m.spatialReference.factoryCode,'layers':layers,'bookmarks':[b.name for b in m.listBookmarks()]})
 m.exportToMAPX(str(out/(m.name+'.mapx')))
layout=layouts[0];layout.exportToPAGX(str(out/'KelburnMap.pagx'))
layout.exportToPDF(str(out/'migrated-layout.pdf'),resolution=150)
layout.exportToPNG(str(out/'migrated-layout.png'),resolution=100)
project=out/'migration.aprx';aprx.saveACopy(str(project))
result={'status':'imported','source':str(source),'sourceSha256':hashlib.sha256(source.read_bytes()).hexdigest(),'project':str(project),'maps':inventory,
        'layout':{'name':layout.name,'width':layout.pageWidth,'height':layout.pageHeight,'units':layout.pageUnits,
                  'elements':[{'name':e.name,'type':e.type,**({'text':e.text,'fontFamily':e.fontFamilyName,'fontSize':e.textSize} if e.type=='TEXT_ELEMENT' else {}),
                               **({'map':e.map.name,'scale':e.camera.scale} if e.type=='MAPFRAME_ELEMENT' else {})} for e in layout.listElements()]},
        'reference':'https://doc.esri.com/en/arcgis-pro/latest/get-started/migrate-content-to-arcgis-pro.html',
        'sourceItem':'74c0e896a0ce42ddb65b37fbab5c93be; ArcGISProTutorials; public Kelburn Map Package'}
(out/'manifest.json').write_text(json.dumps(result,indent=2),encoding='utf8');RESULT=result;OUTPUTS=[str(project),str(out/'migrated-layout.pdf'),str(out/'KelburnMap.pagx')]
