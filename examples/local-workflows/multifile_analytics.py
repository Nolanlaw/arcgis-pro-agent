"""Bounded-resource native GeoAnalytics over three million MFC records."""
from pathlib import Path
import json,time,ctypes,os
from ctypes import wintypes as wt
out=Path(TASK['outputPath']).resolve();out.mkdir(parents=True,exist_ok=False)
# The limits apply only to this acceptance worker and its children.
kernel=ctypes.WinDLL('kernel32',use_last_error=True);size=ctypes.c_size_t
class Basic(ctypes.Structure):
 _fields_=[('processTime',ctypes.c_int64),('jobTime',ctypes.c_int64),('flags',wt.DWORD),('minWS',size),('maxWS',size),('active',wt.DWORD),('affinity',size),('priority',wt.DWORD),('scheduling',wt.DWORD)]
class IO(ctypes.Structure):_fields_=[(n,ctypes.c_uint64) for n in ['readOps','writeOps','otherOps','readBytes','writeBytes','otherBytes']]
class Extended(ctypes.Structure):_fields_=[('basic',Basic),('io',IO),('processMemory',size),('jobMemory',size),('peakProcess',size),('peakJob',size)]
kernel.GetCurrentProcess.restype=wt.HANDLE;kernel.CreateJobObjectW.restype=wt.HANDLE
kernel.GetProcessAffinityMask.argtypes=[wt.HANDLE,ctypes.POINTER(size),ctypes.POINTER(size)]
kernel.SetProcessAffinityMask.argtypes=[wt.HANDLE,size]
kernel.SetInformationJobObject.argtypes=[wt.HANDLE,ctypes.c_int,wt.LPVOID,wt.DWORD]
kernel.QueryInformationJobObject.argtypes=[wt.HANDLE,ctypes.c_int,wt.LPVOID,wt.DWORD,wt.LPVOID]
kernel.AssignProcessToJobObject.argtypes=[wt.HANDLE,wt.HANDLE]
def checked(v):
 if not v:raise ctypes.WinError(ctypes.get_last_error())
process=kernel.GetCurrentProcess();allowed=size();system=size();checked(kernel.GetProcessAffinityMask(process,ctypes.byref(allowed),ctypes.byref(system)))
selected=sum([1<<i for i in range(64) if allowed.value&(1<<i)][:2]);assert selected
job=kernel.CreateJobObjectW(None,None);checked(job);info=Extended();info.jobMemory=6*1024**3;info.basic.flags=0x200
checked(kernel.SetInformationJobObject(job,9,ctypes.byref(info),ctypes.sizeof(info)));checked(kernel.AssignProcessToJobObject(job,process));checked(kernel.SetProcessAffinityMask(process,selected))
base=Path(TASK['dataRoot']).resolve() if TASK.get('dataRoot') else out/'data';folder=base/'observations'
start=time.perf_counter();count=3000000
if not TASK.get('dataRoot'):
 folder.mkdir(parents=True)
 for part in range(3):
  with (folder/('part%d.csv'%part)).open('x',encoding='utf8',newline='') as f:
   f.write('ObservationID,X,Y,Value\n')
   for block in range(10):
    offset=part*1000000+block*100000
    f.writelines('%d,%d,%d,%d\n'%(i,500005+10*(i%10),4000005+10*((i//10)%10),i%7) for i in range(offset,offset+100000))
else:
 assert len(list(folder.glob('part*.csv')))==3
 factor=int(TASK.get('benchmarkFactor',1));assert 1<=factor<=10
 if factor>1:
  source_files=sorted(folder.glob('part*.csv'));base=out/'data';base.mkdir()
  for rep in range(factor):
   batch_folder=base/('observations_%02d'%rep);batch_folder.mkdir()
   for i,source in enumerate(source_files):os.link(source,batch_folder/('part%d.csv'%i))
  count*=factor
generation=time.perf_counter()-start
gdb=str(out/'aggregate.gdb');arcpy.management.CreateFileGDB(str(out),'aggregate.gdb')
arcpy.gapro.CreateBDC(str(out),'observations','FOLDER',str(base),'GEOMETRY_VISIBLE','TIME_NOT_VISIBLE')
mfc=out/'observations.mfc';datasets=[str(mfc/p.name) for p in sorted(base.iterdir()) if p.is_dir()]
assert datasets
for dataset in datasets:arcpy.gapro.UpdateBDCDatasetProperties(dataset,geometry_type='POINT',spatial_reference=26909,geometry_format_type='XYZ',x_field='X',y_field='Y',time_type='NONE')
sr=arcpy.SpatialReference(26909)
with arcpy.EnvManager(parallelProcessingFactor='2',outputCoordinateSystem=sr,cartographicCoordinateSystem=sr):
 start=time.perf_counter();arcpy.gapro.DescribeDataset(datasets[0],str(Path(gdb)/'description'),sample_features=10,sample_layer=str(Path(gdb)/'sample'),extent_layer=str(Path(gdb)/'extent'));startup=time.perf_counter()-start
 start=time.perf_counter();parts=[]
 for i,dataset in enumerate(datasets):
  result=str(Path(gdb)/('bins_%02d'%i));r=arcpy.gapro.AggregatePoints(dataset,result,'BIN',bin_type='SQUARE',bin_size='10 Meters',summary_fields=[['Value','SUM'],['ObservationID','COUNT']]);parts.append(result)
  arcpy.management.AddField(result,'BinKey','TEXT',field_length=60)
  with arcpy.da.UpdateCursor(result,['SHAPE@','BinKey']) as cursor:
   for row in cursor:row[1]='%.6f,%.6f'%(row[0].centroid.X,row[0].centroid.Y);cursor.updateRow(row)
 if len(parts)==1:arcpy.management.CopyFeatures(parts[0],str(Path(gdb)/'bins'))
 else:
  merged=str(Path(gdb)/'merged_bins');arcpy.management.Merge(parts,merged)
  arcpy.management.Dissolve(merged,str(Path(gdb)/'bins'),'BinKey',[['COUNT','SUM'],['SUM_Value','SUM']])
 aggregation=time.perf_counter()-start
checked(kernel.QueryInformationJobObject(job,9,ctypes.byref(info),ctypes.sizeof(info),None));peak=info.peakJob
manifest={'dataRoot':str(base),'records':count,'parts':len(list(base.rglob('*.csv'))),'nativeMFCPartitions':len(datasets),'aggregation':'Native GeoAnalytics per bounded partition, then native associative SUM/COUNT and dissolve; no full-input in-memory fallback','logicalReplicates':'Repeated synthetic observations for scale validation; IDs are not unique and no deduplication is requested','CRS':26909,'cpuAffinityMask':selected,'parallelProcessingFactor':'2','jobMemoryLimitBytes':6*1024**3,'peakJobMemoryBytes':peak,'generationSeconds':generation,'nativeStartupAndDescribeSeconds':startup,'nativeAggregateSeconds':aggregation,'messages':r.getMessages(),'fields':[f.name for f in arcpy.ListFields(str(Path(gdb)/'bins'))]}
(out/'manifest.json').write_text(json.dumps(manifest,indent=2),encoding='utf8')
checked(kernel.SetProcessAffinityMask(process,allowed.value))
RESULT={'status':'created',**manifest};OUTPUTS=[str(out)]
