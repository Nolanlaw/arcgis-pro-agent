"""Verify the original USGS validator rejects a deliberately orphaned map unit."""
import html,json,os
from pathlib import Path
import arcpy
base=Path(__file__).resolve().parent;output=Path(TASK['outputPath']).resolve();output.mkdir(parents=True,exist_ok=False)
source=base/'upstream/gems-2.13.7/gems-tools-pro-2.13.7';database=output/'negative.gdb'
arcpy.management.Copy(str(Path(TASK['sourceDatabase']).resolve()),str(database))
polygons=str(database/'GeologicMap/MapUnitPolys');sr=arcpy.SpatialReference(26909)
shape=arcpy.Polygon(arcpy.Array([arcpy.Point(x,y) for x,y in [(500010,7000010),(500030,7000010),(500030,7000030),(500010,7000030),(500010,7000010)]]),sr)
with arcpy.da.InsertCursor(polygons,['SHAPE@','MapUnitPolys_ID','MapUnit']) as cursor:cursor.insertRow([shape,'poly_missing_dmu','QMISS'])
reports=output/'reports';reports.mkdir()
state={'phase':'before_validator','database':str(database),'knownViolation':'QMISS has no DescriptionOfMapUnits entry','topologyChecked':False,'metadataChecked':False}
(output/'report.json').write_text(json.dumps(state,indent=2),encoding='utf-8')
toolbox=arcpy.ImportToolbox(str(source/'GeMS_Tools.tbx'),'USGSGeMS2137')
old_cwd=Path.cwd()
try:
    os.chdir(source/'Scripts')  # The original validator resolves its Jinja templates from cwd.
    result=toolbox.ValidateDatabase(str(database),str(reports),'#',False,True,True,False,False,False,False)
finally:
    os.chdir(old_cwd)
files=list(reports.glob('*.html'));assert len(files)>=2
content='\n'.join(path.read_text(encoding='utf-8') for path in files)
error_file=next(path for path in files if 'ValidationErrors' in path.name)
error_content=error_file.read_text(encoding='utf-8')
missing_units=error_content.split('name=UnitsMissing2',1)[1].split('<h4',1)[0]
assert 'QMISS' in html.unescape(missing_units)
assert 'This database may be' in content and 'LEVEL 1 COMPLIANT' in content
assert 'This database is <a href=#Level2>' not in content and 'This database is <a href=#Level3>' not in content
state.update(phase='completed',status='passed',knownViolationDetected=True,incorrectLevel2Or3Claim=False,reports=[str(path) for path in files],messages=result.getMessages())
(output/'report.json').write_text(json.dumps(state,indent=2),encoding='utf-8')
RESULT=state;OUTPUTS=[str(path) for path in files]+[str(output/'report.json')]
