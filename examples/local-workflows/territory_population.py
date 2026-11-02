"""Native Business Analyst/Territory Design with frozen, attributed ACS estimates."""
from pathlib import Path
import json
import hashlib
import datetime

out = Path(TASK['outputPath']); out.mkdir(parents=True, exist_ok=False)
source_path = Path(TASK['sourcePath'])
source = json.loads(source_path.read_text(encoding='utf8'))
item = json.loads(Path(TASK['itemPath']).read_text(encoding='utf8'))
assert item['id'] == '60c98f20a162416ea1725b94d7297f83'
assert '2020-2024' in item['description']
assert len(source['features']) == 494 and not source.get('exceededTransferLimit')
assert not source.get('error')
steps = []


def stage(name):
    steps.append({'stage': name, 'time': datetime.datetime.now(datetime.timezone.utc).isoformat(),
                  'messages': arcpy.GetMessages()})
    (out / 'stages.json').write_text(json.dumps(steps, indent=2), encoding='utf8')


license_status = arcpy.CheckOutExtension('Business')
stage('licensed')
gdb = out / 'territory.gdb'
arcpy.management.CreateFileGDB(str(out), gdb.name)
arcpy.env.workspace = str(gdb)
sr = arcpy.SpatialReference(26910)
tracts = str(gdb / 'CensusTracts')
arcpy.management.CreateFeatureclass(str(gdb), 'CensusTracts', 'POLYGON', spatial_reference=sr)
for field, kind in [('GEOID', 'TEXT'), ('NAME', 'TEXT'), ('B01001_001E', 'LONG'),
                    ('B01001_001M', 'DOUBLE')]:
    arcpy.management.AddField(tracts, field, kind)
with arcpy.da.InsertCursor(tracts, ['SHAPE@', 'GEOID', 'NAME', 'B01001_001E', 'B01001_001M']) as cursor:
    for feature in source['features']:
        geometry = dict(feature['geometry'])
        geometry['spatialReference'] = {'wkid': 26910}
        a = feature['attributes']
        assert a['GEOID'].startswith('53033') and a['B01001_001E'] >= 0
        cursor.insertRow((arcpy.AsShape(geometry, True), a['GEOID'], a['NAME'],
                          a['B01001_001E'], a['B01001_001M']))
stage('source-loaded')
arcpy.td.CreateTerritorySolution(tracts, 'KingACS2024', 'GEOID', 'NAME',
                               'ServiceAreas', 'Area %Number%')
solution = str(gdb / 'KingACS2024')
stage('solution-created')
arcpy.td.AddLevelVariables(solution, 'ServiceAreas[1]', 'CensusTracts[0]',
    [['B01001_001E', 'SUM', 'Population', 'ACS2020-2024 population'],
     ['B01001_001E', 'COUNT', 'TractCount', 'Census tract count']])
arcpy.td.SetBalanceVariables(solution, 'ServiceAreas[1]', [['Population', 100]])
arcpy.td.SetTerritoryLevelOptions(solution, 'ServiceAreas[1]',
    fill_extent='AUTO_FILL_EXTENT', random_seed=20261101)
total = sum(f['attributes']['B01001_001E'] for f in source['features'])
target = total / 12
arcpy.td.SetTerritoryAttributeConstraints(solution, 'ServiceAreas[1]',
    [['Population', target * .8, target * 1.2, target, 100]])
stage('solve-start')
arcpy.td.SolveTerritories(solution, 'ServiceAreas[1]', 'USER_DEFINED', 12, 100, 50, 'CLASSIC')
stage('solve-complete')
base=str(gdb/'KingACS2024'/'CensusTracts_1')
area_class=str(gdb/'KingACS2024'/'ServiceAreas')
areas=[(key,geometry,pop) for key,geometry,pop in arcpy.da.SearchCursor(area_class,['ID','SHAPE@','Population'])]
area_totals={key:pop for key,_,pop in areas};island_assignments=[]
for gid,parent,geometry,pop in arcpy.da.SearchCursor(base,['GEOID','ParentID','SHAPE@','B01001_001E']):
    if parent is None:
        choices=sorted((geometry.distanceTo(area),key) for key,area,_ in areas
                       if area_totals[key]+pop<=target*1.2)
        if not choices:raise ValueError('No eligible area for unassigned census tract '+gid)
        distance,key=choices[0];area_totals[key]+=pop
        island_assignments.append({'GEOID':gid,'ParentID':key,'distanceM':distance,'population':pop})
