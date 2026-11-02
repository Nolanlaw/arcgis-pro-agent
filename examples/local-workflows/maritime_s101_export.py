"""Export a working copy of a native S-101 workspace.

This is a development test workflow, not a signed navigation product. Export
metadata is updated only in the new working-copy geodatabase.
"""
from pathlib import Path
import json

out = Path(TASK['outputPath'])
out.mkdir(parents=True, exist_ok=False)
source, catalogue = TASK['inputPath'], TASK['featureCatalogue']
stages = []
def stage(name):
    stages.append(name)
    (out/'stages.json').write_text(json.dumps(stages, indent=2), encoding='utf8')
state = arcpy.CheckExtension('Nautical')
if state not in ['Available', 'CheckedOut']:
    raise RuntimeError('ArcGIS Maritime license unavailable: '+state)
export_gdb = str(out/'export.gdb')
arcpy.management.Copy(source, export_gdb)
products = list(arcpy.da.SearchCursor(str(Path(export_gdb)/'ProductDefinitions'), ['DSNM']))
assert len(products) == 1
product = products[0][0]
exports = out/'exports'
exports.mkdir()
stage('before_export')
arcpy.maritime.ExportS101Cell(catalogue, export_gdb, product, 'NEW_DATASET', str(exports),
    sample_export='OFFICIAL_EXPORT', suppress_exchange_set='GENERATE_EXCHANGE_SET')
stage('export_returned')
cells = list(exports.rglob('*.000'))
assert len(cells) == 1
# Reimport in a separate worker.script job with maritime_s101.py. Keeping
# the phases separate also preserves the successfully exported cell if a
# later native catalogue/schema operation terminates its worker process.
result = dict(status='native_export_requires_independent_readback', product=product,
    cell=str(cells[0]), source=source, navigationUse=False,
    exportMessages=arcpy.GetMessages())
(out/'manifest.json').write_text(json.dumps(result, indent=2), encoding='utf8')
RESULT = result
OUTPUTS = [str(out/'manifest.json'), str(cells[0])]
