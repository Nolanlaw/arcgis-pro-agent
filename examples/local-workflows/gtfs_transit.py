"""Native transit timetable/network controls using the original Esri template.

Three disconnected pedestrian stubs make the route use scheduled transit.
Each stop is 5m east of its street; known access costs are included explicitly.
"""
from pathlib import Path
import csv,json,datetime,hashlib,shutil,runpy
out=Path(TASK['outputPath']).resolve();out.mkdir(parents=True,exist_ok=False)
template=Path(TASK['networkTemplate']).resolve();assert hashlib.sha256(template.read_bytes()).hexdigest()=='46dd9b2c160d7febca79eccf59c79f0135fa83a57c3a2b1df2de818af1fe4793'
feed=out/'gtfs';feed.mkdir()
def table(name,fields,rows):
 with (feed/(name+'.txt')).open('w',encoding='utf8',newline='') as f:
  w=csv.writer(f);w.writerow(fields.split(','));w.writerows(rows)
table('agency','agency_id,agency_name,agency_url,agency_timezone',[['1','Synthetic controls','https://example.org','America/New_York']])
table('stops','stop_id,stop_name,stop_lat,stop_lon',[[n,'Stop '+n,39.10+i*.01,-84.51] for i,n in enumerate('ABC')])
table('routes','route_id,agency_id,route_short_name,route_long_name,route_type',[['R','1','R','Synthetic night service',3]])
table('trips','route_id,service_id,trip_id',[['R','WD','T1'],['R','WD','T2']])
times=[]
for trip,start in [('T1',23*60+55),('T2',25*60)]:
 for i,n in enumerate('ABC'):
  v=start+i*10;t='%02d:%02d:00'%(v//60,v%60);times.append([trip,t,t,n,i+1])
table('stop_times','trip_id,arrival_time,departure_time,stop_id,stop_sequence',times)
table('calendar','service_id,monday,tuesday,wednesday,thursday,friday,saturday,sunday,start_date,end_date',[['WD',1,1,1,1,1,0,0,'20261101','20261130']])
table('calendar_dates','service_id,date,exception_type',[['WD','20261107',1],['WD','20261108',1],['WD','20261111',2]])
arcpy.CheckOutExtension('Network');sr=arcpy.SpatialReference(4326);metric=arcpy.SpatialReference(32616)
db=str(out/'transit.gdb');arcpy.management.CreateFileGDB(str(out),'transit.gdb');fd=str(Path(db)/'TransitNetwork');arcpy.management.CreateFeatureDataset(db,'TransitNetwork',sr)
arcpy.transit.GTFSToPublicTransitDataModel([str(feed)],fd,'NO_INTERPOLATE','NO_APPEND','NO_MAKE_LVESHAPES')
normalization=runpy.run_path(str(Path(__file__).with_name('transit_model.py')))['normalize'](arcpy,fd)
stops=str(Path(fd)/'Stops');coordinates={}
for geometry,gid in arcpy.da.SearchCursor(stops,['SHAPE@','GStopID']):coordinates[gid]=geometry
streets=str(Path(fd)/'Streets');arcpy.management.CreateFeatureclass(fd,'Streets','POLYLINE',spatial_reference=sr);arcpy.management.AddFields(streets,[['ROAD_CLASS','SHORT'],['RestrictPedestrians','TEXT','',1]])
with arcpy.da.InsertCursor(streets,['SHAPE@','ROAD_CLASS','RestrictPedestrians']) as c:
 for point in coordinates.values():
  q=point.projectAs(metric).firstPoint
  shape=arcpy.Polyline(arcpy.Array([arcpy.Point(q.X-5,q.Y-15),arcpy.Point(q.X-5,q.Y+15)]),metric).projectAs(sr)
  c.insertRow([shape,4,'N'])
arcpy.transit.ConnectPublicTransitDataModelToStreets(fd,streets,'20 Meters')
copied=out/'TransitNetworkTemplate.xml';shutil.copyfile(template,copied)
arcpy.na.CreateNetworkDatasetFromTemplate(str(copied),fd);nd=str(Path(fd)/'TransitNetwork_ND');arcpy.na.BuildNetwork(nd)
mode=arcpy.nax.GetTravelModes(nd)['Public transit time']
cases=[('on_time','2026-11-04T23:54:00'),('wait5','2026-11-04T23:50:00'),('midnight','2026-11-05T00:00:00'),('late','2026-11-05T00:45:00'),('added_saturday','2026-11-07T23:54:00'),('removed_holiday','2026-11-11T23:54:00')]
results={}
for name,date in cases:
 route=arcpy.nax.Route(nd);route.travelMode=mode;route.timeUnits=arcpy.nax.TimeUnits.Minutes;route.distanceUnits=arcpy.nax.DistanceUnits.Meters;route.timeOfDay=datetime.datetime.fromisoformat(date);route.ignoreInvalidLocations=False;route.searchTolerance=15;route.searchToleranceUnits=arcpy.nax.DistanceUnits.Meters;route.searchSources=[['Streets','']]
 with route.insertCursor(arcpy.nax.RouteInputDataType.Stops,['Name','SHAPE@']) as c:
  for n in ['A','C']:c.insertRow([n,coordinates[n]])
 result=route.solve();entry={'queryLocal':date,'solveSucceeded':result.solveSucceeded,'messages':str(result.solverMessages(arcpy.nax.MessageSeverity.All))}
 if result.solveSucceeded:
  dest=str(Path(db)/('route_'+name));result.export(arcpy.nax.RouteOutputDataType.Routes,dest);entry['route']=dest;entry['fields']=[f.name for f in arcpy.ListFields(dest)]
  costs=[f.name for f in arcpy.ListFields(dest) if f.name.startswith('Total_')];entry['values']=[dict(zip(costs,row)) for row in arcpy.da.SearchCursor(dest,costs)]
  for kind in ['RouteEdges','Stops']:
   result.export(getattr(arcpy.nax.RouteOutputDataType,kind),str(Path(db)/(name+'_'+kind)))
 results[name]=entry
(out/'manifest.json').write_text(json.dumps({'scope':'Synthetic transit, no public network/service access','nativeNetwork':nd,'templateSHA256':hashlib.sha256(copied.read_bytes()).hexdigest(),'templateSource':'Esri ArcGISTeamNetworkAnalyst tutorial c18b87f786c4462fab34ade571f7a025/PublicTransit/TransitNetworkTemplate.xml','normalization':normalization,'sourceGTFSSHA256':{p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in feed.iterdir()},'routeSolves':results,'sourceStopCount':3,'streetStubCount':3,'expectedAccessM':5,'sourceCRS':4326},indent=2),encoding='utf8')
RESULT={'status':'created','nativeNetwork':nd,'solvedCases':{n:r['solveSucceeded'] for n,r in results.items()}};OUTPUTS=[str(out)]
