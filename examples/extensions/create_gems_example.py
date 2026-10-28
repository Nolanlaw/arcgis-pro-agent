"""Call the pinned original USGS toolbox, then inspect native schema products."""
import json
from pathlib import Path
import arcpy
base=Path(__file__).resolve().parent
source=base/'upstream/gems-2.13.7/gems-tools-pro-2.13.7'
output=Path(TASK['outputPath']).resolve();output.mkdir(parents=True,exist_ok=False)
report={'source':str(source),'phase':'before_import'}
def checkpoint():
    (output/'report.json').write_text(json.dumps(report,indent=2,default=str),encoding='utf-8')
checkpoint()
toolbox=arcpy.ImportToolbox(str(source/'GeMS_Tools.tbx'),'USGSGeMS2137')
report['phase']='before_original_CreateDatabase';checkpoint()
with arcpy.EnvManager(overwriteOutput=False,parallelProcessingFactor='0'):
    result=toolbox.CreateDatabase(str(output),'synthetic',arcpy.SpatialReference(26909),'OrientationPoints',1,False,False,False,True)
database=output/'synthetic.gdb';assert arcpy.Exists(str(database))
expected={'GeologicMap/MapUnitPolys':'Polygon','GeologicMap/ContactsAndFaults':'Polyline','GeologicMap/OrientationPoints':'Point'}
features=[]
for relative,shape in expected.items():
    target=str(database/relative);description=arcpy.Describe(target)
    assert description.shapeType==shape and description.spatialReference.factoryCode==26909
    assert int(arcpy.management.GetCount(target)[0])==0
    features.append({'path':target,'shapeType':description.shapeType,'wkid':description.spatialReference.factoryCode,'fields':[f.name for f in description.fields]})
tables={name:int(arcpy.management.GetCount(str(database/name))[0]) for name in ['DescriptionOfMapUnits','DataSources','Glossary','GeoMaterialDict']}
assert tables['GeoMaterialDict']>0
assert arcpy.Exists(str(database/'CrossSectionA'))
report.update(phase='completed',status='passed',database=str(database),features=features,tables=tables,crossSectionDataset='CrossSectionA',messages=result.getMessages(),scope='Native GeMS schema creation; empty template is not a validated geologic map')
checkpoint();RESULT=report;OUTPUTS=[str(database),str(output/'report.json')]
