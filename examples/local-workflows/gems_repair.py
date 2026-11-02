"""Use the original USGS GeMS toolbox for error detection and repair readback."""
from pathlib import Path
import json,os,hashlib,html,sys
sys.dont_write_bytecode=True
out=Path(TASK['outputPath']).resolve();out.mkdir(parents=True,exist_ok=False)
upstream=Path(TASK['gemsSource']).resolve();tbx=upstream/'GeMS_Tools.tbx'
assert tbx.is_file() and (upstream/'LICENSE.md').is_file()
toolbox=arcpy.ImportToolbox(str(tbx),'GeMSAcceptance2137')
toolbox.CreateDatabase(str(out),'geology',arcpy.SpatialReference(26909),'OrientationPoints',0,False,False,False,True)
db=out/'geology.gdb';polys=str(db/'GeologicMap/MapUnitPolys');dmu=str(db/'DescriptionOfMapUnits')
coords=[(500000,4000000),(500100,4000000),(500100,4000100),(500000,4000100),(500000,4000000)]
poly=arcpy.Polygon(arcpy.Array([arcpy.Point(*xy) for xy in coords]),arcpy.SpatialReference(26909))
with arcpy.da.InsertCursor(polys,['SHAPE@','MapUnitPolys_ID','MapUnit','IdentityConfidence','DataSourceID']) as c:c.insertRow([poly,'MUP_1','QMISS','certain','DS_1'])
with arcpy.da.InsertCursor(str(db/'DataSources'),['DataSources_ID','Source','URL']) as c:c.insertRow(['DS_1','Synthetic validation control, not a submitted geologic map','https://github.com/DOI-USGS/gems-tools-pro'])
with arcpy.da.InsertCursor(str(db/'Glossary'),['Glossary_ID','Term','Definition','DefinitionSourceID']) as c:c.insertRow(['GL_1','certain','Control certainty value','DS_1'])
before_geometry=hashlib.sha256(next(arcpy.da.SearchCursor(polys,['SHAPE@JSON']))[0].encode()).hexdigest()
def validate(name):
 folder=out/name;folder.mkdir();cwd=Path.cwd()
 try:
  os.chdir(upstream/'Scripts')
  # Run original topology checks too. Embedded FGDC metadata is independently
  # covered by the metadata workflow; no Level 2/3 compliance claim is made here.
  result=toolbox.ValidateDatabase(str(db),str(folder),'#',False,True,False,False,False,False,False)
 finally:os.chdir(cwd)
 errors=next(folder.glob('*ValidationErrors*.html'));text=errors.read_text(encoding='utf-8-sig')
 section=html.unescape(text.split('name=UnitsMissing2',1)[1].split('<h4',1)[0]) if 'name=UnitsMissing2' in text else ''
 return {'errors':str(errors.relative_to(out)),'missingUnitSection':section,'messages':result.getMessages(),'html':[str(p.relative_to(out)) for p in folder.glob('*.html')]}
before=validate('before');assert 'QMISS' in before['missingUnitSection']
with arcpy.da.InsertCursor(dmu,['DescriptionOfMapUnits_ID','MapUnit','Name','FullName','Age','Description','HierarchyKey','DescriptionSourceID']) as c:c.insertRow(['DMU_1','QMISS','Control alluvium','Synthetic alluvium','Quaternary','Added to repair a deliberately missing map-unit definition.','01','DS_1'])
after=validate('after');assert 'QMISS' not in after['missingUnitSection']
assert hashlib.sha256(next(arcpy.da.SearchCursor(polys,['SHAPE@JSON']))[0].encode()).hexdigest()==before_geometry
manifest={'upstream':'https://github.com/DOI-USGS/gems-tools-pro/tree/v2.13.7','toolboxSHA256':hashlib.sha256(tbx.read_bytes()).hexdigest(),'version':'2.13.7','before':before,'after':after,'polygonGeometrySHA256':before_geometry,'topologyChecked':True,'metadataChecked':False,'scope':'Targeted DMU repair acceptance; other reported issues retained. No whole-map compliance claim.'}
(out/'manifest.json').write_text(json.dumps(manifest,indent=2),encoding='utf8')
RESULT={'status':'created','originalValidatorDetectedQMISS':True,'repairedAndRevalidated':True,'topologyChecked':True};OUTPUTS=[str(out)]
