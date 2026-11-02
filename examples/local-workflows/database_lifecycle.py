"""Synthetic attachments, editor tracking, schema and mobile archive lifecycle.

Use worker.script with a NEW TASK.outputPath. Existing business data are not inputs.
Native tools perform all mutations; SQLite is used only by the independent reader.
"""
from pathlib import Path
import json

out = Path(TASK['outputPath']).resolve()
out.mkdir(parents=True, exist_ok=False)
gdb = str(out / 'data.gdb')
arcpy.management.CreateFileGDB(str(out), 'data.gdb')
sites = str(Path(gdb) / 'sites')
arcpy.management.CreateFeatureclass(gdb, 'sites', 'POINT', has_z='ENABLED', spatial_reference=arcpy.SpatialReference(26909))
arcpy.management.AddField(sites, 'SiteID', 'TEXT', field_length=12)
arcpy.management.AddField(sites, 'DepthM', 'DOUBLE')
arcpy.management.AddField(sites, 'Obsolete', 'TEXT')
arcpy.management.AddGlobalIDs(sites)
arcpy.management.EnableAttachments(sites)
arcpy.management.EnableEditorTracking(sites, 'CreatedBy', 'CreatedAt', 'EditedBy', 'EditedAt', 'ADD_FIELDS', 'UTC')
arcpy.management.AddIndex(sites, 'SiteID', 'SiteID_lookup')
with arcpy.da.Editor(gdb):
    with arcpy.da.InsertCursor(sites, ['SHAPE@XYZ', 'SiteID', 'DepthM']) as cursor:
        cursor.insertRow([(500000, 4000000, 100), 'B01', 10.0])
        cursor.insertRow([(500100, 4000000, 110), 'B02', 20.0])
initial = {site: date.isoformat() for site, date in arcpy.da.SearchCursor(sites, ['SiteID', 'CreatedAt'])}
(out / 'initial-tracking.json').write_text(json.dumps(initial, indent=2), encoding='utf-8')
inputs = out / 'attachment-inputs'
inputs.mkdir()
contents = {
    'collar_A.txt': b'B01 collar: 500000 4000000 100\n',
    'log_A.txt': b'B01 log: sandstone 10m\n',
    'collar_B.txt': b'B02 collar: 500100 4000000 110\n',
    'collar_B_v2.txt': b'B02 collar revised: 500100 4000000 120\n',
}
for name, data in contents.items():
    (inputs / name).write_bytes(data)

def match_table(name, rows):
    table = str(Path(gdb) / name)
    arcpy.management.CreateTable(gdb, name)
    arcpy.management.AddField(table, 'SiteID', 'TEXT', field_length=12)
    arcpy.management.AddField(table, 'FileName', 'TEXT', field_length=120)
    with arcpy.da.InsertCursor(table, ['SiteID', 'FileName']) as cursor:
        for row in rows:
            cursor.insertRow(row)
    return table

matches = match_table('attachment_matches', [('B01', 'collar_A.txt'), ('B01', 'log_A.txt'), ('B02', 'collar_B.txt')])
arcpy.management.AddAttachments(sites, 'SiteID', matches, 'SiteID', 'FileName', str(inputs))
initial_exports = out / 'attachments-initial'
initial_exports.mkdir()
arcpy.management.ExportAttachments(sites, str(initial_exports), 'SiteID', 'ORIGINAL')
removals = match_table('attachment_removals', [('B01', 'collar_A.txt'), ('B02', 'collar_B.txt')])
arcpy.management.RemoveAttachments(sites, 'SiteID', removals, 'SiteID', 'FileName')
replacement = match_table('attachment_replacement', [('B02', 'collar_B_v2.txt')])
arcpy.management.AddAttachments(sites, 'SiteID', replacement, 'SiteID', 'FileName', str(inputs))
with arcpy.da.Editor(gdb):
    with arcpy.da.UpdateCursor(sites, ['SiteID', 'DepthM']) as cursor:
        for row in cursor:
            if row[0] == 'B01':
                row[1] = 12.5
                cursor.updateRow(row)
arcpy.management.AlterField(sites, 'DepthM', 'FinalDepthM', 'Hole depth (m)')
arcpy.management.AddField(sites, 'QC', 'TEXT', field_length=12)
arcpy.management.CalculateField(sites, 'QC', "'READY'", 'PYTHON3')
arcpy.management.DeleteField(sites, 'Obsolete')
final_exports = out / 'attachments-final'
final_exports.mkdir()
arcpy.management.ExportAttachments(sites, str(final_exports), 'SiteID', 'ORIGINAL')

# A mobile geodatabase is local and supports native history; FileGDB does not.
mobile = str(out / 'history.geodatabase')
arcpy.management.CreateMobileGDB(str(out), 'history.geodatabase')
history = str(Path(mobile) / 'history')
arcpy.management.CreateFeatureclass(mobile, 'history', 'POINT', spatial_reference=arcpy.SpatialReference(26909))
arcpy.management.AddField(history, 'SiteID', 'TEXT', field_length=12)
arcpy.management.AddField(history, 'ValueNum', 'DOUBLE')
with arcpy.da.InsertCursor(history, ['SHAPE@XY', 'SiteID', 'ValueNum']) as cursor:
    cursor.insertRow([(500000, 4000000), 'H01', 10.0])
    cursor.insertRow([(500100, 4000000), 'H02', 20.0])
arcpy.management.EnableArchiving(history)
with arcpy.da.Editor(mobile):
    with arcpy.da.UpdateCursor(history, ['SiteID', 'ValueNum']) as cursor:
        for row in cursor:
            if row[0] == 'H01':
                row[1] = 15.0
                cursor.updateRow(row)
            elif row[0] == 'H02':
                cursor.deleteRow()
with arcpy.da.Editor(mobile):
    with arcpy.da.InsertCursor(history, ['SHAPE@XY', 'SiteID', 'ValueNum']) as cursor:
        cursor.insertRow([(500200, 4000000), 'H03', 30.0])
RESULT = {'sites': sites, 'mobileHistory': history, 'nativeToolsUsed': ['EnableAttachments', 'AddAttachments', 'RemoveAttachments', 'ExportAttachments', 'EnableEditorTracking', 'AddIndex', 'AlterField', 'DeleteField', 'CreateMobileGDB', 'EnableArchiving'], 'verification': 'Independent verify_database_lifecycle.py must reopen and compare native contents'}
OUTPUTS = [sites, history, str(final_exports)]
