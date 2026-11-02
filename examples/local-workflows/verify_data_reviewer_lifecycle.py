"""Independently reopen native Reviewer rules, seeded findings and repair history."""
from pathlib import Path
import json,csv,math,collections

root=Path(TASK['inputRoot']);gdb=root/'reviewer.gdb';out=Path(TASK.get('outputPath',root/'verification'));out.mkdir(exist_ok=False)
fc=str(gdb/'RoadCenterline');execution=json.loads((root/'execution.json').read_text(encoding='utf8'))
rows={oid:{'globalId':gid,'name':name,'class':kind,'paths':json.loads(geom.JSON)['paths'],'status':status} for oid,gid,name,kind,geom,status in arcpy.da.SearchCursor(fc,['OID@','GlobalID','fullname','roadclass','SHAPE@','VALIDATIONSTATUS'])}
assert set(rows)==set(range(1,7)),rows
# Reviewer retains its accepted error record. Its native feature status still
# records an error history; ErrorStatus below decides whether it is unresolved.
assert {oid:row['status'] for oid,row in rows.items()}=={1:1,2:1,3:1,4:1,5:0,6:0},rows
for original in execution['originalFeatures']:
 row=rows[original['oid']];assert row['globalId']==original['globalId'] and row['paths']==original['geometry']['paths']
 assert row['class']==original['class'] and row['name']==('Alpha' if original['oid']==4 else original['name'])
assert arcpy.Describe(fc).spatialReference.factoryCode==26909
masters={r[0] for r in arcpy.da.SearchCursor(str(gdb/'MasterRoadName'),['fullname'])};assert masters=={'Alpha','Beta'}
groups=collections.defaultdict(set)
for oid,row in rows.items():groups[(json.dumps(row['paths']),row['name'],row['class'])].add(oid)
duplicates=set().union(*(ids for ids in groups.values() if len(ids)>1));assert duplicates=={1,2}
near=set()
for oid,row in rows.items():
 for line in row['paths']:
  if any(math.dist(p[:2],q[:2])<1200/3937 for p,q in zip(line,line[1:])):near.add(oid)
assert near=={3}
assert all(row['name'] in masters for row in rows.values() if row['class']=='Local')
assert rows[6]['name'] not in masters and rows[6]['class']=='Highway'

fields=['FeatureObjectID','FeatureGlobalID','ErrorNumber','RuleName','RuleID','ErrorStatus','ErrorPhase','IsException','GlobalID']
def errors(table):
 # CopyFeatures omits the error table's system GlobalID, but preserves its
 # source FeatureGlobalID. The original error GUID is retained in the native
 # before-repair receipt and checked separately against the live error row.
 selected=fields[:-1] if table=='errors_before' else fields
 return [dict(zip(selected,r)) for r in arcpy.da.SearchCursor(str(gdb/table),selected)]
before=errors('errors_before');after=errors('GDB_ValidationLineErrors')
logged_before=json.loads((root/'before-repair.json').read_text(encoding='utf8'))
assert {(r['FeatureObjectID'],r['ErrorNumber']) for r in before}=={(1,209),(2,209),(3,181),(4,258)}
assert all(r['ErrorStatus']==1 and r['IsException']==0 for r in before)
assert len(after)==4
for row in after:
 assert row['FeatureGlobalID']==rows[row['FeatureObjectID']]['globalId']
 earlier=next(r for r in before if r['FeatureObjectID']==row['FeatureObjectID'] and r['ErrorNumber']==row['ErrorNumber'])
 original_error=next(r for r in logged_before if r['FeatureGlobalID']==earlier['FeatureGlobalID'] and r['RuleID']==earlier['RuleID'])
 assert row['GlobalID']==original_error['GlobalID'] and row['RuleID']==earlier['RuleID']
 assert row['ErrorStatus']==(4 if row['FeatureObjectID']==4 else 1)
 assert row['IsException']==0
assert len({r['ErrorPhase'] for r in after})==2
fresh=out/'rules-readback.csv';arcpy.CheckOutExtension('DataReviewer');arcpy.management.ExportAttributeRules(fc,str(fresh))
with fresh.open(encoding='utf-8-sig',newline='') as stream:rules=list(csv.DictReader(stream))
assert len(rules)==6
types=set()
for rule in rules:
 params=json.loads(rule['CHECKPARAMETERS']);items=params['propertySetItems'];properties=dict(zip(items[::2],items[1::2]));types.add(int(properties['ReviewerRuleType']))
 assert rule['SCRIPTEXPRESSION']=='return true;','The checks must be native Reviewer parameters, not replacement Arcade expressions'
assert types=={0,1,3,8,10,15}
assert {(r['kind'],r['errorNumber'],r['rowCountBefore'],r['rowCountAfter']) for r in execution['constraintRejections']}=={('length',167,6,6),('cutback',207,6,6),('crossing',51,6,6)}
result={'status':'verified','nativeReviewerCheckTypes':sorted(types),'constraintRejections':3,'seededValidationFindings':4,'independentDuplicateIds':sorted(duplicates),'independentCloseVertexIds':sorted(near),'nativeStatusTransitions':{'repairedName':{'objectId':4,'before':1,'after':4,'errorRecordRetained':True},'unresolvedErrors':3},'nativeFeatureValidationStatus':{oid:row['status'] for oid,row in rows.items()},'sourceRowsPreserved':6,'allSourceGeometriesAndGlobalIdsPreserved':True,'nonLocalAttributeFilterHonored':True,'scope':'Three native constraint families plus duplicate feature/vertex/table-match validation, automatic correction/verification lifecycle. Reviewer retains accepted error records and feature history flags; distinguish ErrorStatus4 from unresolved ErrorStatus1. Manual exception transitions are separate native UI operations.'}
(out/'verification.json').write_text(json.dumps(result,indent=2),encoding='utf8');RESULT=result;OUTPUTS=[str(out/'verification.json')]
