"""Create an S-100 schema and import a declared S-101 test cell natively.

Use the appropriate official feature catalogue for the cell's edition. This
does not install or alter Maritime product files. Preserve native warnings;
IHO development test cells are not navigation products or blanket conformance
certificates.
"""
from pathlib import Path
import hashlib
import json
import xml.etree.ElementTree as ET

out = Path(TASK['outputPath'])
out.mkdir(parents=True, exist_ok=False)
catalogue, cell = Path(TASK['featureCatalogue']), Path(TASK['baseCell'])
hashes = {str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in [catalogue, cell]}
root = ET.parse(catalogue).getroot()
edition = next(e.text for e in root if e.tag.rsplit('}', 1)[-1] == 'versionNumber')
gdb = out/'s101.gdb'
arcpy.management.CreateFileGDB(str(out), gdb.name)
stages = []
def stage(name):
    stages.append(name)
    (out/'stages.json').write_text(json.dumps(stages, indent=2), encoding='utf8')
state = arcpy.CheckExtension('Nautical')
if state not in ['Available', 'CheckedOut']:
    raise RuntimeError('ArcGIS Maritime license is not available: '+state)
# Pro 3.7 no longer uses Concurrent Use CheckOut/CheckInExtension calls.
with arcpy.EnvManager(XYResolution='0.00000001 DecimalDegrees',
            XYTolerance='0.000000035355339 DecimalDegrees', parallelProcessingFactor='0'):
        stage('before_native_catalogue_import')
        arcpy.maritime.ImportS100FeatureCatalogue(str(catalogue), str(gdb),
            coordinate_system=arcpy.SpatialReference(4326))
        stage('catalogue_import_returned')
        stage('before_native_cell_import')
        arcpy.maritime.ImportS100Cell(str(catalogue), str(cell), str(gdb),
            create_s57_product=TASK.get('createS57Product', 'DO_NOT_CREATE_S57_PRODUCT'))
        stage('cell_import_returned')
# Keep mutation and independent readback in separate worker processes.
result = dict(status='native_import_created_requires_readback', edition=edition,
    nativeVersion=arcpy.GetInstallInfo()['Version'], workspace=str(gdb),
    nativeMessages=arcpy.GetMessages(), sourceHashes=hashes, navigationUse=False)
assert all(hashlib.sha256(Path(p).read_bytes()).hexdigest() == h for p, h in hashes.items())
(out/'manifest.json').write_text(json.dumps(result, indent=2), encoding='utf8')
RESULT = {k: v for k, v in result.items() if k != 'sourceHashes'}
OUTPUTS = [str(out/'manifest.json'), str(gdb)]
