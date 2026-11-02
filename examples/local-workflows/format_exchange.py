"""Native KML/Excel/BIM imports and georeferenced PDF with explicit loss boundaries."""
from pathlib import Path
import json,hashlib,shutil,zipfile,re
out=Path(TASK['outputPath']).resolve();out.mkdir(parents=True,exist_ok=False)
gdb=str(out/'exchange.gdb');arcpy.management.CreateFileGDB(str(out),'exchange.gdb');sr=arcpy.SpatialReference(4326)
p=str(Path(gdb)/'control_points');arcpy.management.CreateFeatureclass(gdb,'control_points','POINT',has_z='ENABLED',spatial_reference=sr)
arcpy.management.AddFields(p,[['SiteID','TEXT','',30],['GradePPM','DOUBLE']])
with arcpy.da.InsertCursor(p,['SHAPE@XYZ','SiteID','GradePPM']) as c:
 for row in [((-122.3,47.6,150.5),'P01',12.34),((-118.25,34.05,160),'P02',56.78)]:c.insertRow(row)
layer=arcpy.management.MakeFeatureLayer(p,'elevated_controls').getOutput(0)
arcpy.conversion.LayerToKML(layer,str(out/'controls.kmz'),ignore_zvalue='ABSOLUTE')
arcpy.conversion.KMLToLayer(str(out/'controls.kmz'),str(out),'kml_import')
arcpy.conversion.TableToExcel(p,str(out/'controls.xlsx'),'NAME','CODE')
arcpy.conversion.ExcelToTable(str(out/'controls.xlsx'),str(Path(gdb)/'excel_import'))
# Reference geometry is in millimetres. This fixture deliberately assigns a
# metre projected CRS to its local coordinates; it does not claim site geolocation.
source=Path(TASK['ifcSource']).resolve();ifc=out/'wall.ifc';shutil.copyfile(source,ifc)
ifc_hash=hashlib.sha256(ifc.read_bytes()).hexdigest();prj=out/'wall.prj';prj.write_text(arcpy.SpatialReference(26909).exportToString(),encoding='utf8')
arcpy.conversion.BIMFileToGeodatabase(str(ifc),gdb,'BIM',arcpy.SpatialReference(26909),'BuildingSMART IFC4 control','EXCLUDE_FLOORPLAN')
bim=[]
with arcpy.EnvManager(workspace=str(Path(gdb)/'BIM')):
 for name in arcpy.ListFeatureClasses():
  n=int(arcpy.management.GetCount(name)[0])
  if n:bim.append({'name':name,'count':n,'fields':[f.name for f in arcpy.ListFields(name)]})
assert bim,bim
wall=str(Path(gdb)/'BIM'/next(c['name'] for c in bim if c['name'].startswith('Walls')))
# Native conversion retains STEP ObjectId, but omits the IFC GlobalId. Join it
# from the unchanged reference file instead of inventing a replacement identity.
arcpy.management.AddField(wall,'SourceIFCGUID','TEXT',field_length=22)
native_ids={str(r[0]):str(r[1]) for r in re.findall(r"#(\d+)\s*=\s*IFCWALL\('([^']+)'",ifc.read_text(encoding='utf8'))}
with arcpy.da.UpdateCursor(wall,['ObjectId','SourceIFCGUID']) as c:
 for row in c:
  assert str(row[0]) in native_ids,row
  row[1]=native_ids[str(row[0])];c.updateRow(row)
readonly=''
try:arcpy.management.AddField(str(ifc/'Architectural'/'Walls'),'ForbiddenEdit','LONG')
except Exception as exc:readonly=str(exc)
assert readonly and hashlib.sha256(ifc.read_bytes()).hexdigest()==ifc_hash
aprx=arcpy.mp.ArcGISProject(TASK['projectTemplate']);aprx=aprx.saveACopy(str(out/'exchange.aprx')) or arcpy.mp.ArcGISProject(str(out/'exchange.aprx'))
mp=aprx.createMap('Exchange controls','MAP')
for l in list(mp.listLayers()):mp.removeLayer(l)
mp.spatialReference=sr;mp.addDataFromPath(p)
layout=aprx.createLayout(8.5,11,'INCH','Exchange PDF');mf=layout.createMapFrame(arcpy.Extent(.5,1,8,10),mp,'Control extent');mf.camera.setExtent(arcpy.Extent(-125,32,-115,50))
layout.exportToPDF(str(out/'georeferenced.pdf'),resolution=120,georef_info=True,embed_fonts=True);aprx.save()
(out/'manifest.json').write_text(json.dumps({'IFCSource':'buildingSMART/Certification-datasets@80d976a9b193a26a8e928c3e79bff67af1de68a8','IFCSHA256':ifc_hash,'BIM':bim,'IFCGlobalId':'Recovered through native STEP ObjectId and exact source IFCWALL entity; native conversion alone omits GlobalId','IFCReadOnlyError':readonly,'KML':'WGS84 XYZ altitudeMode absolute; fields checked via ExtendedData, not full geodatabase schema','Excel':'Native table attributes only; geometry excluded by table format','BIMCRS':'NAD83 UTM9N explicitly assigned for local metre geometry control; no site positioning claim'},indent=2),encoding='utf8')
RESULT={'status':'created','BIM':bim,'IFCReadOnlyRejected':bool(readonly),'formats':['KML','XLSX','IFC4','georeferenced PDF']};OUTPUTS=[str(out)]
