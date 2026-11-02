"""Audited midnight normalization of a NEW native public-transit data model.

Moving a run's service calendar by whole days and subtracting the same number
of minutes from StartRun preserves every absolute scheduled departure. A
declared 1 ms tolerance only on zero-dwell intermediate connections prevents
OLE-date rounding from missing an exactly timed onward edge in Pro 3.7.
Original GTFS files and scheduled arrivals are never changed.
"""
from pathlib import Path
import datetime,math

def normalize(arcpy,feature_dataset,connection_tolerance_seconds=0.001):
 if not 0<=connection_tolerance_seconds<=0.001:raise ValueError('Tolerance must be between 0 and 1 ms')
 db=Path(feature_dataset).parent
 cal_fields=['ID','GServiceID','Monday','Tuesday','Wednesday','Thursday','Friday','Saturday','Sunday','StartDate','EndDate']
 calendars={row[0]:list(row) for row in arcpy.da.SearchCursor(str(db/'Calendars'),cal_fields)}
 exception_fields=['CalendarID','GServiceID','ExceptionDate','GExceptionType']
 exceptions=[list(row) for row in arcpy.da.SearchCursor(str(db/'CalendarExceptions'),exception_fields)]
 shifts={};next_id=max(calendars,default=0)+1;run_changes=[]
 with arcpy.da.UpdateCursor(str(db/'Runs'),['ID','CalendarID','StartRun']) as cursor:
  for row in cursor:
   days=math.floor(row[2]/1440)
   if days<=0:continue
   key=(row[1],days)
   if key not in shifts:shifts[key]=next_id;next_id+=1
   old=list(row);row[1]=shifts[key];row[2]-=1440*days;cursor.updateRow(row)
   run_changes.append({'runID':row[0],'calendarBefore':old[1],'calendarAfter':row[1],'startRunBefore':old[2],'startRunAfter':row[2],'days':days})
 with arcpy.da.InsertCursor(str(db/'Calendars'),cal_fields) as cursor:
  for (old_id,days),new_id in shifts.items():
   old=calendars[old_id];week=old[2:9];shifted=[week[(i-days)%7] for i in range(7)]
   cursor.insertRow([new_id,old[1]+'__day_'+str(days),*shifted,old[9]+datetime.timedelta(days=days),old[10]+datetime.timedelta(days=days)])
 with arcpy.da.InsertCursor(str(db/'CalendarExceptions'),exception_fields) as cursor:
  for (old_id,days),new_id in shifts.items():
   for cal_id,service,date,kind in exceptions:
    if cal_id==old_id:cursor.insertRow([new_id,service+'__day_'+str(days),date+datetime.timedelta(days=days),kind])
 previous={};connections=[]
 rows=sorted(arcpy.da.SearchCursor(str(db/'ScheduleElements'),['OID@','ScheduleID','SqIdx','Departure','Arrival']),key=lambda r:(r[1],r[2]))
 for oid,schedule,sequence,departure,arrival in rows:
  if schedule in previous and abs(departure-previous[schedule])<1e-12:connections.append(oid)
  previous[schedule]=arrival
 tolerance_changes=[]
 if connection_tolerance_seconds:
  with arcpy.da.UpdateCursor(str(db/'ScheduleElements'),['OID@','Departure']) as cursor:
   for row in cursor:
    if row[0] in connections:
     before=row[1];row[1]+=connection_tolerance_seconds/60;cursor.updateRow(row)
     tolerance_changes.append({'oid':row[0],'departureBeforeMinutes':before,'departureAfterMinutes':row[1]})
 return {'calendarDayShifts':run_changes,'zeroDwellConnectionChanges':tolerance_changes,'connectionToleranceSeconds':connection_tolerance_seconds,'sourceGTFSChanged':False,'arrivalTimesChanged':False}
