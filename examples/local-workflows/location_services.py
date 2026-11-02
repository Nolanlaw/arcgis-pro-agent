"""Local LocateXT provenance/quarantine and offline feature-locator controls."""
from pathlib import Path
import json,hashlib
out=Path(TASK['outputPath']).resolve();out.mkdir(parents=True,exist_ok=False)
gdb=str(out/'locations.gdb');arcpy.management.CreateFileGDB(str(out),'locations.gdb');sr=arcpy.SpatialReference(4326)
sentences=[('dd','Site A: 47.6000 N, 122.3000 W.'),('dms','Site B: 34 03 00 N, 118 15 00 W.'),('none','Unlocated sample beside the unnamed creek.'),('ambiguous','Reported position: 30.0000, 40.0000; axis order was not supplied.')]
source=out/'sentences.json';source.write_text(json.dumps(sentences,indent=2),encoding='utf8')
extracted=[]
with arcpy.EnvManager(outputCoordinateSystem=sr):
 for key,text in sentences:
  for order in (['PREFER_LONLAT','PREFER_LATLON'] if key=='ambiguous' else ['PREFER_LATLON']):
   name=key+('_xy' if order=='PREFER_LONLAT' else '_yx');p=str(Path(gdb)/name)
   arcpy.conversion.ExtractLocationsText(text,p,in_coor_system=sr,coord_use_lonlat=order,max_features_extracted=10,pre_text_length=80,post_text_length=80)
   arcpy.management.AddFields(p,[['SourceID','TEXT','',32],['Sentence','TEXT','',1024],['Decision','TEXT','',40]])
   decision='QUARANTINED_AXIS_ORDER' if key=='ambiguous' else 'ACCEPTED'
   with arcpy.da.UpdateCursor(p,['SourceID','Sentence','Decision']) as c:
    for row in c:row[:]=[key,text,decision];c.updateRow(row)
   extracted.append({'id':key,'order':order,'name':name,'count':int(arcpy.management.GetCount(p)[0]),'decision':'UNPARSED' if int(arcpy.management.GetCount(p)[0])==0 else decision})
sites=str(Path(gdb)/'locator_reference');arcpy.management.CreateFeatureclass(gdb,'locator_reference','POINT',spatial_reference=sr)
arcpy.management.AddFields(sites,[['AssetName','TEXT','',100],['SiteID','LONG']])
with arcpy.da.InsertCursor(sites,['SHAPE@XY','AssetName','SiteID']) as c:
 for xy,n,i in [((-122.3,47.6),'Unique Mine',1),((-118.25,34.05),'Twin Mine',2),((-117.25,35.05),'Twin Mine',3)]:c.insertRow([xy,n,i])
locpath=str(out/'sites.loc');arcpy.geocoding.CreateFeatureLocator(sites,'*Name AssetName VISIBLE NONE',locpath)
locator=arcpy.geocoding.Locator(locpath);locator.minCandidateScore=80
def plain(value):
 if isinstance(value,dict):return {k:plain(v) for k,v in value.items()}
 if isinstance(value,(list,tuple)):return [plain(v) for v in value]
 if hasattr(value,'JSON'):return json.loads(value.JSON)
 return value
queries={s:plain(locator.geocode(s,False)) for s in ['Unique Mine','Twin Mine','ZZZZZZZZ Completely absent']}
queries['reverse']=plain(locator.reverseGeocode(arcpy.PointGeometry(arcpy.Point(-122.30001,47.60001),sr),False))
manifest={'sourceSHA256':hashlib.sha256(source.read_bytes()).hexdigest(),'extractions':extracted,'queries':queries,'minimumCandidateScore':80,'policy':'Retain all equal-score candidates; do not select the first tied result. Unparsed records and unspecified axis order remain unresolved.'}
(out/'manifest.json').write_text(json.dumps(manifest,indent=2,default=str),encoding='utf8')
RESULT={'status':'created','extractions':extracted,'locatorQueries':queries};OUTPUTS=[str(out)]
