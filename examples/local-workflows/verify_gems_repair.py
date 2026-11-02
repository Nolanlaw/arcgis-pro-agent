"""Inspect original HTML and persisted GeMS tables without using producer functions."""
from pathlib import Path
import json,hashlib,html,re
root=Path(TASK['inputRoot']).resolve();m=json.loads((root/'manifest.json').read_text(encoding='utf8'));db=root/'geology.gdb'
def missing(section):
 text=(root/m[section]['errors']).read_text(encoding='utf-8-sig')
 match=re.search(r'name=UnitsMissing2\b(.*?)(?:<h4|$)',text,re.S)
 return html.unescape(match.group(1)) if match else ''
assert 'QMISS' in missing('before') and 'QMISS' not in missing('after')
rows=list(arcpy.da.SearchCursor(str(db/'GeologicMap/MapUnitPolys'),['MapUnitPolys_ID','MapUnit','DataSourceID','SHAPE@AREA','SHAPE@JSON']))
assert len(rows)==1 and rows[0][:3]==('MUP_1','QMISS','DS_1') and abs(rows[0][3]-10000)<1e-6
assert hashlib.sha256(rows[0][4].encode()).hexdigest()==m['polygonGeometrySHA256']
dmu=list(arcpy.da.SearchCursor(str(db/'DescriptionOfMapUnits'),['MapUnit','DescriptionSourceID','HierarchyKey']));assert dmu==[('QMISS','DS_1','01')],dmu
sources={r[0] for r in arcpy.da.SearchCursor(str(db/'DataSources'),['DataSources_ID'])};assert 'DS_1' in sources
assert 'Skip topology check: False' in '\n'.join((root/p).read_text(encoding='utf-8-sig') for p in m['after']['html'])
RESULT={'status':'passed','originalValidatorErrorRemoved':True,'DMUAndSourcesConsistent':True,'polygonCount':1,'polygonAreaM2':rows[0][3],'geometryPreserved':True,'originalTopologyChecked':True,'wholeMapCompliance':'not claimed; full original reports retained'};OUTPUTS=[]
