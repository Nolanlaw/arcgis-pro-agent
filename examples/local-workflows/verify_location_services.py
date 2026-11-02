"""Independent native persisted geometry and locator candidate readback."""
from pathlib import Path
import json,math,hashlib
root=Path(TASK['inputRoot']).resolve();gdb=root/'locations.gdb';m=json.loads((root/'manifest.json').read_text(encoding='utf8'))
sentences=dict(json.loads((root/'sentences.json').read_text(encoding='utf8')))
assert hashlib.sha256((root/'sentences.json').read_bytes()).hexdigest()==m['sourceSHA256']
expected={'dd_yx':(-122.3,47.6),'dms_yx':(-118.25,34.05),'ambiguous_xy':(30,40),'ambiguous_yx':(40,30)}
for name,xy in expected.items():
 p=str(gdb/name);rows=list(arcpy.da.SearchCursor(p,['SHAPE@XY','SourceID','Sentence','Decision']))
 assert len(rows)==1,(name,rows)
 point,key,text,status=rows[0];assert math.dist(point,xy)<1e-7,(name,point,xy)
 assert text==sentences[key] and status==('QUARANTINED_AXIS_ORDER' if key=='ambiguous' else 'ACCEPTED')
 assert arcpy.Describe(p).spatialReference.factoryCode==4326
assert int(arcpy.management.GetCount(str(gdb/'none_yx'))[0])==0
loc=arcpy.geocoding.Locator(str(root/'sites.loc'));loc.minCandidateScore=80
exact=loc.geocode('Unique Mine',False);ties=loc.geocode('Twin Mine',False);absent=loc.geocode('ZZZZZZZZ Completely absent',False)
def shape(r):
 g=r['Shape'];p=g.firstPoint if hasattr(g,'firstPoint') else g;return (p.X,p.Y)
assert len(exact)==1 and math.dist(shape(exact[0]),(-122.3,47.6))<1e-7,exact
assert len(ties)==2 and sorted(round(r['Score'],5) for r in ties)==[100,100],ties
assert all(math.dist(a,b)<1e-7 for a,b in zip(sorted(shape(r) for r in ties),[(-118.25,34.05),(-117.25,35.05)])),ties
assert all(r['Status']=='T' for r in ties) and exact[0]['Status']=='M'
assert not absent,absent
reverse=loc.reverseGeocode(arcpy.PointGeometry(arcpy.Point(-122.30001,47.60001),arcpy.SpatialReference(4326)),False)
assert math.dist(shape(reverse),(-122.3,47.6))<1e-7,reverse
assert int(arcpy.management.GetCount(str(gdb/'locator_reference'))[0])==3
RESULT={'status':'passed','formatControls':2,'unparsedPreserved':True,'ambiguousAlternativesQuarantined':2,'uniqueMatch':1,'equalScoreCandidates':2,'unmatched':0,'reverseMatchesKnownPoint':True,'referenceRowsPreserved':3};OUTPUTS=[]
