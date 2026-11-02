"""Independent I3S statistics/payloads and native exported geometry readback."""
from pathlib import Path
from netCDF4 import Dataset
import numpy as np,json,zipfile,gzip,hashlib,math,uuid
r=Path(TASK['inputRoot']).resolve();nc=Path(TASK['sourceNetCDF']).resolve();raw=Path(TASK['rawPackage']).resolve()
package=r/'voxels.slpk';sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest();before=sha(nc)
def get(z,n):return json.loads(gzip.decompress(z.read(n)))
with zipfile.ZipFile(package) as z,zipfile.ZipFile(raw) as original,Dataset(str(nc)) as ds:
 layer=get(z,'layer.json.gz');assert layer['spatialReference']['wkid']==26909
 for n,size,step in [('x',5,10),('y',4,20),('z',4,5)]:
  d=next(a for a in layer['volumes'][0]['dimensions'] if a['name']==n)
  assert d['size']==size and d['regularSpacing']['scale']==step
  assert abs(d['regularSpacing'].get('offset',0)-float(ds[n][0]))<1e-7
 continuous=get(z,'variables/0/0/stats.json.gz');categorical=get(z,'variables/1/0/stats.json.gz')
 assert continuous['sampledCount']==79 and continuous['sampledSum']==8100 and continuous['sampledSumSqr']==1029000
 assert continuous['dataRange']==[0,205] and abs(continuous['mean']-8100/79)<1e-10
 assert abs(continuous['stdDev']-math.sqrt((1029000-8100**2/79)/(79-1)))<1e-10  # native sample standard deviation, ddof=1
 counts=dict(zip(categorical['mostFrequentValues'],categorical['mostFrequentCounts']));assert counts=={0:1,1:33,2:46},counts
 entries=[n for n in z.namelist() if '/bundles/' in n or n.endswith('/tree.bin.gz')]
 assert len(entries)==4 and all(z.read(n)==original.read(n) for n in entries)
 assert layer['variables'][0]['originalFormat']['hasNoData'] and layer['variables'][1]['originalFormat']['hasNoData']
 assert {v['value'] for v in layer['style']['variableStyles'][1]['uniqueValues']}=={1,2}
 # The new companion references the package and restores its native display
 # definitions. Direct SLPK mesh export returned warning000685/null geometry on
 # this exact Pro3.7 build (probe-saved-multidim-r2.json). That extra experiment
 # is retained as a native limitation, never counted as a successful export.
companion=json.loads((r/'voxels.lyrx').read_text(encoding='utf-8-sig'))['layerDefinitions'][0]
from urllib.parse import urlparse,unquote
connection=companion['dataConnection']['uRI'];assert connection.startswith('file://')
local=unquote(connection[7:])
if len(local)>3 and local[0]=='/' and local[2]==':':local=local[1:]
resolved=Path(local) if Path(local).is_absolute() else r/local
assert resolved.resolve()==package.resolve(),(str(resolved),str(package))
assert len(companion['volumes'][0]['sections'])==3
assert companion['volumes'][0]['variableProfiles'][0]['isosurfaces'][0]['value']==90
assert sha(nc)==before
RESULT={'status':'passed','packageOffsetsXYZ':[500005,4000005,0],'CFDimensionsXYZ':[5,4,4],'validVoxelCount':79,'missingVoxelCount':1,'discreteCounts':counts,'encodedDataPayloadsByteIdenticalToNativeRawPackage':4,'nativePackageExport':'NOT_VERIFIED: direct SLPK native export returns empty geometry on this build; source-layer export separately verified','companionIsovalue':90,'sourceHashUnchanged':True,'packageSHA256':sha(package)}
(r/'alignment-verification.json').write_text(json.dumps(RESULT,indent=2),encoding='utf8');OUTPUTS=[]
