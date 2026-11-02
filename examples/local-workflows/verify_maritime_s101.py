"""Independent OGR readback of S-101 native export/reimport semantics.

Geodatabase GlobalIDs and edit timestamps are local metadata. Relationship
endpoints are resolved to their actual feature identity before comparison.
This is a test-cell roundtrip, not an IHO conformance or navigation certificate.
"""
from pathlib import Path
from collections import Counter
import hashlib
import json
from osgeo import ogr

ogr.UseExceptions()
out = Path(TASK['outputPath'])
out.mkdir(parents=True, exist_ok=False)
local = {'GlobalID', 'EDITOR', 'LAST_MOD'}
references = {'SRC_GUID', 'DST_GUID', 'Product_GUID'}
associations = {'FeatureAssociations', 'InformationAssociations'}
def ring_key(ring):
    points = [tuple(round(v, 12) if isinstance(v, float) else v for v in p) for p in ring]
    if points[0] == points[-1]:
        points.pop()
    minimum = min(points)
    candidates = []
    for sequence in [points, list(reversed(points))]:
        for i, p in enumerate(sequence):
            if p == minimum:
                candidates.append(sequence[i:]+sequence[:i])
    chosen = min(candidates)
    return chosen+[chosen[0]]
def polygon_key(polygon):
    # Ring starting vertices, winding and hole order do not change the region.
    return [ring_key(polygon[0]), *sorted(ring_key(r) for r in polygon[1:])]
def canonical(value):
    if isinstance(value, float):
        return round(value, 12)
    if isinstance(value, list):
        return [canonical(v) for v in value]
    if isinstance(value, dict):
        if value.get('type') == 'Polygon':
            value = {**value, 'coordinates': polygon_key(value['coordinates'])}
        elif value.get('type') == 'MultiPolygon':
            value = {**value, 'coordinates': sorted(polygon_key(p) for p in value['coordinates'])}
        return {k: canonical(v) for k, v in sorted(value.items())}
    return value
def encoded(value):
    return json.dumps(canonical(value), sort_keys=True, separators=(',', ':'))
def read(file):
    ds = ogr.Open(file, 0)
    assert ds
    layers = {}
    for i in range(ds.GetLayerCount()):
        layer = ds.GetLayer(i)
        name = layer.GetName()
        if layer.GetGeomType() == ogr.wkbNone and name != 'ProductDefinitions':
            continue
        rows = [json.loads(f.ExportToJson()) for f in layer]
        if rows:
            layers[name] = rows
    ds = None
    return layers
source, target = read(TASK['sourcePath']), read(TASK['targetPath'])
assert set(source) == set(target)
def normalized(layers):
    guid_to_identity = {}
    for name, rows in layers.items():
        if name in associations:
            continue
        for row in rows:
            p = row['properties']
            content = dict(properties={k:v for k,v in p.items() if k not in local | references | {'DSED'}},
                geometry=row.get('geometry'))
            identity = name+':'+str(p.get('LNAM') or p.get('DataCoverageLNAM') or p.get('DSNM') or
                hashlib.sha256(encoded(content).encode()).hexdigest())
            guid_to_identity[p['GlobalID'].upper()] = identity
    result = {}
    for name, rows in layers.items():
        records = []
        for row in rows:
            p = row['properties']
            props = {k:v for k,v in p.items() if k not in local}
            for key in references & props.keys():
                if props[key] is not None:
                    assert props[key].upper() in guid_to_identity, 'Dangling relationship endpoint'
                    props[key] = guid_to_identity[props[key].upper()]
            if name == 'ProductDefinitions':
                props.pop('DSED', None)  # NEW_DATASET intentionally resets the edition.
            records.append(encoded(dict(properties=props, geometry=row.get('geometry'))))
        result[name] = Counter(records)
    return result
left, right = normalized(source), normalized(target)
for name in left:
    assert left[name] == right[name], 'Roundtrip attribute/geometry mismatch in '+name
product_a = source['ProductDefinitions'][0]['properties']
product_b = target['ProductDefinitions'][0]['properties']
assert product_a['DSNM'] == product_b['DSNM']
assert float(product_b['DSED']) == 1., 'Expected a new dataset edition'
result = dict(status='verified', product=product_b['DSNM'],
    sourceEdition=product_a['DSED'], newDatasetEdition=product_b['DSED'],
    classCounts={name:len(rows) for name,rows in source.items()},
    featureAssociations=len(source['FeatureAssociations']),
    informationAssociations=len(source['InformationAssociations']),
    relationshipEndpointsResolved=True,
    scope='All populated spatial classes, feature attributes, geometry and resolved associations in this IHO development test cell',
    metadataChanges='Local GlobalIDs/edit metadata regenerated; NEW_DATASET edition reset to 1',
    standardValidation='Not an IHO semantic validation certificate; retain published development-cell limitations',
    navigationUse=False)
(out/'verification.json').write_text(json.dumps(result, indent=2), encoding='utf8')
RESULT = result
OUTPUTS = [str(out/'verification.json')]
