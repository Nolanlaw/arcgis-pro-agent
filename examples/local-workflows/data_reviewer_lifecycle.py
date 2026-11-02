"""Exercise original native Reviewer rule definitions on synthetic working data."""
from pathlib import Path
import csv,json,hashlib

out=Path(TASK['outputPath']).resolve();out.mkdir(parents=True,exist_ok=False)
rule_source=Path(TASK['rulesCsv']).resolve();rule_bytes=rule_source.read_bytes()
with rule_source.open(encoding='utf-8-sig',newline='') as stream:rules=list(csv.DictReader(stream))
assert len(rules)==6 and all(json.loads(r['CHECKPARAMETERS'])['type']=='PropertySet' for r in rules)
assert {r['TYPE'] for r in rules}=={'CONSTRAINT','VALIDATION'}
arcpy.CheckOutExtension('DataReviewer');gdb=out/'reviewer.gdb';arcpy.management.CreateFileGDB(str(out),gdb.name)
sr=arcpy.SpatialReference(26909);fc=str(gdb/'RoadCenterline');master=str(gdb/'MasterRoadName')
arcpy.management.CreateFeatureclass(str(gdb),'RoadCenterline','POLYLINE',spatial_reference=sr)
for name in ['fullname','roadclass']:arcpy.management.AddField(fc,name,'TEXT',field_length=64)
arcpy.management.CreateTable(str(gdb),'MasterRoadName');arcpy.management.AddField(master,'fullname','TEXT',field_length=64)
for table in [fc,master]:
 arcpy.management.AddGlobalIDs(table)
 arcpy.management.EnableEditorTracking(table,'created_user','created_date','last_edited_user','last_edited_date','ADD_FIELDS','UTC')
with arcpy.da.InsertCursor(master,['fullname']) as cursor:
 for name in ['Alpha','Beta']:cursor.insertRow((name,))
controls=[
 ('Alpha','Local',[(500000,4000000),(500040,4000000)]),
 ('Alpha','Local',[(500000,4000000),(500040,4000000)]),
 ('Beta','Local',[(500000,4000020),(500010,4000020),(500010.1,4000020),(500040,4000020)]),
 ('Unknown Road','Local',[(500000,4000040),(500040,4000040)]),
 ('Beta','Local',[(500000,4000060),(500040,4000060)]),
 ('Outside filter','Highway',[(500000,4000080),(500040,4000080)])]
shape=lambda points:arcpy.Polyline(arcpy.Array([arcpy.Point(*xy) for xy in points]),sr)
with arcpy.da.InsertCursor(fc,['fullname','roadclass','SHAPE@']) as cursor:
 for name,roadclass,points in controls:cursor.insertRow((name,roadclass,shape(points)))
original=[{'oid':oid,'globalId':gid,'name':name,'class':kind,'geometry':json.loads(geom.JSON)} for oid,gid,name,kind,geom in arcpy.da.SearchCursor(fc,['OID@','GlobalID','fullname','roadclass','SHAPE@'])]
rule_copy=out/'original-native-reviewer-rules.csv';rule_copy.write_bytes(rule_bytes)
arcpy.management.ImportAttributeRules(fc,str(rule_copy))
rejections=[]
for key,number,points in [
 ('length',167,[(500000,4000100),(500005,4000100)]),
 ('cutback',207,[(500000,4000100),(500030,4000100),(500001,4000100.1)]),
 ('crossing',51,[(500020,4000050),(500020,4000070)])]:
 before=int(arcpy.management.GetCount(fc)[0])
 try:
  with arcpy.da.Editor(str(gdb)):
   with arcpy.da.InsertCursor(fc,['fullname','roadclass','SHAPE@']) as cursor:cursor.insertRow(('Alpha','Local',shape(points)))
 except RuntimeError as error:
  message=str(error);assert str(number) in message or next(r['NAME'] for r in rules if r['ERRORNUMBER']==str(number)) in message,(key,message)
  rejections.append({'kind':key,'errorNumber':number,'message':message,'rowCountBefore':before,'rowCountAfter':int(arcpy.management.GetCount(fc)[0])})
 else:raise AssertionError('Native Reviewer constraint accepted invalid '+key)
 assert int(arcpy.management.GetCount(fc)[0])==before==6
arcpy.management.EvaluateRules(str(gdb),['VALIDATION_RULES'])
errors=str(gdb/'GDB_ValidationLineErrors')
fields=[f.name for f in arcpy.ListFields(errors) if f.type not in ['Geometry','Blob','Raster']]
read_errors=lambda:[dict(zip(fields,row)) for row in arcpy.da.SearchCursor(errors,fields)]
before_errors=read_errors();assert before_errors,'Expected seeded native Reviewer errors'
arcpy.management.CopyFeatures(errors,str(gdb/'errors_before'))
before_path=out/'before-repair.json';before_path.write_text(json.dumps(before_errors,indent=2,default=str),encoding='utf8')
with arcpy.da.Editor(str(gdb)):
 with arcpy.da.UpdateCursor(fc,['fullname'],'OBJECTID = 4') as cursor:
  for row in cursor:
   assert row[0]=='Unknown Road';cursor.updateRow(('Alpha',))
arcpy.management.EvaluateRules(str(gdb),['VALIDATION_RULES'])
after_errors=read_errors()
assert int(arcpy.management.GetCount(fc)[0])==6
RESULT={'status':'executed','rulesSourceSha256':hashlib.sha256(rule_bytes).hexdigest(),'rules':[{'name':r['NAME'],'type':r['TYPE'],'errorNumber':int(r['ERRORNUMBER']),'nativeCheck':json.loads(r['CHECKPARAMETERS'])} for r in rules],'originalFeatures':original,'constraintRejections':rejections,'errorsBefore':before_errors,'errorsAfter':after_errors,'errorFields':fields,'repair':{'objectId':4,'field':'fullname','before':'Unknown Road','after':'Alpha'},'recordsPreserved':6,'scope':'Six real native Data Reviewer checks imported from the official tutorial definition; all test features are synthetic, source sample archive and GDB stay unchanged.'}
(out/'execution.json').write_text(json.dumps(RESULT,indent=2,default=str),encoding='utf8');OUTPUTS=[str(gdb),str(out/'execution.json')]
