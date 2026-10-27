"""Independent readback of the synthetic workflow and packaged XLSX libraries."""
import csv
import json
import math
import sys
from pathlib import Path

package, demo = map(Path, sys.argv[1:3])
sys.path.insert(0, str(package / 'python_libs'))
import arcpy
import openpyxl
import et_xmlfile

assert arcpy.GetInstallInfo()['Version'].split('.')[:2] == ['3', '7']
for module in (openpyxl, et_xmlfile):
    assert Path(module.__file__).resolve().is_relative_to((package / 'python_libs').resolve())
manifest = json.loads((demo / 'geometry/geometry.json').read_text(encoding='utf-8'))
counts = {}
for role, dataset in manifest['datasets'].items():
    counts[role] = int(arcpy.management.GetCount(dataset)[0])
    assert counts[role] == 2, (role, counts[role])
description = arcpy.Describe(manifest['datasets']['traces'])
assert description.hasZ and description.hasM
assert description.spatialReference.factoryCode == 26909
reference = description.spatialReference
resolution = {'XY':reference.XYResolution, 'Z':reference.ZResolution, 'M':reference.MResolution}
tolerances = [reference.XYResolution/2 + 1e-8, reference.XYResolution/2 + 1e-8,
              reference.ZResolution/2 + 1e-8, reference.MResolution/2 + 1e-8]
expected = {'001': (500000, 7000000, 900, 100), '002': (500100 + 100/math.sqrt(2), 7000000, 1000 - 100/math.sqrt(2), 100)}
endpoints = {}
for hole, geometry in arcpy.da.SearchCursor(manifest['datasets']['traces'], ['hole_id', 'SHAPE@']):
    endpoint = geometry.lastPoint
    values = endpoint.X, endpoint.Y, endpoint.Z, endpoint.M
    assert all(abs(a-b) <= tolerance for a,b,tolerance in zip(values, expected[hole], tolerances)), (hole, values, resolution)
    assert geometry.pointCount == 21
    endpoints[hole] = values
raw = manifest['observations']['assay']
mapping = raw['fieldMapping']
observations = sorted(tuple(str(value) for value in row) for row in arcpy.da.SearchCursor(raw['path'], [mapping[name] for name in ('hole_id', 'sample_id', 'zn')]))
assert observations == [('001', '0001', '0'), ('002', '0002', '<0.01')], observations
project = arcpy.mp.ArcGISProject(str(demo / 'atlas/drillhole_atlas.aprx'))
broken = [layer.name for map_ in project.listMaps() for layer in map_.listLayers() if layer.isBroken]
assert not broken, broken
workbook = openpyxl.Workbook()
workbook.remove(workbook.active)
for table in ('collar', 'survey', 'lithology', 'assay'):
    sheet = workbook.create_sheet(table)
    with (demo / 'inputs' / (table + '.csv')).open(encoding='utf-8-sig', newline='') as stream:
        for row in csv.reader(stream):
            sheet.append(row)
workbook_path = demo / 'inputs/synthetic.xlsx'
workbook.save(workbook_path)
recipe = json.loads((demo / 'recipe.json').read_text(encoding='utf-8'))
recipe['id'] += '-xlsx'
recipe['intake'].pop('paths')
recipe['intake']['workbook'] = str(workbook_path)
recipe['intake']['outputPath'] = str(demo / 'xlsx-intake')
recipe_path = demo / 'xlsx-recipe.json'
recipe_path.write_text(json.dumps(recipe, ensure_ascii=False, indent=2), encoding='utf-8')
print(json.dumps({'status':'passed', 'counts':counts, 'endpoints':endpoints, 'storageResolution':resolution,
                  'independentTolerance':'one half of the declared geodatabase coordinate quantum plus 1e-8',
                  'hasZ':True, 'hasM':True, 'brokenLayers':broken, 'rawObservationsPreserved':True,
                  'pythonLibraries':{module.__name__:module.__file__ for module in (openpyxl, et_xmlfile)},
                  'xlsxRecipe':str(recipe_path)}, ensure_ascii=False))
