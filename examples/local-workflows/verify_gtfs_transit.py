"""Independent CSV timetable scan and native network/result readback."""
from pathlib import Path
from collections import Counter
import csv,json,datetime,hashlib,math
root=Path(TASK['root']);manifest=json.loads((root/'manifest.json').read_text(encoding='utf8'));feed=root/'gtfs';db=root/'transit.gdb';fd=db/'TransitNetwork'
def table(name):return list(csv.DictReader((feed/(name+'.txt')).open(encoding='utf8',newline='')))
for filename,digest in manifest['sourceGTFSSHA256'].items():assert hashlib.sha256((feed/filename).read_bytes()).hexdigest()==digest
stops={r['stop_id']:r for r in table('stops')};trips=table('trips');cal={r['service_id']:r for r in table('calendar')};exceptions={(r['service_id'],datetime.datetime.strptime(r['date'],'%Y%m%d').date()):int(r['exception_type']) for r in table('calendar_dates')}
stop_times=table('stop_times');schedule={}
for trip in trips:schedule[trip['trip_id']]=sorted([r for r in stop_times if r['trip_id']==trip['trip_id']],key=lambda r:int(r['stop_sequence']))
def duration(value):
 h,m,s=map(int,value.split(':'));return datetime.timedelta(hours=h,minutes=m,seconds=s)
def operating(service,date):
 if (service,date) in exceptions:return exceptions[service,date]==1
 row=cal[service];weekday=['monday','tuesday','wednesday','thursday','friday','saturday','sunday'][date.weekday()];return row[weekday]=='1' and row['start_date']<=date.strftime('%Y%m%d')<=row['end_date']
def connections(query):
 legs=[]
 for offset in range(-2,3):
  date=query.date()+datetime.timedelta(days=offset)
  for trip in trips:
   if not operating(trip['service_id'],date):continue
   midnight=datetime.datetime.combine(date,datetime.time());rows=schedule[trip['trip_id']]
   for a,b in zip(rows,rows[1:]):legs.append((midnight+duration(a['departure_time']),midnight+duration(b['arrival_time']),a['stop_id'],b['stop_id'],trip['trip_id']))
 return sorted(legs)
checks={};cost_errors=[]
for name,entry in manifest['routeSolves'].items():
 query=datetime.datetime.fromisoformat(entry['queryLocal']);deadline=query+datetime.timedelta(hours=24);earliest={'A':query}
 for departure,arrival,a,b,trip in connections(query):
  if departure>deadline or arrival>deadline:continue
  if a in earliest and earliest[a]<=departure and (b not in earliest or arrival<earliest[b]):earliest[b]=arrival
 expected=earliest.get('C');assert entry['solveSucceeded']==(expected is not None),(name,entry,expected)
 dest=str(db/('route_'+name))
 if expected is None:assert not arcpy.Exists(dest);checks[name]={'noJourneyIn24Hours':True};continue
 rows=list(arcpy.da.SearchCursor(dest,['StartTime','EndTime','Total_Minutes']));assert len(rows)==1
 start,end,cost=rows[0];expected_cost=(expected-query).total_seconds()/60
 error=abs(cost-expected_cost)*60;assert error<0.002,(name,cost,expected_cost);assert abs((start-query).total_seconds())<0.002 and abs((end-expected).total_seconds())<0.002
 edges=list(arcpy.da.SearchCursor(str(db/(name+'_RouteEdges')),['SourceName','SourceOID','Attr_Minutes','Cumul_Minutes']))
 counts=Counter(r[0] for r in edges);assert counts['LineVariantElements']==2 and counts['StopConnectors']==2
 located=list(arcpy.da.SearchCursor(str(db/(name+'_Stops')),['Name','Status','SourceID','SourceOID']))
 assert [r[0] for r in located]==['A','C'] and all(r[1]==0 for r in located)
 assert math.isclose(sum(r[2] for r in edges),cost,abs_tol=1e-7)
 checks[name]={'independentArrival':expected.isoformat(),'independentMinutes':expected_cost,'nativeMinutes':cost,'absoluteErrorSeconds':error,'edgeSourceCounts':dict(counts)};cost_errors.append(error)
native_stops={n:(x,y) for n,(x,y) in arcpy.da.SearchCursor(str(fd/'Stops'),['GStopID','SHAPE@XY'])}
assert native_stops.keys()==stops.keys()
for n,(x,y) in native_stops.items():assert abs(x-float(stops[n]['stop_lon']))<1e-8 and abs(y-float(stops[n]['stop_lat']))<1e-8
connectors=list(arcpy.da.SearchCursor(str(fd/'StopConnectors'),['StopID','SHAPE@']));assert len(connectors)==3
lengths=[g.getLength('GEODESIC','METERS') for _,g in connectors];assert all(abs(v-5)<0.02 for v in lengths)
assert int(arcpy.management.GetCount(str(fd/'Streets'))[0])==3
# Check the absolute calendar transformation using actual native tables.
native_cal={r[0]:r[1:] for r in arcpy.da.SearchCursor(str(db/'Calendars'),['ID','Monday','Tuesday','Wednesday','Thursday','Friday','Saturday','Sunday','StartDate','EndDate'])}
native_exc={(r[0],r[1].date()):r[2] for r in arcpy.da.SearchCursor(str(db/'CalendarExceptions'),['CalendarID','ExceptionDate','GExceptionType'])}
native_runs={r[0]:(r[1],r[2]) for r in arcpy.da.SearchCursor(str(db/'Runs'),['GTripID','CalendarID','StartRun'])}
equivalent=0
for trip in trips:
 times=schedule[trip['trip_id']];first=duration(times[0]['departure_time']);native_id,start_min=native_runs[trip['trip_id']];shift=first.days;assert 0<=start_min<1440
 for day in range(30):
  service_date=datetime.date(2026,11,1)+datetime.timedelta(days=day);date=service_date+datetime.timedelta(days=shift);row=native_cal[native_id]
  actual=native_exc.get((native_id,date))
  if actual is None:actual=1 if row[date.weekday()] and row[7].date()<=date<=row[8].date() else 2
  assert (actual==1)==operating(trip['service_id'],service_date)
  original=datetime.datetime.combine(service_date,datetime.time())+first;converted=datetime.datetime.combine(date,datetime.time())+datetime.timedelta(minutes=start_min);assert original==converted;equivalent+=1
rows=list(arcpy.da.SearchCursor(str(db/'ScheduleElements'),['SqIdx','Departure','Arrival']));assert len(rows)==2
for sequence,departure,arrival in rows:
 assert abs(arrival-sequence*10)<1e-12
 assert abs(departure-(sequence-1)*10-(0.001/60 if sequence==2 else 0))<1e-12
RESULT={'status':'verified','crossMidnightCases':checks,'maxCostErrorSeconds':max(cost_errors),'nativeConnectorLengthsM':lengths,'calendarRunDayEquivalences':equivalent,'precisionToleranceSeconds':0.001,'scope':'Local timetable time; five successful native journeys and one correctly empty24h service window. No UTC conversion or indefinite-horizon claim.'}
OUTPUTS=[]
