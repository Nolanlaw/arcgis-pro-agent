"""Inspect KML XML/XLSX cells and native BIM geometry/fields independently."""
from pathlib import Path
import json,hashlib,zipfile,xml.etree.ElementTree as ET,math
from openpyxl import load_workbook
root=Path(TASK['inputRoot']).resolve();m=json.loads((root/'manifest.json').read_text(encoding='utf8'));gdb=root/'exchange.gdb'
with zipfile.ZipFile(root/'controls.kmz') as z:kml=ET.fromstring(z.read(next(n for n in z.namelist() if n.endswith('.kml'))))
ns={'k':'http://www.opengis.net/kml/2.2'};coords=[]
for point in kml.findall('.//k:Point',ns):
 v=[float(x) for x in point.findtext('k:coordinates',namespaces=ns).strip().split(',')];coords.append(v)
 assert point.findtext('k:altitudeMode',namespaces=ns)=='absolute'
assert len(coords)==2
for a,b in zip(sorted(coords),[[-122.3,47.6,150.5],[-118.25,34.05,160]]):assert math.dist(a,b)<1e-7
wb=load_workbook(root/'controls.xlsx',data_only=True,read_only=True);rows=list(wb.active.values);header=list(rows[0]);i=header.index('SiteID');j=header.index('GradePPM');assert sorted((r[i],r[j]) for r in rows[1:])==[('P01',12.34),('P02',56.78)];wb.close()
assert sorted(arcpy.da.SearchCursor(str(gdb/'excel_import'),['SiteID','GradePPM']))==[('P01',12.34),('P02',56.78)]
wall=str(gdb/'BIM'/next(c['name'] for c in m['BIM'] if c['name'].startswith('Walls')));assert int(arcpy.management.GetCount(wall)[0])==1
fields={f.name.lower():f.name for f in arcpy.ListFields(wall)};geom=next(arcpy.da.SearchCursor(wall,['SHAPE@']))[0];extent=geom.extent
assert arcpy.Describe(wall).spatialReference.factoryCode==26909
dimensions=[extent.XMax-extent.XMin,extent.YMax-extent.YMin,extent.ZMax-extent.ZMin]
assert max(abs(a-b) for a,b in zip(dimensions,[3,.3,2]))<1e-4,dimensions
guidfield=fields.get('sourceifcguid')
assert guidfield,fields
values=[str(r[0]) for r in arcpy.da.SearchCursor(wall,[guidfield])];assert any('3ZYW59sxj8lei475l7EhLU' in v for v in values),values
assert hashlib.sha256((root/'wall.ifc').read_bytes()).hexdigest()==m['IFCSHA256'] and m['IFCReadOnlyError']
pdf=(root/'georeferenced.pdf').read_bytes();assert pdf.startswith(b'%PDF') and b'/Measure' in pdf and b'/GPTS' in pdf and b'/GCS' in pdf
aprx=arcpy.mp.ArcGISProject(str(root/'exchange.aprx'));assert not aprx.listBrokenDataSources()
RESULT={'status':'passed','KMLAbsoluteXYZ':coords,'XLSXNativeAttributeRows':2,'IFCWallCount':1,'IFCDimensionsMetres':dimensions,'IFCGUIDPreserved':True,'IFCUnchangedAndReadOnly':True,'georeferencedPDFHasMeasureGPTSandGCS':True,'projectReopened':True};OUTPUTS=[]
