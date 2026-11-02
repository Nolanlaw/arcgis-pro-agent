"""Load native temporal LRS routes and registered point events; persist each step."""
from pathlib import Path
import datetime as dt
import json

out = Path(TASK['outputPath']); out.mkdir(parents=True, exist_ok=False)
gdb = Path(TASK['gdbPath'])
fd = gdb / 'ControlLRS'
sr = arcpy.SpatialReference(26909)
arcpy.CheckOutExtension('LocationReferencing')
steps = []


def record(label, result=None):
    detail = {'step': label, 'messages': arcpy.GetMessages()}
    if result is not None:
        detail['outputs'] = [str(result.getOutput(i)) for i in range(result.outputCount)]
    steps.append(detail)
    (out / 'steps.json').write_text(json.dumps(steps, indent=2), encoding='utf8')


for name, end_measure in [('RoutesM', 1000.), ('RoutesKM', 1.)]:
    source = str(gdb / ('Input' + name))
    arcpy.management.CreateFeatureclass(str(gdb), Path(source).name, 'POLYLINE',
                                      has_z='ENABLED', has_m='ENABLED', spatial_reference=sr)
    for field, kind in [('RouteID', 'TEXT'), ('RouteName', 'TEXT'),
                        ('FromDate', 'DATE'), ('ToDate', 'DATE')]:
        arcpy.management.AddField(source, field, kind)
    geometry = arcpy.Polyline(arcpy.Array([arcpy.Point(500000, 4000000, 0, 0),
                                          arcpy.Point(501000, 4000000, 0, end_measure)]), sr, True, True)
    with arcpy.da.InsertCursor(source, ['SHAPE@', 'RouteID', 'RouteName', 'FromDate', 'ToDate']) as cursor:
        cursor.insertRow((geometry, 'R1', 'Control route', dt.datetime(2020, 1, 1), None))
    result = arcpy.locref.AppendRoutes(source, str(fd / name), 'RouteID', 'RouteName',
        'FromDate', 'ToDate', load_type='ADD', load_field='ROUTE_ID',
        consider_existing_centerlines='CONSIDER' if name == 'RoutesKM' else 'DO_NOT_CONSIDER',
        allow_partial_loading='DO_NOT_ALLOW')
    record('append-' + name, result)
    assert int(arcpy.management.GetCount(str(fd / name)).getOutput(0)) == 1

for name, behavior in [('StayPoints', 'STAY_PUT'), ('MovePoints', 'MOVE')]:
    result = arcpy.locref.CreateLRSEvent(str(fd / 'RoutesM'), name, 'POINT', 'EventID',
        'RouteID', 'FromDate', 'ToDate', 'LocationError', 'Measure')
    record('register-' + name, result)
    event = str(fd / name)
    assert arcpy.Exists(event), [str(result.getOutput(i)) for i in range(result.outputCount)]
    result = arcpy.locref.ModifyEventBehaviorRules(event, calibrate_rule=behavior)
    record('behavior-' + name, result)
    source = str(gdb / ('Input' + name))
    arcpy.management.CreateTable(str(gdb), Path(source).name)
    for field, kind in [('EventID', 'TEXT'), ('RouteID', 'TEXT'), ('FromDate', 'DATE'),
                        ('ToDate', 'DATE'), ('Measure', 'DOUBLE')]:
        arcpy.management.AddField(source, field, kind)
    with arcpy.da.InsertCursor(source, ['EventID', 'RouteID', 'FromDate', 'ToDate', 'Measure']) as cursor:
        cursor.insertRow((name + '-E1', 'R1', dt.datetime(2020, 1, 1), None, 400.))
    mappings = arcpy.FieldMappings()
    for field in ['EventID', 'RouteID', 'FromDate', 'ToDate', 'Measure']:
        fm = arcpy.FieldMap(); fm.addInputField(source, field)
        output = fm.outputField; output.name = field; fm.outputField = output
        mappings.addFieldMap(fm)
    record('append-' + name, arcpy.locref.AppendEvents(source, event, mappings,
        load_type='ADD', generate_event_ids='NO_GENERATE_EVENT_IDS'))
    assert int(arcpy.management.GetCount(event).getOutput(0)) == 1

snapshot = {}
for name in ['RoutesM', 'RoutesKM', 'CalibrationPoint', 'StayPoints', 'MovePoints']:
    path = str(fd / name)
    fields = [f.name for f in arcpy.ListFields(path) if f.type not in ['Geometry', 'Blob', 'Raster']]
    rows = [dict(zip(fields, row)) for row in arcpy.da.SearchCursor(path, fields)]
    geometry = [json.loads(row[0]) if row[0] else None for row in arcpy.da.SearchCursor(path, ['SHAPE@JSON'])]
    snapshot[name] = {'attributes': rows, 'geometry': geometry}
result = {'status': 'native_routes_and_registered_events_loaded', 'gdb': str(gdb),
          'sourceStart': '2020-01-01', 'snapshot': snapshot, 'steps': steps}
(out / 'manifest.json').write_text(json.dumps(result, indent=2, default=str), encoding='utf8')
RESULT = result; OUTPUTS = [str(out / 'manifest.json')]
