"""Validate explicit PRB exchange JSON and build a NEW native geodatabase.

worker.script: inputPackage, outputPath. Adjacent profile pins the process rules
and the selected historical exchange schema; originals are read only. This is an
exchange adapter, not a parser for proprietary DGSS projects or a blanket national
submission certificate. Project dictionary values are preserved, not invented.
"""
from pathlib import Path
from collections import defaultdict
import hashlib
import json
import math
import re


def validate_package(data):
    issues = []
    def issue(code, detail):
        issues.append({'code': code, 'detail': detail})
    if data.get('schema') != 'prb-exchange/v1' or data.get('exchangeSchemaVersion') != 'DD2006-06':
        issue('VERSION', 'Select the explicit supported exchange schema')
    if not re.fullmatch(r'[A-N](?:4[3-9]|5[0-3])[B-HZ][0-9]{6}', data.get('sheetCode', '')):
        issue('SHEET_CODE', 'Expected an explicit ten-character map-sheet code')
    points = data.get('points', [])
    ids = [p['pointId'] for p in points]
    if len(ids) != len(set(ids)):
        issue('DUPLICATE_POINT', 'Point identifiers must be unique within the sheet')
    by_id = {p['pointId']: p for p in points}
    units = data.get('units', {})
    for p in points:
        if not re.fullmatch(r'[A-Za-z]+[0-9]+', p['pointId']) or not re.fullmatch(r'[A-Za-z]+[0-9]+', p['routeId']):
            issue('IDENTIFIER', p['pointId'])
        if p['unitCode'] not in units:
            issue('UNIT_CODE', p['pointId'])
    intervals = defaultdict(list)
    for r in data.get('routes', []):
        intervals[(r['routeId'], r['fromPoint'], r['toPoint'])].append(r)
    for (route_id, start, end), rows in intervals.items():
        rows.sort(key=lambda r: r['sequence'])
        if [r['sequence'] for r in rows] != list(range(1, len(rows) + 1)):
            issue('R_SEQUENCE', [route_id, start, end])
        if start not in by_id or end not in by_id:
            issue('R_POINT_REFERENCE', [start, end])
            continue
        chain = [rows[0]['coordinates'][0], rows[-1]['coordinates'][-1]]
        if chain != [by_id[start]['coordinates'], by_id[end]['coordinates']]:
            issue('R_ENDPOINT', [start, end])
        for a, b in zip(rows, rows[1:]):
            if a['coordinates'][-1] != b['coordinates'][0]:
                issue('R_DISCONTINUITY', [a['sequence'], b['sequence']])
    b_groups = defaultdict(list)
    for b in data.get('boundaries', []):
        b_groups[(b['routeId'], b['anchorPoint'])].append(b['sequence'])
        if b['anchorPoint'] not in by_id:
            issue('B_POINT_REFERENCE', b['anchorPoint'])
        if b['coordinates'][0] == b['coordinates'][-1]:
            issue('B_SINGLE_CLOSED_PROCESS', b['anchorPoint'])
        if b['leftUnit'] not in units or b['rightUnit'] not in units:
            issue('UNIT_CODE', 'B boundary sides')
        if b['boundaryCode'] not in data.get('boundaryCodes', {}):
            issue('BOUNDARY_CODE', b['boundaryCode'])
    for key, seq in b_groups.items():
        start = 0 if 0 in seq else 1
        if sorted(seq) != list(range(start, start + len(seq))):
            issue('B_SEQUENCE', key)
    for polygon in data.get('polygons', []):
        if polygon['unitCode'] not in units:
            issue('UNIT_CODE', polygon['sourceId'])
        if polygon['coordinates'][0] != polygon['coordinates'][-1]:
            issue('POLYGON_NOT_CLOSED', polygon['sourceId'])
    for records in (points, data.get('routes', []), data.get('boundaries', []), data.get('polygons', [])):
        for record in records:
            coords = [record['coordinates']] if record in points else record['coordinates']
            if not coords or any(len(c) != 2 or not all(isinstance(v, (int, float)) and math.isfinite(v) for v in c) for c in coords):
                issue('COORDINATES', 'Finite explicit XY coordinates required')
    return issues


