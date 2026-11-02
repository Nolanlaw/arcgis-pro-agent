"""Apply original CC0 FGDC textures to native sections and columns."""
from pathlib import Path
import base64,json,hashlib,shutil
out=Path(TASK['outputPath']).resolve();out.mkdir(parents=True,exist_ok=False)
source=Path(TASK['atlasRoot']).resolve();assets=Path(TASK['patternRoot']).resolve();provenance=json.loads((assets/'PROVENANCE.json').read_text())
expected={'K1':607,'J2':627,'T3':717};p=arcpy.mp.ArcGISProject(str(source/'geologic-atlas.aprx'))
arcpy.management.Copy(str(source/'geology.gdb'),str(out/'geology.gdb'))
p.updateConnectionProperties(str(source/'geology.gdb'),str(out/'geology.gdb'));p.homeFolder=str(out);p.defaultGeodatabase=str(out/'geology.gdb');p.updateFolderConnections([{'connectionString':str(out),'alias':'Geology','isHomeFolder':True}])
applied=[]
for m in p.listMaps():
 if not ('section' in m.name.lower() or 'column' in m.name.lower()):continue
 for layer in m.listLayers():
  if not layer.isFeatureLayer:continue
  c=layer.getDefinition('V3')
  for group in c.renderer.groups:
   for entry in group.classes:
    unit=entry.values[0].fieldValues[0];idx=expected[unit];raw=(assets/(str(idx)+'.png')).read_bytes();record=next(f for f in provenance['pngFiles'] if f['id']==idx)
    assert hashlib.sha256(raw).hexdigest()==record['SHA256']
    fill=arcpy.cim.CreateCIMObjectFromClassName('CIMPictureFill','V3');fill.enable=True;fill.url='data:image/png;base64,'+base64.b64encode(raw).decode('ascii');fill.height=24;fill.scaleX=1;fill.textureFilter='Final'
    symbol=entry.symbol.symbol;symbol.symbolLayers=[fill,*symbol.symbolLayers];applied.append({'map':m.name,'unit':unit,'FGDC':idx,'SHA256':record['SHA256']})
  layer.setDefinition(c)
for m in p.listMaps():
 for layer in m.listLayers():assert not layer.isBroken,layer.name
p.saveACopy(str(out/'geologic-atlas.aprx'))
pdf=arcpy.mp.PDFDocumentCreate(str(out/'geologic-atlas.pdf'))
for i,layout in enumerate(p.listLayouts()):
 file=out/('page'+str(i+1)+'.pdf');export=arcpy.mp.CreateExportFormat('PDF',str(file));export.resolution=240;export.embedFonts=True;layout.export(export);pdf.appendPages(str(file))
pdf.saveAndClose()
shutil.copyfile(assets/'LICENSE',out/'FGDC-patterns-LICENSE.txt');shutil.copyfile(assets/'PROVENANCE.json',out/'FGDC-patterns-PROVENANCE.json')
(out/'manifest.json').write_text(json.dumps({'patterns':applied,'sourceCommit':provenance['commit'],'license':'CC0-1.0','scope':'Original lithology patterns607sandstone/627limestone/717basalt, confined to stratigraphic columns/sections as FGDC guidance; no glyph font dependency'},indent=2),encoding='utf8')
RESULT={'status':'created','nativePatternLayers':len(applied),'pdf':str(out/'geologic-atlas.pdf')};OUTPUTS=[str(out)]
