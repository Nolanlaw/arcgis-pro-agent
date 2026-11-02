from pathlib import Path
import json,hashlib,base64,uuid
r=Path(TASK['inputRoot']).resolve();m=json.loads((r/'manifest.json').read_text());assert len(m['patterns'])==6
p=arcpy.mp.ArcGISProject(str(r/'geologic-atlas.aprx'));probe=r/('independent-'+uuid.uuid4().hex[:8]);probe.mkdir();found=[]
for mp in p.listMaps():
 for layer in mp.listLayers():
  assert not layer.isBroken
  if not ('section' in mp.name.lower() or 'column' in mp.name.lower()) or not layer.isFeatureLayer:continue
  file=probe/(str(len(found))+'.lyrx');layer.saveACopy(str(file));c=json.loads(file.read_text(encoding='utf-8-sig'))['layerDefinitions'][0]
  for group in c['renderer']['groups']:
   for entry in group['classes']:
    unit=entry['values'][0]['fieldValues'][0];fill=entry['symbol']['symbol']['symbolLayers'][0];assert fill['type']=='CIMPictureFill' and fill['height']==24
    raw=base64.b64decode(fill['url'].split(',',1)[1]);record=next(x for x in m['patterns'] if x['map']==mp.name and x['unit']==unit);assert hashlib.sha256(raw).hexdigest()==record['SHA256'];found.append([mp.name,unit,record['FGDC']])
assert len(found)==6
RESULT={'status':'passed','nativeEmbeddedStandardPatterns':found,'selfContainedLayerDefinition':True,'license':'CC0-1.0','separateNativeProjectReadback':True,'scope':'Native bitmap fills preserve exact source pixels; original editable SVG assets retained separately, PDF visual check separately'};OUTPUTS=[str(probe)]
