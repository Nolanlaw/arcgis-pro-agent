"""Independent Part 77 dimensions, geodesic distances and obstacle readback."""
from pathlib import Path
import json
import math
import sys

sys.path.insert(0, TASK['pyprojRoot'])
from pyproj import Geod, Transformer

root = Path(TASK['inputRoot'])
out = Path(TASK['outputPath'])
out.mkdir(parents=True, exist_ok=False)
gdb = root / 'aviation.gdb'
ois = str(gdb / 'ObstructionSurfaces')
obstacles = str(gdb / 'Obstacles')
analysis = str(gdb / 'ObstacleAnalysis')
sr = arcpy.Describe(ois).spatialReference
assert sr.factoryCode == 26909 and sr.VCS.factoryCode == 5703
assert arcpy.Describe(ois).hasZ
transform = Transformer.from_crs(26909, 4269, always_xy=True)
geod = Geod(ellps='GRS80')


def distance(a, b):
    return geod.inv(*transform.transform(*a), *transform.transform(*b))[2]


def close(actual, expected, tolerance, claim):
    assert abs(actual - expected) <= tolerance, (claim, actual, expected, tolerance)
    return {'actual': actual, 'expected': expected, 'tolerance': tolerance}


surfaces = []
for kind, description, slope, geometry in arcpy.da.SearchCursor(
        ois, ['OISSURTY', 'DESCRIP', 'SLOPE', 'SHAPE@']):
    extent = geometry.extent
    surfaces.append({'type': kind, 'description': description, 'slope': slope,
                     'extent': [extent.XMin, extent.YMin, extent.XMax, extent.YMax,
                                extent.ZMin, extent.ZMax]})
assert len(surfaces) == 9
assert sorted(s['type'] for s in surfaces) == sorted(
    ['PRIM77', 'HORZ77', 'CONL77'] + ['APRC77'] * 4 + ['TRNS77'] * 2)
primary = next(s for s in surfaces if s['type'] == 'PRIM77')['extent']
horizontal = next(s for s in surfaces if s['type'] == 'HORZ77')['extent']
conical = next(s for s in surfaces if s['type'] == 'CONL77')['extent']
dimensions = {
    'primaryWestExtensionM': close(distance((primary[0], 4000000), (500000, 4000000)), 200 * .3048, .002, 'west extension'),
    'primaryEastExtensionM': close(distance((500600, 4000000), (primary[2], 4000000)), 200 * .3048, .002, 'east extension'),
    'primaryHalfWidthM': close(distance((500300, 4000000), (500300, primary[3])), 125 * .3048, .002, 'half width'),
    'horizontalHeightM': close(horizontal[4], 100 + 150 * .3048, .0003, 'horizontal elevation'),
    'horizontalRadiusM': close(distance((500300, 4000000), (500300, horizontal[3])), 5000 * .3048, .01, 'horizontal radius'),
    'conicalHeightM': close(conical[5], 100 + (150 + 200) * .3048, .0003, 'conical elevation'),
    'conicalHorizontalWidthM': close(distance((500300, horizontal[3]), (500300, conical[3])), 4000 * .3048, .01, 'conical width'),
}
for surface in surfaces:
    expected_slope = {'PRIM77': 0, 'HORZ77': 0, 'CONL77': 5,
                      'APRC77': 5, 'TRNS77': 100 / 7}[surface['type']]
    close(surface['slope'], expected_slope, 1e-10, surface['type'] + ' slope percent')
for prefix in ['(H)', '(L)']:
    pieces = [s for s in surfaces if s['type'] == 'APRC77' and s['description'].startswith(prefix)]
    close(max(s['extent'][5] for s in pieces), 100 + 5000 * .3048 / 20,
          .0003, prefix + ' approach top')

controls = {oid: {'label': label, 'xyz': list(xyz)} for oid, label, xyz in
            arcpy.da.SearchCursor(obstacles, ['OID@', 'ControlID', 'SHAPE@XYZ'])}
assert len(controls) == 8
rows = [dict(zip(['obstacle', 'description', 'z', 'delta', 'surface'], row)) for row in
        arcpy.da.SearchCursor(analysis, ['Obs_OID', 'DESCRIP', 'Z', 'Delta_Z', 'OIS_Z'])]
assert {row['obstacle'] for row in rows} == set(range(1, 8))
families = {name: token for name, token in [('primary', 'Primary'), ('approach', 'Approach'),
            ('horizontal', 'Horizontal'), ('conical', 'Conical'), ('transitional', 'Transitional')]}
actual_pairs = {(row['obstacle'], next(k for k, token in families.items()
                                     if token + ' Surface' in row['description'])) for row in rows}
expected_pairs = ({(i, 'primary') for i in [1, 2]} | {(i, 'approach') for i in [3, 4]} |
                  {(i, 'horizontal') for i in range(1, 7)} | {(7, 'conical'), (5, 'transitional')})
assert actual_pairs == expected_pairs and len(rows) == len(expected_pairs)
for row in rows:
    close(row['z'], controls[row['obstacle']]['xyz'][2], .0002, 'stored obstacle height')
    close(row['delta'], row['z'] - row['surface'], 1e-10, 'penetration sign and arithmetic')

formula = {}
for oid, control in controls.items():
    x, y, z = control['xyz']
    label = control['label']
    if label.startswith('primary'):
        expected = 100.
    elif label.startswith('approach'):
        expected = 100 + (distance((500600, 4000000), (x, y)) - 200 * .3048) / 20
    elif label.startswith('transition'):
        expected = 100 + (distance((x, 4000000), (x, y)) - 125 * .3048) / 7
    elif label.startswith('horizontal'):
        expected = 100 + 150 * .3048
    elif label.startswith('conical'):
        expected = 100 + 150 * .3048 + (distance((x, 4000000), (x, y)) - 5000 * .3048) / 20
    else:
        assert not any(row['obstacle'] == oid for row in rows)
        continue
    actual = min(row['surface'] for row in rows if row['obstacle'] == oid)
    # The native circular/conical surfaces are polygonal multipatches. This
    # declared 5cm control tolerance includes their faceting, not survey error.
    formula[label] = close(actual, expected, .05, label + ' independent elevation')
    best = min((row for row in rows if row['obstacle'] == oid), key=lambda r: r['surface'])
    assert (best['delta'] > 0) == ('below' not in label)

result = {'status': 'verified', 'standard': '14 CFR 77.19, eCFR read 2026-11-01',
          'horizontalEPSG': 26909, 'verticalEPSG': 5703, 'footToMetre': .3048,
          'surfaceCount': len(surfaces), 'analysisRows': len(rows), 'obstacles': 8,
          'dimensions': dimensions, 'independentHeights': formula,
          'maximumHeightDifferenceM': max(abs(v['actual'] - v['expected']) for v in formula.values()),
          'minimumClearanceSelection': 'Lowest intersecting surface; every overlapping native result retained',
          'distanceMethod': 'Independent pyproj inverse projection and GRS80 geodesic, not projected grid metres',
          'controls': controls, 'surfaces': surfaces, 'analysis': rows,
          'scope': 'Native FAA utility visual runway OIS and signed obstacle clearances. Synthetic metric controls; not an airport survey, AIXM service or operational safety certification.'}
(out / 'verification.json').write_text(json.dumps(result, indent=2), encoding='utf8')
RESULT = result
OUTPUTS = [str(out / 'verification.json')]
