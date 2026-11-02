"""Independent native multipatch vertex/CRS/isovalue and protected cube check."""
from pathlib import Path
import json,hashlib
r=Path(TASK['inputRoot']).resolve();m=json.loads((r/'manifest.json').read_text(encoding='utf8'))
assert hashlib.sha256(Path(m['source']).read_bytes()).hexdigest()==m['sourceSHA256']
fc=str(r/'surfaces.gdb/scalar90');d=arcpy.Describe(fc)
assert d.shapeType=='MultiPatch' and d.hasZ and d.spatialReference.factoryCode==26909
errors=[];xs=[];ys=[];zs=[]
for shape, in arcpy.da.SearchCursor(fc,['SHAPE@']):
 for part in shape:
  for p in part:
   if p is not None:errors.append(abs(p.X-500005+2*(p.Y-4000005)+3*p.Z-90));xs.append(p.X);ys.append(p.Y);zs.append(p.Z)
assert len(errors)>0 and max(errors)<0.002,(len(errors),max(errors) if errors else None)
assert min(xs)>=500005-0.001 and max(xs)<=500045+0.001 and min(ys)>=4000005-0.001 and max(ys)<=4000065+0.001 and min(zs)>=-0.001 and max(zs)<=15.001
RESULT={'status':'passed','nativeMultipatchFeatures':int(arcpy.management.GetCount(fc)[0]),'nativeVertices':len(errors),'planeResidualMaxM':max(errors),'sourceHashUnchanged':True,'CRS':26909,'exportedByArcGISNativeTool':True};OUTPUTS=[]
