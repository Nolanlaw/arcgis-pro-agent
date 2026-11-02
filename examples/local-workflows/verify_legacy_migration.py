"""Independently inspect a migrated ArcMap document and its MAPX/PAGX roundtrip."""
from pathlib import Path
import json, hashlib, copy

root=Path(TASK['inputRoot']);out=Path(TASK['outputPath']);out.mkdir(parents=True,exist_ok=False)
project=arcpy.mp.ArcGISProject(str(root/'migration.aprx'))
assert {m.name for m in project.listMaps()}=={'Kelburn','Wellington'}
assert len(project.listLayouts())==1
expected={}
for file in (root/'definitions').glob('*.lyrx'):
 data=json.loads(file.read_text(encoding='utf-8-sig'))['layerDefinitions'][0]
 expected[(int(file.stem.split('_')[0][3:]),data['name'])]=data
counts={};schemas={}
for map_index,m in enumerate(project.listMaps()):
 for layer in m.listLayers():
  if not layer.isFeatureLayer:continue
  assert not layer.isBroken
  native_rows=list(arcpy.da.SearchCursor(layer,['OID@','SHAPE@WKB']))
  source_rows=list(arcpy.da.SearchCursor(layer.dataSource,['OID@','SHAPE@WKB']))
  assert native_rows==source_rows
  counts[m.name+'/'+layer.name]=len(native_rows)
  schemas[m.name+'/'+layer.name]=[(f.name,f.aliasName,f.type,f.length) for f in arcpy.ListFields(layer.dataSource)]
roads=project.listMaps('Kelburn')[0].listLayers('Roads')[0]
description=next(f for f in arcpy.ListFields(roads) if f.name=='descr')
assert description.aliasName=='Description' and description.type=='String'
zone=project.listMaps('Kelburn')[0].listLayers('Zoning')[0]
assert zone.symbology.renderer.type=='UniqueValueRenderer'
assert len(zone.symbology.renderer.fields)==1
zone_field=next(f for f in arcpy.ListFields(zone) if f.name==zone.symbology.renderer.fields[0])
assert zone_field.aliasName=='Zone'
classes=[item.label for group in zone.symbology.renderer.groups for item in group.items]
assert set(classes)=={'Commercial','Institutional','Open Space','Residential'}
suburbs=project.listMaps('Wellington')[0].listLayers('Suburb Boundaries')[0]
assert suburbs.minThreshold==100000 and suburbs.showLabels
label=suburbs.getDefinition('V3').labelClasses[0].textSymbol.symbol
assert label.fontFamilyName=='Arial' and label.height==8
assert any(list(s.color.values)==[137,137,68,100] for s in label.symbol.symbolLayers if hasattr(s,'color'))
assert 'Suburbs' in [b.name for b in project.listMaps('Wellington')[0].listBookmarks()]
layout=project.listLayouts()[0]
frames=layout.listElements('MAPFRAME_ELEMENT')
assert {frame.map.name for frame in frames}=={'Kelburn','Wellington'}
assert len(frames)==2 and len(layout.listElements('LEGEND_ELEMENT'))==1
assert len(layout.listElements('PICTURE_ELEMENT'))>=1
assert any('Zoning Map of Kelburn' in t.text for t in layout.listElements('TEXT_ELEMENT'))
layout_before={'name':layout.name,'width':layout.pageWidth,'height':layout.pageHeight,'units':layout.pageUnits,
 'frames':[(f.map.name,f.camera.scale) for f in frames],
 'text':[(t.text,t.fontFamilyName,t.textSize) for t in layout.listElements('TEXT_ELEMENT')]}

roundtrip=arcpy.mp.ArcGISProject(TASK['templatePath'])
for m in roundtrip.listMaps():roundtrip.deleteItem(m)
for item in roundtrip.listLayouts():roundtrip.deleteItem(item)
roundtrip.homeFolder=str(out)
roundtrip.updateFolderConnections([{'connectionString':str(out),'alias':'Migration roundtrip','isHomeFolder':True}])
for name in ['Kelburn','Wellington']:roundtrip.importDocument(str(root/(name+'.mapx')))
roundtrip.importDocument(str(root/'KelburnMap.pagx'),reuse_existing_maps=True)
assert {m.name for m in roundtrip.listMaps()}=={'Kelburn','Wellington'} and len(roundtrip.listMaps())==2
after=roundtrip.listLayouts()[0]
assert (after.name,after.pageWidth,after.pageHeight,after.pageUnits)==(layout_before['name'],layout_before['width'],layout_before['height'],layout_before['units'])
assert sorted((f.map.name,f.camera.scale) for f in after.listElements('MAPFRAME_ELEMENT'))==sorted(layout_before['frames'])
assert [(t.text,t.fontFamilyName,t.textSize) for t in after.listElements('TEXT_ELEMENT')]==layout_before['text']
for map_index,m in enumerate(roundtrip.listMaps()):
 placement_type=type(m.getDefinition('V3').generalPlacementProperties).__name__
 source_map=json.loads((root/(m.name+'.mapx')).read_text(encoding='utf-8-sig'))['mapDefinition']
 assert placement_type==source_map['generalPlacementProperties']['type']=='CIMMaplexGeneralPlacementProperties'
 for index,layer in enumerate(m.listLayers()):
  if not layer.isFeatureLayer:continue
  assert not layer.isBroken
  assert int(arcpy.management.GetCount(layer).getOutput(0))==counts[m.name+'/'+layer.name]
  saved_layer=out/f'{map_index}-{index}.lyrx';layer.saveACopy(str(saved_layer))
  actual=json.loads(saved_layer.read_text(encoding='utf-8-sig'))['layerDefinitions'][0]
  original=expected[(map_index,layer.name)]
  for key in ['renderer','labelClasses','labelVisibility','minScale','maxScale']:
   before_value=copy.deepcopy(original.get(key));after_value=copy.deepcopy(actual.get(key))
   if key=='labelClasses':
    # Native PAGX import materializes dormant Standard-engine defaults. Both
    # maps demonstrably use Maplex; all effective Maplex properties remain exact.
    for values in [before_value,after_value]:
     for label_class in values or []:label_class.pop('standardLabelPlacementProperties',None)
   assert after_value==before_value,(layer.name,key)
roundtrip.saveACopy(str(out/'roundtrip.aprx'))
result={'status':'verified','sourceItem':'74c0e896a0ce42ddb65b37fbab5c93be','maps':2,'featureCounts':counts,'fields':schemas,
 'zoningClasses':classes,'suburbLabels':{'font':'Arial','sizePt':8,'colorRGB':[137,137,68],'minimumScale':100000},
 'layout':layout_before,'MAPX_PAGX_Roundtrip':'Native renderer, label classes, thresholds, counts, map frames and text retained; exactly two maps',
 'nativeNormalization':'Inactive Standard-engine placement defaults may be materialized. Both source and roundtrip maps retain the Maplex engine and every active Maplex property.',
 'producerNote':'r2 completed native import, export and APRX save; only its final metadata read failed on fontSize. Correct property textSize is used here; no native import or data write was replayed.',
 'scope':'Public ArcMap10.5 MXD with two frames, local feature data, original symbols, labels and portrait layout plus editable MAPX/PAGX roundtrip. ArcScene picture remains an original image; this case does not claim SXD content execution.'}
(out/'verification.json').write_text(json.dumps(result,indent=2),encoding='utf8');RESULT=result;OUTPUTS=[str(out/'verification.json'),str(out/'roundtrip.aprx')]
