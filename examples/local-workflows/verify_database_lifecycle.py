"""Independent native readback for database_lifecycle.py; no imports from it."""
from pathlib import Path
import hashlib
import json
import sqlite3

root = Path(TASK['inputRoot']).resolve()
gdb = str(root / 'data.gdb')
sites = str(Path(gdb) / 'sites')
description = arcpy.Describe(sites)
assert description.editorTrackingEnabled
assert description.isTimeInUTC
fields = {f.name: f for f in arcpy.ListFields(sites)}
assert 'FinalDepthM' in fields and 'DepthM' not in fields
assert fields['FinalDepthM'].aliasName == 'Hole depth (m)'
assert 'Obsolete' not in fields and 'QC' in fields
indexes = [i for i in arcpy.ListIndexes(sites) if [f.name for f in i.fields] == ['SiteID']]
assert indexes, 'SiteID lookup index lost'
records = {}
for row in arcpy.da.SearchCursor(sites, ['SiteID', 'FinalDepthM', 'GlobalID', 'CreatedBy', 'CreatedAt', 'EditedBy', 'EditedAt', 'QC']):
    site, depth, guid, creator, created, editor, edited, quality = row
    assert creator and editor and created is not None and edited >= created
    assert quality == 'READY'
    records[site] = {'depth': depth, 'guid': guid.strip('{}').lower(), 'created': created.isoformat(), 'edited': edited.isoformat()}
assert {k: v['depth'] for k, v in records.items()} == {'B01': 12.5, 'B02': 20.0}
initial = json.loads((root / 'initial-tracking.json').read_text(encoding='utf-8'))
assert {k: v['created'] for k, v in records.items()} == initial
guid_to_site = {v['guid']: k for k, v in records.items()}
expected = {
    ('B01', 'log_A.txt'): b'B01 log: sandstone 10m\n',
    ('B02', 'collar_B_v2.txt'): b'B02 collar revised: 500100 4000000 120\n',
}
actual = {}
attachment_table = str(Path(gdb) / 'sites__ATTACH')
for guid, name, size, blob in arcpy.da.SearchCursor(attachment_table, ['REL_GLOBALID', 'ATT_NAME', 'DATA_SIZE', 'DATA']):
    site = guid_to_site[guid.strip('{}').lower()]
    data = bytes(blob)
    assert size == len(data)
    assert (site, name) not in actual, 'Duplicate attachment'
    actual[(site, name)] = data
assert actual == expected, 'Attachment association or bytes differ from independent fixture'
exported = {(p.parent.name, p.name): p.read_bytes() for p in (root / 'attachments-final').rglob('*.txt')}
assert exported == expected
initial_export = {(p.parent.name, p.name): p.read_bytes() for p in (root / 'attachments-initial').rglob('*.txt')}
assert initial_export == {
    ('B01', 'collar_A.txt'): b'B01 collar: 500000 4000000 100\n',
    ('B01', 'log_A.txt'): b'B01 log: sandstone 10m\n',
    ('B02', 'collar_B.txt'): b'B02 collar: 500100 4000000 110\n',
}
for name, data in [('collar_A.txt', b'B01 collar: 500000 4000000 100\n'), ('log_A.txt', b'B01 log: sandstone 10m\n'), ('collar_B.txt', b'B02 collar: 500100 4000000 110\n')]:
    assert (root / 'attachment-inputs' / name).read_bytes() == data
mobile = root / 'history.geodatabase'
history = str(mobile / 'history')
assert arcpy.Describe(history).isArchived
current = dict(arcpy.da.SearchCursor(history, ['SiteID', 'ValueNum']))
assert current == {'H01': 15.0, 'H03': 30.0}
with sqlite3.connect(mobile.as_uri() + '?mode=ro', uri=True) as db:
    raw_history = db.execute('SELECT SiteID, ValueNum, GDB_FROM_DATE, GDB_TO_DATE FROM history').fetchall()
assert sorted((r[0], r[1]) for r in raw_history) == [('H01', 10.0), ('H01', 15.0), ('H02', 20.0), ('H03', 30.0)]
assert all(r[2] is not None and r[3] is not None for r in raw_history)
open_dates = {r[3] for r in raw_history if (r[0], r[1]) in [('H01', 15.0), ('H03', 30.0)]}
assert len(open_dates) == 1
assert all(r[3] not in open_dates for r in raw_history if (r[0], r[1]) in [('H01', 10.0), ('H02', 20.0)])
RESULT = {
    'status': 'passed', 'sites': len(records), 'attachmentBeforeCount': len(initial_export), 'attachmentAfterCount': len(actual),
    'attachmentAssociationsAndBytes': 'verified', 'editorTrackingUTC': True, 'creationDatesPreserved': True,
    'schemaAndIndex': 'verified', 'archiveCurrentRows': len(current), 'archiveStoredVersions': len(raw_history),
    'archivePreservesUpdatedAndDeletedRows': True, 'independentReopen': True,
    'attachmentHashes': {site + '/' + name: hashlib.sha256(data).hexdigest() for (site, name), data in actual.items()},
}
OUTPUTS = []
