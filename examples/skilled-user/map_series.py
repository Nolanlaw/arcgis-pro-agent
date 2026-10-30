"""Create a styled two-page map series in a new copy of an explicit template."""
from pathlib import Path
import hashlib
import json
import traceback

out = Path(TASK['outputPath'])
out.mkdir(parents=True, exist_ok=False)
source = Path(TASK['inputs']['project'])
features = TASK['inputs']['features']
source_hash = hashlib.sha256(source.read_bytes()).hexdigest()
report = {'status': 'running', 'source_sha256': source_hash, 'outputs': []}
try:
    with arcpy.EnvManager(overwriteOutput=False):
        sr = arcpy.Describe(features).spatialReference
        assert sr.factoryCode == 26909, 'Example requires explicit EPSG:26909 metre data'
        project = arcpy.mp.ArcGISProject(str(source))
        copied = out / 'map_series.aprx'
        project.saveACopy(str(copied))
        del project
        project = arcpy.mp.ArcGISProject(str(copied))
        layouts = project.listLayouts('Skill layout')
        assert len(layouts) == 1, 'Expected one exact Skill layout template'
        layout = layouts[0]
        frames = layout.listElements('MAPFRAME_ELEMENT', 'Main map')
        assert len(frames) == 1, 'Expected one exact Main map frame'
        frame = frames[0]
        map_ = frame.map
        for layer in map_.listLayers():
            layer.visible = False
        layer = map_.addDataFromPath(features)
        layer.name = 'Buffer distance (m)'
        layer.definitionQuery = 'BUFF_DIST IN (5, 10)'
        sym = layer.symbology
        sym.updateRenderer('UniqueValueRenderer')
        sym.renderer.fields = ['BUFF_DIST']
        for group in sym.renderer.groups:
            for item in group.items:
                value = float(item.values[0][0])
                item.label = f'{value:g} m'
                item.symbol.color = {'RGB': [37, 99, 155, 70] if value == 5 else [234, 151, 57, 50]}
        layer.symbology = sym
        layer.showLabels = True
        for label in layer.listLabelClasses():
            label.visible = False
        label = layer.createLabelClass('Distance', "Text($feature.BUFF_DIST, '#') + ' m'",
            labelclass_language='Arcade')
        label.visible = True
        with arcpy.da.SearchCursor(features, ['SHAPE@']) as cursor:
            centres = sorted({(round(row[0].centroid.X, 3), round(row[0].centroid.Y, 3)) for row in cursor})
        assert len(centres) == 2, 'This example expects two synthetic buffer centres'
        arcpy.management.CreateFileGDB(str(out), 'index.gdb')
        fc = str(out / 'index.gdb' / 'pages')
        arcpy.management.CreateFeatureclass(str(out / 'index.gdb'), 'pages', 'POLYGON', spatial_reference=sr)
        arcpy.management.AddField(fc, 'page_name', 'TEXT', field_length=20)
        arcpy.management.AddField(fc, 'page_no', 'SHORT')
        with arcpy.da.InsertCursor(fc, ['SHAPE@', 'page_name', 'page_no']) as cursor:
            for number, ((x, y), name) in enumerate(zip(centres, ['West', 'East']), 1):
                ring = [(x-40, y-40), (x-40, y+40), (x+40, y+40), (x+40, y-40), (x-40, y-40)]
                polygon = arcpy.Polygon(arcpy.Array([arcpy.Point(*p) for p in ring]), sr)
                cursor.insertRow((polygon, name, number))
        index = map_.addDataFromPath(fc)
        series = layout.createSpatialMapSeries(frame, index, 'page_name', sort_field='page_no')
        index.visible = False
        assert series.enabled and series.pageCount == 2
        series.currentPageNumber = 2
        assert series.pageRow.page_name == 'East'
        series.currentPageNumber = 1
        titles = layout.listElements('TEXT_ELEMENT', 'Title')
        assert len(titles) == 1
        titles[0].text = 'Buffer analysis — <dyn type="page" property="name"/>'
        pdf = str(out / 'map_series.pdf')
        series.exportToPDF(pdf, page_range_type='ALL', resolution=120)
        project.save()
        del project
        assert hashlib.sha256(source.read_bytes()).hexdigest() == source_hash, 'Source APRX changed'
        report.update(status='succeeded', centres=centres, outputs=[str(copied), pdf, fc])
except Exception:
    report.update(status='failed', error=traceback.format_exc())
    raise
finally:
    with (out / 'report.json').open('x', encoding='utf-8') as stream:
        json.dump(report, stream, indent=2)
RESULT = report
