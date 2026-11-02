"""Independent native PRB exchange readback and deliberately invalid controls.

worker.script: inputRoot, inputPackage, adapterPath, optional expectOverlap.
The expected core schema below was checked against the published field tables;
it is not imported from the production profile.
"""
from pathlib import Path
import copy
import hashlib
import json
import re
import runpy

root = Path(TASK['inputRoot']).resolve(strict=True)
source = Path(TASK['inputPackage']).resolve(strict=True)
data = json.loads(source.read_text(encoding='utf-8-sig'))
manifest = json.loads((root/'manifest.json').read_text(encoding='utf-8'))
assert manifest['sourceSHA256'] == hashlib.sha256(source.read_bytes()).hexdigest()
gdb = root/'prb.gdb'
dataset = gdb/'Survey'
assert arcpy.Describe(str(dataset)).spatialReference.factoryCode == 4541
counts = {name: int(arcpy.management.GetCount(str(dataset/name))[0]) for name in
          ['P_Observations','R_Processes','B_Processes','_GeoPolygon','_GeoLine']}
assert counts == {'P_Observations':2,'R_Processes':2,'B_Processes':1,'_GeoPolygon':2,'_GeoLine':1}
expected_poly = {'Feature_Id':('String',20),'Source_Id':('String',30),'Feature_Type':('String',30),
                 'Geobody_Name':('String',50),'Geobody_Era':('String',20),
                 'Geobody_Age1':('Double',None),'Geobody_Age2':('Double',None),'Subtype':('Integer',None)}
for field_name, (kind, length) in expected_poly.items():
    field = next(f for f in arcpy.ListFields(str(dataset/'_GeoPolygon')) if f.name == field_name)
    assert field.type == kind and (length is None or field.length == length)
    if field_name in ('Feature_Id','Feature_Type','Geobody_Name','Geobody_Era'):
        assert not field.isNullable
line_fields = {f.name:f for f in arcpy.ListFields(str(dataset/'_GeoLine'))}
assert line_fields['Left_Boundary_Code'].length == 30 and line_fields['Right_Boundary_Code'].length == 30
assert line_fields['Strike'].type == line_fields['Dip_Direction'].type == line_fields['Dip_Angle'].type == 'Integer'
assert set(arcpy.da.ListSubtypes(str(dataset/'_GeoPolygon'))) == {0,1,3,4,5,6,7,8,9}
assert set(arcpy.da.ListSubtypes(str(dataset/'_GeoLine'))) == {0,1,2,3,4,5}
domain = next(d for d in arcpy.da.ListDomains(str(gdb)) if d.name == 'MappingUnits')
assert domain.codedValues == {'Q@4':'合成第四纪控制单元','J@2s':'合成侏罗纪控制单元'}
polygons = list(arcpy.da.SearchCursor(str(dataset/'_GeoPolygon'), ['Feature_Id','Source_Id','Feature_Type','Geobody_Era','SHAPE@']))
assert {(r[1],r[2],r[3]) for r in polygons} == {('U1','Q@4','Q@4'),('U2','J@2s','J@2s')}
line = next(arcpy.da.SearchCursor(str(dataset/'_GeoLine'), ['Feature_Id','Feature_Type','Left_Boundary_Code','Right_Boundary_Code']))
assert line[1:] == ('实测整合地质界线','Q@4','J@2s')
ids = [r[0] for r in polygons] + [line[0]]
assert len(set(ids)) == 3 and all(re.fullmatch(r'AI47C001001[0-9]{9}', fid) for fid in ids)
assert next(arcpy.da.SearchCursor(str(dataset/'B_Processes'), ['Exchange_ID']))[0] == line[0]
positions = {r[0]:r[1] for r in arcpy.da.SearchCursor(str(dataset/'P_Observations'), ['Point_ID','SHAPE@'])}
for pid, expected_xy in [('D0001',(96.2,35.2)),('D0002',(96.4,35.2))]:
    point = positions[pid].projectAs(arcpy.SpatialReference(4490)).firstPoint
    assert abs(point.X-expected_xy[0]) < 1e-7 and abs(point.Y-expected_xy[1]) < 1e-7
r_rows = sorted(arcpy.da.SearchCursor(str(dataset/'R_Processes'), ['Sequence','From_Point','To_Point','SHAPE@']),key=lambda r:r[0])
assert [(r[0],r[1],r[2]) for r in r_rows] == [(1,'D0001','D0002'),(2,'D0001','D0002')]
a, b = r_rows[0][3].lastPoint, r_rows[1][3].firstPoint
assert abs(a.X-b.X) < 1e-6 and abs(a.Y-b.Y) < 1e-6
errors = {}
with arcpy.EnvManager(workspace=str(root/'topology.gdb')):
    for name in arcpy.ListFeatureClasses('errors_*'):
        path = str(root/'topology.gdb'/name)
        errors[arcpy.Describe(path).shapeType] = list(arcpy.da.SearchCursor(path,['RuleType','IsException','SHAPE@']))
assert not errors['Point']
overlaps = [r for r in errors['Polygon'] if 'NoOverlap' in r[0]]
expect_overlap = TASK.get('expectOverlap',False)
if expect_overlap:
    assert overlaps and sum(r[2].area for r in overlaps) > 1
else:
    assert not errors['Polygon']
    assert errors['Polyline'] and all('NoGaps' in r[0] for r in errors['Polyline'])
    union = polygons[0][-1].union(polygons[1][-1]).boundary()
    gap_boundary = errors['Polyline'][0][2]
    for r in errors['Polyline'][1:]:
        gap_boundary = gap_boundary.union(r[2])
    assert union.difference(gap_boundary).length < 0.01
    assert gap_boundary.difference(union).length < 0.01
# Exercise bad semantic inputs independently from native positive readback.
validate = runpy.run_path(TASK['adapterPath'])['validate_package']
assert validate(data) == []
mutations = {}
bad = copy.deepcopy(data); bad['routes'][1]['sequence']=3; mutations['R_SEQUENCE']=bad
bad = copy.deepcopy(data); bad['points'].append(copy.deepcopy(bad['points'][0])); mutations['DUPLICATE_POINT']=bad
bad = copy.deepcopy(data); bad['points'][0]['unitCode']='UNKNOWN'; mutations['UNIT_CODE']=bad
bad = copy.deepcopy(data); bad['boundaries'][0]['coordinates'].append(bad['boundaries'][0]['coordinates'][0]); mutations['B_SINGLE_CLOSED_PROCESS']=bad
bad = copy.deepcopy(data); bad['routes'][1]['coordinates'][0][0]+=0.01; mutations['R_DISCONTINUITY']=bad
for expected_code, bad in mutations.items():
    assert expected_code in {i['code'] for i in validate(bad)}, expected_code
RESULT = {'status':'passed','counts':counts,'sourcePreserved':True,'nativeCRS':4541,
          'fieldTypesLengthsAndRequiredValues':True,'subtypesAndDictionary':True,
          'prbToExchangeLinks':True,'negativeSemanticControls':list(mutations),
          'overlapDetected':expect_overlap,'overlapErrorArea':sum(r[2].area for r in overlaps),
          'internalTopologyErrors':len(errors['Polygon']),
          'exteriorBoundaryRetained':not expect_overlap,
          'scope':'Versioned PRB/core exchange acceptance; no complete national submission or proprietary DGSS parser claim'}
OUTPUTS = []