def build(arcpy, task):
    source = Path(task['inputPackage']).resolve(strict=True)
    original = source.read_bytes()
    data = json.loads(original.decode('utf-8-sig'))
    profile = json.loads(Path(__file__).with_name('prb_exchange_profile.json').read_text(encoding='utf-8'))
    issues = validate_package(data)
    if issues:
        return {'status': 'rejected', 'issues': issues, 'databaseCreated': False}, []
    sr_in, sr = arcpy.SpatialReference(data['sourceWkid']), arcpy.SpatialReference(data['targetWkid'])
    if sr.type != 'Projected' or 'CGCS2000' not in sr.name or 'Gauss' not in sr.projectionName:
        raise ValueError('Select an explicit CGCS2000 Gauss-Kruger target coordinate system')
    if sr_in.GCS.factoryCode != sr.GCS.factoryCode:
        raise ValueError('This adapter requires the same declared datum; reproject other datums explicitly first')
    out = Path(task['outputPath']).resolve()
    out.mkdir(parents=True, exist_ok=False)
    gdb = out / 'prb.gdb'
    arcpy.management.CreateFileGDB(str(out), gdb.name)
    dataset = gdb / 'Survey'
    arcpy.management.CreateFeatureDataset(str(gdb), dataset.name, sr)

    def feature_class(name, shape, fields):
        path = str(dataset / name)
        arcpy.management.CreateFeatureclass(str(dataset), name, shape, spatial_reference=sr)
        for field, kind, length, nullable in fields:
            arcpy.management.AddField(path, field, kind, field_length=length,
                                      field_is_nullable='NULLABLE' if nullable else 'NON_NULLABLE')
        return path

    text = lambda name, length=30: [name, 'TEXT', length, False]
    p_class = feature_class('P_Observations', 'POINT', [text('Point_ID'), text('Route_ID'), text('Unit_Code'), text('Description', 500)])
    r_class = feature_class('R_Processes', 'POLYLINE', [text('Route_ID'), text('From_Point'), text('To_Point'), ['Sequence', 'LONG', None, False], text('Description', 500)])
    poly_class = feature_class('_GeoPolygon', 'POLYGON', profile['polygonFields'])
    line_class = feature_class('_GeoLine', 'POLYLINE', profile['lineFields'])
    b_class = feature_class('B_Processes', 'POLYLINE', [text('Route_ID'), text('Anchor_Point'), ['Sequence', 'LONG', None, False], text('Exchange_ID', 20)])
    arcpy.management.CreateDomain(str(gdb), 'MappingUnits', 'Explicit project map-unit dictionary', 'TEXT', 'CODED')
    for code, label in data['units'].items():
        arcpy.management.AddCodedValueToDomain(str(gdb), 'MappingUnits', code, label)
    for fc, field in [(p_class, 'Unit_Code'), (poly_class, 'Feature_Type'), (line_class, 'Left_Boundary_Code'), (line_class, 'Right_Boundary_Code')]:
        arcpy.management.AssignDomainToField(fc, field, 'MappingUnits')
    for fc, values in [(poly_class, profile['polygonSubtypes']), (line_class, profile['lineSubtypes'])]:
        arcpy.management.SetSubtypeField(fc, 'Subtype')
        for code, label in values.items():
            arcpy.management.AddSubtype(fc, int(code), label)
        arcpy.management.SetDefaultSubtype(fc, 0)
    def geometry(coords, kind):
        if kind == 'POINT':
            geom = arcpy.PointGeometry(arcpy.Point(*coords), sr_in)
        else:
            geom = getattr(arcpy, kind)(arcpy.Array([arcpy.Point(*xy) for xy in coords]), sr_in)
        return geom.projectAs(sr)
    with arcpy.da.InsertCursor(p_class, ['Point_ID','Route_ID','Unit_Code','Description','SHAPE@']) as c:
        for p in data['points']:
            c.insertRow([p['pointId'],p['routeId'],p['unitCode'],p['description'],geometry(p['coordinates'],'POINT')])
    with arcpy.da.InsertCursor(r_class, ['Route_ID','From_Point','To_Point','Sequence','Description','SHAPE@']) as c:
        for r in data['routes']:
            c.insertRow([r['routeId'],r['fromPoint'],r['toPoint'],r['sequence'],r['description'],geometry(r['coordinates'],'Polyline')])
    sequence = 0
    def identifier():
        nonlocal sequence
        sequence += 1
        return 'A' + data['sheetCode'] + f'{sequence:09d}'
    with arcpy.da.InsertCursor(poly_class, [f[0] for f in profile['polygonFields']] + ['SHAPE@']) as c:
        for p in data['polygons']:
            c.insertRow([identifier(),p['sourceId'],p['unitCode'],p['name'],p['era'],None,None,p['subtype'],geometry(p['coordinates'],'Polygon')])
    b_rows = []
    with arcpy.da.InsertCursor(line_class, [f[0] for f in profile['lineFields']] + ['SHAPE@']) as c:
        for b in data['boundaries']:
            fid = identifier()
            geom = geometry(b['coordinates'],'Polyline')
            c.insertRow([fid,f"{b['routeId']}:{b['anchorPoint']}:{b['sequence']}",b['boundaryCode'],b['boundaryName'],b['leftUnit'],b['rightUnit'],None,None,None,b['subtype'],geom])
            b_rows.append([b['routeId'],b['anchorPoint'],b['sequence'],fid,geom])
    with arcpy.da.InsertCursor(b_class, ['Route_ID','Anchor_Point','Sequence','Exchange_ID','SHAPE@']) as b_cursor:
        for row in b_rows:
            b_cursor.insertRow(row)
    import tool_workflows
    # Reuse the already accepted copy-first native audit. It may snap only its
    # own audit copy; imported PRB/exchange geometries remain untouched.
    project_root = Path(tool_workflows.__file__).resolve().parents[1]
    audit = tool_workflows.topology_audit(arcpy, project_root, {'inputPath':poly_class,'outputPath':str(out/'topology.gdb'),
                            'rules':['Must Not Overlap (Area)','Must Not Have Gaps (Area)']})
    assert source.read_bytes() == original
    manifest = {'status':'created; independent schema/code/topology readback required',
                'profile':profile['profile'],'scope':profile['scope'],'sheetCode':data['sheetCode'],
                'sourceSHA256':hashlib.sha256(original).hexdigest(),'sourceWkid':data['sourceWkid'],
                'targetWkid':sr.factoryCode,'targetCRS':sr.name,'topology':audit,
                'dictionary':data['units'],'fieldProfile':profile}
    (out/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf-8')
    return manifest, [str(gdb),str(out/'topology.gdb'),str(out/'manifest.json')]


if 'TASK' in globals():
    RESULT, OUTPUTS = build(arcpy, TASK)
