"""Native immediate/batch calculations, atomic constraint and validation repair."""
from pathlib import Path
import json

out = Path(TASK['outputPath']).resolve()
out.mkdir(parents=True, exist_ok=False)
gdb = str(out/'rules.gdb')
arcpy.management.CreateFileGDB(str(out), 'rules.gdb')
fc = str(Path(gdb)/'controls')
arcpy.management.CreateFeatureclass(gdb, 'controls', 'POINT', spatial_reference=arcpy.SpatialReference(26909))
for name, kind in [('SiteID','TEXT'),('DepthM','DOUBLE'),('DepthFt','DOUBLE'),('DoubleDepth','DOUBLE'),('Quality','SHORT')]:
    arcpy.management.AddField(fc,name,kind)
arcpy.management.AddGlobalIDs(fc)
arcpy.management.EnableEditorTracking(fc,'CreatedBy','CreatedAt','EditedBy','EditedAt','ADD_FIELDS','UTC')
arcpy.management.AddAttributeRule(fc,'DepthInFeet','CALCULATION','$feature.DepthM / 0.3048',is_editable='NONEDITABLE',triggering_events='INSERT;UPDATE',field='DepthFt',exclude_from_client_evaluation='EXCLUDE')
arcpy.management.AddAttributeRule(fc,'DepthNonnegative','CONSTRAINT','$feature.DepthM >= 0',triggering_events='INSERT;UPDATE',error_number=2001,error_message='Depth must be nonnegative')
arcpy.management.AddAttributeRule(fc,'BatchDoubleDepth','CALCULATION','$feature.DepthM * 2',is_editable='NONEDITABLE',field='DoubleDepth',batch='BATCH')
arcpy.management.AddAttributeRule(fc,'QualityAccepted','VALIDATION','$feature.Quality == 1',error_number=2002,error_message='Quality must be accepted',batch='BATCH',severity=2)
with arcpy.da.Editor(gdb):
    with arcpy.da.InsertCursor(fc,['SHAPE@XY','SiteID','DepthM','Quality']) as cursor:
        cursor.insertRow([(500000,4000000),'C01',10,1])
        cursor.insertRow([(500010,4000000),'C02',20,0])
try:
    with arcpy.da.Editor(gdb):
        with arcpy.da.UpdateCursor(fc,['DepthM'],"SiteID = 'C01'") as cursor:
            for row in cursor:
                cursor.updateRow([-5])
except RuntimeError as error:
    message = str(error)
    if 'DepthNonnegative' not in message and '2001' not in message:
        raise
    rejection = {'rejected':True,'rule':'DepthNonnegative','errorNumber':2001}
else:
    raise AssertionError('Invalid negative depth was stored')
assert dict(arcpy.da.SearchCursor(fc,['SiteID','DepthM'])) == {'C01':10.0,'C02':20.0}
arcpy.management.EvaluateRules(gdb,['CALCULATION_RULES','VALIDATION_RULES'])
errors = str(Path(gdb)/'GDB_ValidationPointErrors')
assert arcpy.Exists(errors), 'Native validation error class missing'
before_count = int(arcpy.management.GetCount(errors)[0])
arcpy.management.CopyFeatures(errors,str(Path(gdb)/'errors_before'))
with arcpy.da.Editor(gdb):
    with arcpy.da.UpdateCursor(fc,['Quality'],"SiteID = 'C02'") as cursor:
        for row in cursor:
            cursor.updateRow([1])
arcpy.management.EvaluateRules(gdb,['CALCULATION_RULES','VALIDATION_RULES'])
arcpy.management.ExportAttributeRules(fc,str(out/'attribute_rules.csv'))
RESULT = {'constraint':rejection,'errorsBefore':before_count,'errorsAfter':int(arcpy.management.GetCount(errors)[0]),'rules':['DepthInFeet','DepthNonnegative','BatchDoubleDepth','QualityAccepted'],'verification':'Independent reader must verify fields, persisted errors and source records'}
(out/'execution.json').write_text(json.dumps(RESULT,indent=2),encoding='utf-8')
OUTPUTS = [gdb,str(out/'attribute_rules.csv')]
