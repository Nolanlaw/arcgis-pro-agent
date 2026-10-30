"""Read the saved APRX, index geometry, renderer, labels and actual PDF page count."""
from pathlib import Path
import hashlib
import json
import math
import traceback

root = Path(TASK['inputs']['root'])
report = {'status': 'running', 'checks': []}
def check(name, condition, **facts):
    report['checks'].append({'name': name, 'passed': bool(condition), **facts})
    assert condition, (name, facts)

try:
    source = Path(TASK['inputs']['project'])
    actual_hash = hashlib.sha256(source.read_bytes()).hexdigest()
    check('source-project-unchanged', actual_hash == TASK['inputs']['sourceSha256'], sha256=actual_hash)
    project = arcpy.mp.ArcGISProject(str(root / 'map_series.aprx'))
    layouts = project.listLayouts('Skill layout')
    check('exact-layout', len(layouts) == 1, matches=len(layouts))
    layout = layouts[0]
    series = layout.mapSeries
    check('native-map-series', series.enabled and series.pageCount == 2, pages=series.pageCount)
    names = []
    for number in range(1, 3):
        series.currentPageNumber = number
        names.append(series.pageRow.page_name)
    check('page-order', names == ['West', 'East'], names=names)
    fc = str(root / 'index.gdb' / 'pages')
    rows = sorted(arcpy.da.SearchCursor(fc, ['page_no', 'page_name', 'SHAPE@']), key=lambda row: row[0])
    observed = [(row[0], row[1], row[2].centroid.X, row[2].centroid.Y, row[2].area) for row in rows]
    sr = arcpy.Describe(fc).spatialReference
    expected = [(1, 'West', 500000., 7000000., 6400.), (2, 'East', 500100., 7000000., 6400.)]
    geometry_ok = len(observed) == 2 and sr.factoryCode == 26909
    for actual, target in zip(observed, expected):
        geometry_ok = geometry_ok and actual[:2] == target[:2] and all(
            math.isclose(a, b, rel_tol=0, abs_tol=sr.XYResolution * (320 if index == 2 else 1))
            for index, (a, b) in enumerate(zip(actual[2:], target[2:])))
    check('index-geometry', geometry_ok, rows=observed, xy_resolution=sr.XYResolution)
    map_ = layout.listElements('MAPFRAME_ELEMENT', 'Main map')[0].map
    layers = map_.listLayers('Buffer distance (m)')
    check('exact-feature-layer', len(layers) == 1, matches=len(layers))
    layer = layers[0]
    renderer = layer.symbology.renderer
    values = sorted(float(item.values[0][0]) for group in renderer.groups for item in group.items)
    check('unique-value-renderer', renderer.type == 'UniqueValueRenderer' and renderer.fields == ['BUFF_DIST']
        and values == [5., 10.], type=renderer.type, fields=renderer.fields, values=values)
    labels = [label for label in layer.listLabelClasses() if label.visible]
    check('arcade-labels-and-query', layer.showLabels and len(labels) == 1
        and labels[0].getDefinition('V3').expressionEngine == 'Arcade'
        and '$feature.BUFF_DIST' in labels[0].expression and layer.definitionQuery == 'BUFF_DIST IN (5, 10)',
        expressions=[label.expression for label in labels], query=layer.definitionQuery)
    check('dynamic-page-title', 'property="name"' in layout.listElements('TEXT_ELEMENT', 'Title')[0].text)
    broken = [layer.name for map_ in project.listMaps() for layer in map_.listLayers() if layer.isBroken]
    check('saved-references-valid', not broken, broken=broken)
    pdf = arcpy.mp.PDFDocumentOpen(str(root / 'map_series.pdf'))
    check('actual-pdf-pages', pdf.pageCount == 2, count=pdf.pageCount)
    del pdf, project
    report['status'] = 'passed'
except Exception:
    report.update(status='failed', error=traceback.format_exc())
    raise
finally:
    with Path(TASK['outputPath']).open('x', encoding='utf-8') as stream:
        json.dump(report, stream, indent=2)
RESULT = report
