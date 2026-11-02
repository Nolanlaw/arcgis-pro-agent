"""Recompute population/tract balances from frozen ACS rows and native assignments."""
from pathlib import Path
import json
import csv
import io
import math
import hashlib
import statistics
from collections import defaultdict

out=Path(TASK['outputPath']);out.mkdir(parents=True,exist_ok=False)
root=Path(TASK['inputRoot']);gdb=Path(TASK['gdbPath'])
source_path=Path(TASK['sourcePath']);source=json.loads(source_path.read_text(encoding='utf8'))
expected={f['attributes']['GEOID']:f['attributes'] for f in source['features']}
assert len(expected)==494 and not source.get('exceededTransferLimit')
native={gid:(name,pop,moe) for gid,name,pop,moe in arcpy.da.SearchCursor(str(gdb/'CensusTracts'),['GEOID','NAME','B01001_001E','B01001_001M'])}
assert set(native)==set(expected)
for gid,(name,pop,moe) in native.items():
 a=expected[gid];assert (name,pop,moe)==(a['NAME'],a['B01001_001E'],a['B01001_001M'])
assigned=defaultdict(list)
for gid,parent,pop,moe in arcpy.da.SearchCursor(str(gdb/'KingACS2024'/'CensusTracts_1'),['GEOID','ParentID','B01001_001E','B01001_001M']):
 assert parent is not None and (pop,moe)==native[gid][1:]
 assigned[parent].append(gid)
assert len(assigned)==12
assert sum(map(len,assigned.values()))==494
total=sum(a['B01001_001E'] for a in expected.values());ideal=total/12
actual={}
for key,name,pop,count,errors in arcpy.da.SearchCursor(str(gdb/'KingACS2024'/'ServiceAreas'),['ID','Name','Population','TractCount','TerritoryValidationErrors']):
 assert key in assigned
 members=assigned[key];computed=sum(expected[gid]['B01001_001E'] for gid in members)
 assert pop==computed and count==len(members)
 assert ideal*.8<=pop<=ideal*1.2 and not errors
 actual[key]={'name':name,'population':computed,'tracts':len(members),'relativeDeviation':computed/ideal-1}
assert sum(v['population'] for v in actual.values())==total==2287171
assert sum(v['tracts'] for v in actual.values())==494
csv_path=root/'reports'/'Territory Summary.csv'
csv_text=csv_path.read_text(encoding='utf-8-sig')
report=list(csv.reader(io.StringIO(csv_text)))
# The native CSV preserves a paginated summary layout, not a flat per-territory
# table. Compare its five aggregate statistics with independent native rows.
headers=['Total','Average','Minimum','Maximum','Std. Deviation']
matched={}
for alias,key,tolerance in [('ACS2020-2024 population','population',5e-6),
                            ('Census tract count','tracts',.0001)]:
 rows=[r for r in report if len(r)>=12 and r[1]==alias]
 assert len(rows)==1,(alias,rows)
 row=rows[0];values=[v[key] for v in actual.values()]
 observed=[float(row[i].replace(',','')) for i in [2,4,6,8,10]]
 calculated=[sum(values),statistics.mean(values),min(values),max(values)]
 assert all(abs(a-b)<=tolerance for a,b in zip(observed[:4],calculated))
 deviations={'population':statistics.pstdev(values),'sample':statistics.stdev(values)}
 matches=[name for name,value in deviations.items() if abs(value-observed[4])<=tolerance]
 assert len(matches)==1,(alias,observed[4],deviations)
 matched[alias]={'observed':observed,'independentFirstFour':calculated,
                 'standardDeviationConvention':matches[0],'standardDeviation':deviations[matches[0]]}
project=arcpy.mp.ArcGISProject(str(root/'territory.aprx'))
assert len(project.listMaps())==1
layers=project.listMaps()[0].listLayers()
assert any(l.isGroupLayer for l in layers)
assert all(not l.isBroken for l in layers)
assert project.listMaps()[0].spatialReference.factoryCode==26910
result={'status':'verified','populationVintage':'ACS2020-2024 five-year estimates, tableB01001',
 'sourceSHA256':hashlib.sha256(source_path.read_bytes()).hexdigest(),'inputTracts':494,'totalPopulation':total,
 'nativeTerritories':actual,'balanceBounds':[ideal*.8,ideal*1.2],'idealPopulation':ideal,
 'maximumRelativeDeviation':max(abs(v['relativeDeviation']) for v in actual.values()),
 'independentReportReadback':{'columns':headers,'statistics':matched},
 'savedProject':'Native territory group and local layers reopen with no broken references',
 'scope':'Source estimates and per-tract margins retained. Territory sums verified; no aggregate-MOE or optimality claim.'}
(out/'verification.json').write_text(json.dumps(result,indent=2),encoding='utf8');RESULT=result;OUTPUTS=[str(out/'verification.json')]
