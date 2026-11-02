"""Persist a native DBMS query layer using an existing, authorized connection.

Run with worker.script. TASK requires connectionFile, query, oidFields, shapeType,
wkid, templatePath and a NEW outputPath. Passwords belong in the connection file,
not TASK or job receipts. Use a database account restricted to the intended data.
Set copyToFileGDB=true only when an output working copy is wanted.
"""
from pathlib import Path
import json

connection = Path(TASK['connectionFile']).resolve(strict=True)
template = Path(TASK['templatePath']).resolve(strict=True)
out = Path(TASK['outputPath']).resolve()
out.mkdir(parents=True, exist_ok=False)
wkid = int(TASK['wkid'])
layer_name = TASK.get('layerName', 'Database query')
query = TASK['query']

# ArcGIS validates the SQL and its single geometry type/SRID. Account permissions
# determine database access; this recipe does not grant privileges or edit data.
layer = arcpy.management.MakeQueryLayer(
    str(connection), layer_name, query,
    oid_fields=TASK['oidFields'], shape_type=TASK['shapeType'],
    srid=str(wkid), spatial_reference=arcpy.SpatialReference(wkid),
    spatial_properties='DEFINE_SPATIAL_PROPERTIES',
    z_values='INCLUDE_Z_VALUES' if TASK.get('hasZ', False) else 'DO_NOT_INCLUDE_Z_VALUES',
).getOutput(0)
layer_file = str(out / 'query.lyrx')
arcpy.management.SaveToLayerFile(layer, layer_file, 'ABSOLUTE')

project = arcpy.mp.ArcGISProject(str(template))
map_obj = project.createMap('Database query', 'MAP')
map_obj.spatialReference = arcpy.SpatialReference(wkid)
map_obj.addLayer(arcpy.mp.LayerFile(layer_file))
project_path = str(out / 'query.aprx')
project.saveACopy(project_path)

copy_path = None
if TASK.get('copyToFileGDB', False):
    arcpy.management.CreateFileGDB(str(out), 'working_copy.gdb')
    copy_path = str(out / 'working_copy.gdb' / 'query_result')
    arcpy.management.CopyFeatures(layer, copy_path)

info = arcpy.Describe(layer)
RESULT = {
    'query': query, 'count': int(arcpy.management.GetCount(layer)[0]),
    'wkid': info.spatialReference.factoryCode, 'shapeType': info.shapeType,
    'hasZ': info.hasZ, 'project': project_path, 'layerFile': layer_file,
    'workingCopy': copy_path,
    'databaseMutations': False,
    'verification': 'Reopen in a separate job and compare to independently executed server SQL',
}
(out / 'query-result.json').write_text(json.dumps(RESULT, indent=2), encoding='utf-8')
OUTPUTS = [project_path, layer_file] + ([copy_path] if copy_path else [])
