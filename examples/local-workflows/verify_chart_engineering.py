"""Read native charts, selections and statistics without replaying their producer."""
from pathlib import Path
import json, math, statistics, collections, xml.etree.ElementTree as ET

root = Path(TASK['inputRoot'])
out = Path(TASK['outputPath']); out.mkdir(parents=True, exist_ok=False)
gdb = root / 'charts.gdb'
rows = list(arcpy.da.SearchCursor(str(gdb / 'Observations'), ['OID@', 'Category', 'Value', 'SHAPE@XY']))
expected = [('A', 1.), ('A', 2.), ('B', 3.), ('B', None), ('C', 5.), ('C', 9.)]
assert len(rows) == 6
for index, (oid, category, value, xy) in enumerate(rows):
    assert (category, value) == expected[index]
    assert xy == (500000 + index * 10, 4000000 + index * 3)
assert arcpy.Describe(str(gdb / 'Observations')).spatialReference.factoryCode == 26909

def near(actual, expected_value, tolerance=1e-10):
    assert math.isclose(actual, expected_value, abs_tol=tolerance, rel_tol=tolerance), (actual, expected_value)

def summary(values):
    present = [value for value in values if value is not None]
    q1, _, q3 = statistics.quantiles(present, n=4, method='inclusive')
    return {'Nulls': len(values)-len(present), 'Count': len(present),
            'Minimum': min(present), 'Maximum': max(present),
            'Mean': statistics.mean(present), 'Median': statistics.median(present),
            'StandardDeviation': statistics.stdev(present), 'Sum': sum(present),
            'Range': max(present)-min(present), 'FirstQuartile': q1, 'ThirdQuartile': q3,
            'InterquartileRange': q3-q1, 'CoefficientofVariation': statistics.stdev(present)/statistics.mean(present),
            'NumberofUniqueValues': len(set(present))}

all_stats = summary([row[2] for row in rows])
selected_ids = {1, 2, 5, 6}
selected_stats = summary([row[2] for row in rows if row[0] in selected_ids])
for table, expected_stats in [('NumericAll', all_stats), ('NumericSelected', selected_stats)]:
    fields = list(expected_stats)
    values = list(arcpy.da.SearchCursor(str(gdb/table), ['FieldName']+fields))
    assert len(values) == 1 and values[0][0] == 'Value'
    for actual, field in zip(values[0][1:], fields): near(actual, expected_stats[field])
text = list(arcpy.da.SearchCursor(str(gdb/'TextAll'), ['FieldName', 'Nulls', 'Count', 'NumberofUniqueValues', 'Mode']))
assert text == [('Category', 0, 6, 3, '[Multiple Values]')], text

# Recover values from the actual SVG's tick spacing and bar geometry. This is
# independent of the producer's manifest and detects stale/wrong chart data.
ns = {'s': 'http://www.w3.org/2000/svg'}
svg = ET.parse(root/'category-sums.svg').getroot()
axis = next(g for g in svg.findall('s:g', ns) if g.get('class') == 'wj-axis-y')
ticks = [(float(t.text), float(t.get('y'))) for t in axis.findall('s:text', ns) if t.get('class') == 'wj-label']
zero_y = next(y for value, y in ticks if value == 0)
tick_scale = statistics.mean([(zero_y-y)/value for value, y in ticks if value])
bars = [e for e in svg.iter() if e.get('class') == 'wj-esri-bar']
bars.sort(key=lambda e: float(e.get('x')))
categories = next(g for g in svg.findall('s:g', ns) if g.get('class') == 'wj-axis-x')
labels = [t.text for t in categories.findall('s:text', ns) if t.get('class') == 'wj-label']
sums = collections.defaultdict(float)
for _, category, value, _ in rows:
    if value is not None: sums[category] += value
assert labels == ['A', 'B', 'C'] and len(bars) == 3
svg_values = [float(bar.get('height'))/tick_scale for bar in bars]
for category, value in zip(labels, svg_values): near(value, sums[category], .004)

project = arcpy.mp.ArcGISProject(TASK['savedProject'])
chart_map = project.listMaps('Chart controls')[0]
layer = chart_map.listLayers('Observations')[0]
assert not layer.isBroken and set(layer.getSelectionSet()) == selected_ids
charts = layer.getDefinition('V3').charts
assert len(charts) == 2 and len({c.name for c in charts}) == 2
assert all(c.mapSelectionHandling == 'Highlight' for c in charts)
assert {c.generalProperties.title for c in charts} == {'Sum by category', 'Value distribution'}
assert all(not candidate.isBroken for candidate in chart_map.listLayers())

def verify_ui(path, snapshot_key, expected_stats):
    document = json.loads(Path(path).read_text(encoding='utf8'))
    assert document['status'] == 'passed'
    nodes = document[snapshot_key]['nodes']
    headers = [n for n in nodes if n['control']['controlType'] == 'ControlType.HeaderItem' and n['control']['name']]
    headers.sort(key=lambda n: n['control']['bounds'][0])
    field = next(n for n in nodes if n['control']['value'] == 'Value')
    cells = [n for n in nodes if n['parentId'] == field['parentId'] and n['control']['controlType'] == 'ControlType.Custom']
    cells.sort(key=lambda n: n['control']['bounds'][0])
    assert len(headers) == len(cells) == 23
    # Native table order; reject a changed column arrangement rather than
    # silently associate different numbers with the expected statistic.
    header_names = [n['control']['name'] for n in headers]
    assert header_names[7:10] == ['平均值', '标准差', '中值'] and header_names[15] == '总和', header_names
    for index, name in [(5, 'Minimum'), (6, 'Maximum'), (7, 'Mean'), (8, 'StandardDeviation'),
                        (9, 'Median'), (15, 'Sum'), (16, 'Range'), (17, 'InterquartileRange'),
                        (18, 'FirstQuartile'), (19, 'ThirdQuartile'), (20, 'CoefficientofVariation')]:
        near(float(cells[index]['control']['value']), expected_stats[name], .00000051)
    return next(n['control']['name'] for n in nodes if n['control']['automationId'] == 'DENumberOfRecords')

before_count = verify_ui(TASK['allStatisticsReceipt'], 'calculated', all_stats)
after_count = verify_ui(TASK['selectedStatisticsReceipt'], 'after', selected_stats)
assert '6/6' in before_count and '4/6' in after_count
result = {'status': 'verified', 'sourceRows': 6, 'nullValues': 1,
          'independentCategorySums': dict(sums), 'valuesRecoveredFromNativeSVG': svg_values,
          'allStatistics': all_stats, 'selectedStatistics': selected_stats,
          'nativeUiStatisticsAgree': True, 'selectedIdsAfterIndependentProjectReopen': sorted(selected_ids),
          'persistedChartObjects': len(charts), 'mapSelectionHandling': 'Highlight',
          'selectionCalculationCounts': {'all': before_count, 'selected': after_count},
          'scope': 'Native bar/histogram definitions and bar SVG, all/selected Data Engineering statistics, native map selection and independent APRX reopen. Pointer injection calibration is tracked separately in A024.'}
(out/'verification.json').write_text(json.dumps(result, indent=2), encoding='utf8')
RESULT = result; OUTPUTS = [str(out/'verification.json')]
