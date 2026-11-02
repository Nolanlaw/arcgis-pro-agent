"""Non-sensitive synthetic Defense, Crime Analysis and AllSource controls."""
from pathlib import Path
import datetime,json
out=Path(TASK['outputPath']).resolve();out.mkdir(parents=True,exist_ok=False)
db=str(out/'operations.gdb');arcpy.management.CreateFileGDB(str(out),'operations.gdb');sr=arcpy.SpatialReference(26909)
area=str(Path(db)/'area');arcpy.management.CreateFeatureclass(db,'area','POLYGON',spatial_reference=sr)
with arcpy.da.InsertCursor(area,['SHAPE@']) as c:c.insertRow([arcpy.Polygon(arcpy.Array([arcpy.Point(*p) for p in [(500000,4000000),(500030,4000000),(500030,4000020),(500000,4000020),(500000,4000000)]]),sr)])
arcpy.defense.GenerateGRGFromArea(area,str(Path(db)/'grid'),10,10,'METERS','UPPER_LEFT','ALPHA_NUMERIC','-')
def points(name,rows):
 p=str(Path(db)/name);arcpy.management.CreateFeatureclass(db,name,'POINT',spatial_reference=sr);arcpy.management.AddFields(p,[['TrackID','TEXT','',30],['WhenUTC','DATE']])
 with arcpy.da.InsertCursor(p,['SHAPE@XY','TrackID','WhenUTC']) as c:
  for row in rows:c.insertRow(row)
 return p
t=datetime.datetime(2024,2,29,12)
primary=points('primary',[((500005,4000005),'P1',t),((500025,4000005),'P2',t+datetime.timedelta(hours=1))])
comparison=points('comparison',[((500006,4000005),'C1',t+datetime.timedelta(seconds=5)),((500026,4000005),'C2',t+datetime.timedelta(hours=2)),((500100,4000100),'C3',t+datetime.timedelta(seconds=5))])
arcpy.ca.FindSpaceTimeMatches(primary,comparison,str(Path(db)/'primary_matches'),str(Path(db)/'comparison_matches'),'SPACE_AND_TIME','2 Meters','10 Seconds','WhenUTC','WhenUTC')
tracks=points('tracks',[((500000+10*i,4000000+offset),name,t+datetime.timedelta(seconds=10*i)) for name,offset in [('A',0),('B',1),('C',50)] for i in range(5)])
template=arcpy.mp.ArcGISProject(TASK['projectTemplate']);template.saveACopy(str(out/'tracks.aprx'));del template
project=arcpy.mp.ArcGISProject(str(out/'tracks.aprx'));project.homeFolder=str(out);project.defaultGeodatabase=db;project.updateFolderConnections([{'connectionString':str(out),'alias':'Controls','isHomeFolder':True}]);mp=project.createMap('Fictional moving controls','MAP')
for ly in list(mp.listLayers()):mp.removeLayer(ly)
mp.spatialReference=sr;layer=mp.addDataFromPath(tracks);layer.enableTime('WhenUTC');layer.saveACopy(str(out/'tracks.lyrx'));project.save()
timed=arcpy.management.MakeFeatureLayer(tracks,'cotravel_tracks').getOutput(0)
# MakeFeatureLayer alone drops layer-file time settings. The public symbology
# transfer tool explicitly transfers the time field along with display settings.
arcpy.management.ApplySymbologyFromLayer(timed,str(out/'tracks.lyrx'))
assert arcpy.gp.Describe('cotravel_tracks').StartTimeField=='WhenUTC'
arcpy.intelligence.FindCotravelers('cotravel_tracks',str(Path(db)/'cotravelers'),'TrackID','2 Meters','1 Seconds',create_summary_table='CREATE_SUMMARY_TABLE',out_summary_table=str(Path(db)/'cotravel_summary'))
(out/'manifest.json').write_text(json.dumps({'scope':'All positions, IDs and dates are synthetic; no real person or operational site','crs':26909,'gridCellM':[10,10],'areaM':[30,20],'cotravelerThresholds':{'distanceM':2,'seconds':1},'sourceCounts':{'tracks':15,'primary':2,'comparison':3},'fields':{n:[f.name for f in arcpy.ListFields(str(Path(db)/n))] for n in ['grid','primary_matches','comparison_matches','cotravelers','cotravel_summary']}},indent=2),encoding='utf8')
RESULT={'status':'created','toolFamilies':['Defense','Crime Analysis','AllSource']};OUTPUTS=[str(out)]