if island_assignments:
    targets={r['GEOID']:r['ParentID'] for r in island_assignments}
    before={gid:(pop,moe,bytes(wkb)) for gid,pop,moe,wkb in arcpy.da.SearchCursor(base,['GEOID','B01001_001E','B01001_001M','SHAPE@WKB'])}
    with arcpy.da.Editor(str(gdb)):
        with arcpy.da.UpdateCursor(base,['GEOID','ParentID']) as cursor:
            for row in cursor:
                if row[0] in targets:row[1]=targets[row[0]];cursor.updateRow(row)
    arcpy.td.RebuildTerritorySolution(solution)
    after={gid:(pop,moe,bytes(wkb)) for gid,pop,moe,wkb in arcpy.da.SearchCursor(base,['GEOID','B01001_001E','B01001_001M','SHAPE@WKB'])}
    assert before==after,'Assignment must preserve source estimates, margins and geometry'
assert all(r[0] is not None for r in arcpy.da.SearchCursor(base,['ParentID']))
assert int(arcpy.management.GetCount(base)[0])==494
assert sum(r[0] for r in arcpy.da.SearchCursor(area_class,['Population']))==total
(out/'island-assignments.json').write_text(json.dumps(island_assignments,indent=2),encoding='utf8')
stage('all-base-units-assigned')
arcpy.td.ExportTerritorySolution(solution, str(gdb / 'ExportedTerritories'), 'TERRITORY_BOUNDARIES')
stage('exported')
reports = out / 'reports'; reports.mkdir()
arcpy.td.GenerateTerritoryReport(solution, 'ALL_LEVELS', 'TERRITORY_SUMMARY', str(reports),
                               'King County ACS2020-2024 population territories', ['CSV', 'PDF'])
stage('reports-complete')
solution = arcpy.td.MakeTerritorySolutionLayer(solution, 'SolvedKingACS2024').getOutput(0)
solution.saveACopy(str(out / 'territory.lyrx'))
project = arcpy.mp.ArcGISProject(TASK['templatePath'])
for m in project.listMaps(): project.deleteItem(m)
for layout in project.listLayouts(): project.deleteItem(layout)
project.homeFolder = str(out); project.defaultGeodatabase = str(gdb)
project.updateFolderConnections([{'connectionString': str(out), 'alias': 'ACS territory controls', 'isHomeFolder': True}])
m = project.createMap('King County population territories', 'MAP'); m.spatialReference = sr
for layer in list(m.listLayers()): m.removeLayer(layer)
m.addLayer(solution)
project.saveACopy(str(out / 'territory.aprx'))
inventory = []
for directory, _, names in arcpy.da.Walk(str(gdb), datatype=['FeatureClass', 'Table']):
    for name in names:
        path = str(Path(directory) / name)
        inventory.append({'path': path, 'count': int(arcpy.management.GetCount(path).getOutput(0)),
                          'fields': [{'name': f.name, 'alias': f.aliasName, 'type': f.type}
                                     for f in arcpy.ListFields(path)]})
result = {'status': 'created', 'license': license_status, 'sourceItem': item['id'],
          'sourceSHA256': hashlib.sha256(source_path.read_bytes()).hexdigest(),
          'populationVintage': '2020-2024 ACS5, B01001_001E; estimate not a census headcount',
          'populationMarginOfError': 'B01001_001M retained per tract; balance constraints apply to estimates. No independent-sample aggregation assumption.',
          'sourceAttribution': 'U.S. Census Bureau ACS, distributed by Esri Demographics; item metadata and Esri terms retained with source',
          'inputTracts': 494, 'populationTotal': total, 'territoriesRequested': 12,
          'idealPopulation': target, 'lowerBound': target * .8, 'upperBound': target * 1.2,
          'islandAssignments':island_assignments,
          'inventory': inventory, 'reports': [str(p) for p in reports.rglob('*') if p.is_file()],
          'scope': 'Native licensed Territory Design population balancing and reporting on public ACS data; no paid online enrichment or operational service-area promise.'}
(out / 'manifest.json').write_text(json.dumps(result, indent=2), encoding='utf8')
RESULT = result; OUTPUTS = [str(out / 'manifest.json'), str(out / 'territory.aprx'), str(gdb)]
