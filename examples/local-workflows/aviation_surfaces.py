"""Native FAA Part77 control surfaces and obstacle clearances in declared metres."""
from pathlib import Path
import json
out=Path(TASK['outputPath']);out.mkdir(parents=True,exist_ok=False)
gdb=out/'aviation.gdb';arcpy.management.CreateFileGDB(str(out),gdb.name)
sr=arcpy.SpatialReference(26909,5703);arcpy.CheckOutExtension('Aeronautical')
runway=str(gdb/'RunwayCenterline');arcpy.management.CreateFeatureclass(str(gdb),'RunwayCenterline','POLYLINE',has_z='ENABLED',spatial_reference=sr)
arcpy.management.AddField(runway,'RWYDESG','TEXT',field_length=8)
with arcpy.da.InsertCursor(runway,['SHAPE@','RWYDESG']) as cursor:
 cursor.insertRow((arcpy.Polyline(arcpy.Array([arcpy.Point(500000,4000000,100),arcpy.Point(500600,4000000,100)]),sr,True),'09/27'))
ois=str(gdb/'ObstructionSurfaces');arcpy.management.CreateFeatureclass(str(gdb),'ObstructionSurfaces','MULTIPATCH',has_z='ENABLED',spatial_reference=sr)
for name in ['DESCRIP','NAME','OISSURTY','RWYDESG','RUNWAYENDD','IDARPT']:arcpy.management.AddField(ois,name,'TEXT',field_length=255)
arcpy.management.AddField(ois,'SLOPE','DOUBLE')
parameters={'high_runway_end_type':'UTILITY_RUNWAY_VISUAL_APPROACH','low_runway_end_type':'UTILITY_RUNWAY_VISUAL_APPROACH',
 'specially_prepared_hard_surface_runway':'SPECIALLY_PREPARED_HARD_SURFACE_RUNWAY','highend_clear_way_length':0.,'lowend_clear_way_length':0.,
 'airport_elevation':100.,'include_merged_surface':'NOT_INCLUDE_MERGED_SURFACE'}
arcpy.aviation.FAAFAR77(runway,ois,**parameters)
assert int(arcpy.management.GetCount(ois).getOutput(0))>=5
controls=[('primary_above',500300,4000000,105.,100.),('primary_below',500300,4000000,95.,100.),
 ('approach_above',500860.96,4000000,112.,110.),('approach_below',500860.96,4000000,108.,110.),
 ('transition_above',500300,4000108.1,110.5,110.),('horizontal_above',500300,4000500,146.72,145.72),
 ('conical_above',500300,4001700,155.72,154.52),('outside',500300,4005000,300.,None)]
obstacles=str(gdb/'Obstacles');arcpy.management.CreateFeatureclass(str(gdb),'Obstacles','POINT',has_z='ENABLED',spatial_reference=sr)
arcpy.management.AddField(obstacles,'ControlID','TEXT',field_length=40)
arcpy.management.AddField(obstacles,'AnalyticSurfaceM','DOUBLE')
with arcpy.da.InsertCursor(obstacles,['SHAPE@XYZ','ControlID','AnalyticSurfaceM']) as cursor:
 for label,x,y,z,surface in controls:cursor.insertRow(((x,y,z),label,surface))
analysis=str(gdb/'ObstacleAnalysis')
arcpy.aviation.AnalyzeRunwayObstacles(ois,obstacles,analysis,height_field='FEATURE_GEOMETRY',unit_field='METERS',height_option='ABSOLUTE_HEIGHT')
inventory={name:[{'name':f.name,'type':f.type,'alias':f.aliasName} for f in arcpy.ListFields(str(gdb/name))] for name in ['ObstructionSurfaces','ObstacleAnalysis']}
result={'status':'created','gdb':str(gdb),'ois':ois,'analysis':analysis,'runway':{'designator':'09/27','lengthM':600,'elevationM':100,'horizontalEPSG':26909,'verticalEPSG':5703},
 'parameters':parameters,'controls':controls,'fields':inventory,
 'standard':{'id':'14CFR77.19','versionObserved':'eCFR current through2026-10-29; read2026-11-01',
 'primaryWidthFt':250,'primaryEndExtensionFt':200,'horizontalHeightFt':150,'horizontalRadiusFt':5000,'conicalDistanceFt':4000,'conicalSlope':20,'approachLengthFt':5000,'approachSlope':20,'transitionSlope':7,
 'source':'https://www.ecfr.gov/current/title-14/chapter-I/subchapter-E/part-77/subpart-C/section-77.19','footToMetre':.3048},
 'schemaSource':'https://doc.esri.com/en/arcgis-pro/latest/tool-reference/aviation/pdf/OISCreation_InputOutputSchema.pdf',
 'scope':'Synthetic dimensional controls for native OIS and obstacle-analysis computation. This is not an operational airport survey or an AIXM service workflow.'}
(out/'manifest.json').write_text(json.dumps(result,indent=2),encoding='utf8');RESULT=result;OUTPUTS=[str(gdb),str(out/'manifest.json')]
