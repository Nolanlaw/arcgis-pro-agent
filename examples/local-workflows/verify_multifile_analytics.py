"""Streaming independent CSV aggregation versus the persisted native result."""
from pathlib import Path
import csv,json,collections
root=Path(TASK['inputRoot']).resolve();m=json.loads((root/'manifest.json').read_text(encoding='utf8'));expected=collections.defaultdict(lambda:[0,0]);count=0
for p in sorted(Path(m['dataRoot']).rglob('*.csv')):
 with p.open(encoding='utf8',newline='') as f:
  for row in csv.DictReader(f):
   key=(int(row['X']),int(row['Y']));expected[key][0]+=1;expected[key][1]+=int(row['Value']);count+=1
assert count==m['records'] and count>=3000000 and len(expected)==100
p=str(root/'aggregate.gdb/bins');fields={f.name.lower():f.name for f in arcpy.ListFields(p)}
countfield=fields.get('count') or fields.get('sum_count') or fields.get('point_count');sumfield=next(v for k,v in fields.items() if k in ['sum_value','value_sum','sum_sum_value'])
assert countfield,fields
actual={}
for geom,n,total in arcpy.da.SearchCursor(p,['SHAPE@',countfield,sumfield]):
 key=(round(geom.centroid.X),round(geom.centroid.Y));actual[key]=[int(n),int(total)]
assert actual==dict(expected),(list(actual.items())[:5],list(expected.items())[:5],len(actual))
assert arcpy.Describe(p).spatialReference.factoryCode==26909
assert m['cpuAffinityMask'].bit_count()<=2 and m['jobMemoryLimitBytes']==6*1024**3 and m['peakJobMemoryBytes']<=m['jobMemoryLimitBytes']
assert (root/'observations.mfc').is_file()
if count>=30000000:assert m['nativeAggregateSeconds']>m['nativeStartupAndDescribeSeconds'],m
RESULT={'status':'passed','streamedRows':count,'independentBins':100,'countsAndSumsExact':True,'CRS':26909,'CPUCountLimit':2,'memoryLimitGiB':6,'observedPeakBytes':m['peakJobMemoryBytes'],'nativeAggregateSeconds':m['nativeAggregateSeconds'],'nativeStartupAndDescribeSeconds':m['nativeStartupAndDescribeSeconds']};OUTPUTS=[]
