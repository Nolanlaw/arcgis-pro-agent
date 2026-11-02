from pathlib import Path
import json,sys,requests,numpy as np
sys.path.insert(0,str(Path(TASK['libraryRoot']).resolve()))
import rasterio
from rasterio.windows import Window
p=Path(TASK['inputRoot']);m=json.loads((p/'manifest.json').read_text(encoding='utf8'));search=json.loads((p/'search-response.json').read_text(encoding='utf8'))
response=requests.post(m['api']+'/search',json=m['query'],timeout=60);response.raise_for_status();again=response.json();assert sorted(f['id'] for f in again['features'])==sorted(m['ids'])
item=next(f for f in search['features'] if f['id']==m['selectedItem']);asset=item['assets']['red'];w=m['window']
with rasterio.open(asset['href']) as r:
 assert r.crs.to_epsg()==m['epsg'] and r.count==m['bandCount']==1
 raw=r.read(1,window=Window(w['col'],w['row'],8,8));native=np.load(p/'native_red_samples.npy')
 assert np.array_equal(raw,native),{'native':native.tolist(),'raw':raw.tolist()}
 assert r.nodata==0 and float(m['nativeNoData'])==r.nodata
 assert r.res==tuple(m['cellM'])
with rasterio.open(p/'red_subset.tif') as saved:assert np.array_equal(saved.read(1),native) and saved.crs.to_epsg()==m['epsg']
RESULT={'status':'passed','repeatQueryIds':sorted(m['ids']),'pixelsComparedBetweenArcPyAndGDAL':64,'band':'red','epsg':m['epsg'],'NoData':0,'nativeSubsetPixelsUnchanged':True};OUTPUTS=[]
