"""Independent project/report/chart persistence and source aggregation readback."""
from pathlib import Path
import json
import xml.etree.ElementTree as ET

out=Path(TASK['inputRoot']).resolve()
project=arcpy.mp.ArcGISProject(str(out/'authoring.aprx'))
assert not project.listBrokenDataSources()
report=project.listReports('Grouped control report')[0]
assert report.pageInfo['width']==8.5 and report.pageInfo['height']==11
layer=project.listMaps('Authoring controls')[0].listLayers('Control observations')[0]
records=list(arcpy.da.SearchCursor(layer,['SiteID','Region','DepthM']))
assert records==[('N01','North',100.0),('N02','North',200.0),('N03','North',300.0),('S01','South',400.0),('S02','South',500.0)]
assert {region:sum(r[2] for r in records if r[1]==region) for region in ['North','South']}=={'North':600,'South':900}
charts=layer.getDefinition('V3').charts
assert charts is not None and len(charts)==1
chart_json={'name':charts[0].name,'series':[{'name':s.name,'fields':s.fields,'groupFields':s.groupFields,'aggregation':s.fieldAggregation} for s in charts[0].series]}
assert 'Region' in json.dumps(chart_json) and 'DepthM' in json.dumps(chart_json)
svg=ET.parse(out/'depth_by_region.svg')
text=' '.join(' '.join(n.itertext()) for n in svg.iter() if n.tag.endswith('text'))
assert 'North' in text and 'South' in text and 'Depth' in text
RESULT={'status':'passed','reports':len(project.listReports()),'sourceRows':5,'groupSums':{'North':600,'South':900},'charts':len(charts),'nativeChart':chart_json,'subreportAndLiveSelection':'still awaiting native SDK acceptance'}
OUTPUTS=[]
