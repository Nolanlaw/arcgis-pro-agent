"""Required metadata fields and independently derived geographic bounds."""
from pathlib import Path
import json,datetime
from arcpy import metadata as md
out=Path(TASK['outputPath']).resolve();out.mkdir(parents=True,exist_ok=False)
gdb=str(out/'metadata.gdb');arcpy.management.CreateFileGDB(str(out),'metadata.gdb')
p=str(Path(gdb)/'observations');arcpy.management.CreateFeatureclass(gdb,'observations','POINT',spatial_reference=arcpy.SpatialReference(4326))
with arcpy.da.InsertCursor(p,['SHAPE@XY']) as c:
 for xy in [(-122.3,47.6),(-118.25,34.05)]:c.insertRow([xy])
contact='<cntinfo><cntorgp><cntorg>Acceptance team</cntorg></cntorgp><cntaddr><addrtype>mailing</addrtype><city>Test city</city><state>Test state</state><postal>00000</postal><country>Test country</country></cntaddr><cntvoice>Not applicable</cntvoice><cntemail>test@example.invalid</cntemail></cntinfo>'
xml='''<?xml version="1.0" encoding="UTF-8"?><metadata><idinfo><citation><citeinfo><origin>Acceptance team</origin><pubdate>20240229</pubdate><title>Coordinate control observations</title><geoform>vector digital data</geoform></citeinfo></citation><descript><abstract>Two synthetic coordinate controls for metadata exchange.</abstract><purpose>Verify required metadata fields and geographic extent.</purpose></descript><timeperd><timeinfo><sngdate><caldate>20240229</caldate></sngdate></timeinfo><current>ground condition</current></timeperd><status><progress>Complete</progress><update>None planned</update></status><spdom><bounding><westbc>-122.3</westbc><eastbc>-118.25</eastbc><northbc>47.6</northbc><southbc>34.05</southbc></bounding></spdom><keywords><theme><themekt>None</themekt><themekey>geology</themekey></theme></keywords><accconst>None</accconst><useconst>Synthetic acceptance data only</useconst><ptcontac>'''+contact+'''</ptcontac></idinfo><dataqual><attracc><attraccr>Known synthetic controls</attraccr></attracc><logic>Two independent known locations</logic><complete>Both controls included</complete><posacc><horizpa><horizpar>Exact declared decimal degrees</horizpar></horizpa></posacc><lineage><procstep><procdesc>Created two known control points.</procdesc><procdate>20240229</procdate></procstep></lineage></dataqual><spdoinfo><direct>Point</direct><ptvctinf><sdtsterm><sdtstype>Entity point</sdtstype><ptvctcnt>2</ptvctcnt></sdtsterm></ptvctinf></spdoinfo><spref><horizsys><geograph><latres>0.0000001</latres><longres>0.0000001</longres><geogunit>Decimal degrees</geogunit></geograph><geodetic><horizdn>WGS84</horizdn><ellips>WGS84</ellips><semiaxis>6378137</semiaxis><denflat>298.257223563</denflat></geodetic></horizsys></spref><metainfo><metd>20240229</metd><metc>'''+contact+'''</metc><metstdn>FGDC Content Standard for Digital Geospatial Metadata</metstdn><metstdv>FGDC-STD-001-1998</metstdv></metainfo></metadata>'''
seed=out/'input_fgdc.xml';seed.write_text(xml,encoding='utf8')
item=md.Metadata(p);item.importMetadata(str(seed),'FGDC_CSDGM');item.save()
item=md.Metadata(p);item.synchronize('SELECTIVE');item.save()
item=md.Metadata(p);item.saveAsXML(str(out/'arcgis.xml'))
for standard in ['FGDC_CSDGM','ISO19139']:
 target=out/(standard+'.xml');item.exportMetadata(str(target),standard,'REMOVE_ALL_SENSITIVE_INFO')
 restored=str(Path(gdb)/('import_'+standard.lower()));arcpy.management.CopyFeatures(p,restored)
 other=md.Metadata(restored);other.importMetadata(str(target),standard);other.save()
(out/'manifest.json').write_text(json.dumps({'title':'Coordinate control observations','origin':'Acceptance team','date':'2024-02-29','extent':[-122.3,34.05,-118.25,47.6],'standards':['FGDC-STD-001-1998','ISO19139'],'scope':'Required identification/contact/date/extent checks, not an external accreditation of every optional standards element.'},indent=2),encoding='utf8')
RESULT={'status':'created','exports':['ArcGIS XML','FGDC_CSDGM','ISO19139'],'nativeReimported':True};OUTPUTS=[str(out)]
