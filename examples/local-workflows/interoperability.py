"""Synthetic native format, metadata and route-event workflow.
Run via worker.script with a NEW TASK.outputPath. No original data are inputs.
"""
from pathlib import Path
import json
from arcpy import metadata as md
out=Path(TASK['outputPath']).resolve();out.mkdir(parents=True,exist_ok=False)
gdb=str(out/'data.gdb');arcpy.management.CreateFileGDB(str(out),'data.gdb')
sr=arcpy.SpatialReference(26909)

def fc(name,kind='POINT',z=True,crs=sr):
    p=str(Path(gdb)/name)
    arcpy.management.CreateFeatureclass(gdb,name,kind,has_z='ENABLED' if z else 'DISABLED',spatial_reference=crs)
    return p

def fields(p,items):
    for name,kind in items:arcpy.management.AddField(p,name,kind)

points=fc('points');fields(points,[('SiteID','TEXT'),('ValueNum','DOUBLE')])
with arcpy.da.InsertCursor(points,['SHAPE@XYZ','SiteID','ValueNum']) as c:
    c.insertRow([(500000,4000000,150.5),'P01',12.34]);c.insertRow([(500100,4000050,160),'P02',56.78])
line=fc('line','POLYLINE');fields(line,[('LineID','TEXT')])
with arcpy.da.InsertCursor(line,['SHAPE@','LineID']) as c:
    c.insertRow([arcpy.Polyline(arcpy.Array([arcpy.Point(500000,4000000,100),arcpy.Point(500050,4000050,110),arcpy.Point(500100,4000100,120)]),sr,True),'L01'])
esri=str(out/'points.json')
arcpy.conversion.FeaturesToJSON(points,esri,include_z_values='Z_VALUES')
arcpy.conversion.JSONToFeatures(esri,str(Path(gdb)/'esri_roundtrip'))
geo=fc('geographic',crs=arcpy.SpatialReference(4326));fields(geo,[('SiteID','TEXT'),('ValueNum','DOUBLE')])
with arcpy.da.InsertCursor(geo,['SHAPE@XYZ','SiteID','ValueNum']) as c:
    c.insertRow([(-120,35,150.5),'P01',12.34]);c.insertRow([(-119.9999,35.00005,160),'P02',56.78])
geojson=str(out/'points.geojson')
arcpy.conversion.FeaturesToJSON(geo,geojson,include_z_values='Z_VALUES',geoJSON='GEOJSON',outputToWGS84='WGS84')
arcpy.conversion.JSONToFeatures(geojson,str(Path(gdb)/'geojson_roundtrip'),'POINT')
gpkg=str(out/'points.gpkg');arcpy.management.CreateSQLiteDatabase(gpkg,'GEOPACKAGE')
arcpy.conversion.ExportFeatures(points,str(Path(gpkg)/'points'))
arcpy.conversion.ExportFeatures(str(Path(gpkg)/'points'),str(Path(gdb)/'gpkg_roundtrip'))
dxf=str(out/'points_and_line.dxf')
arcpy.conversion.ExportCAD([points,line],'DXF_R2018',dxf,'IGNORE_FILENAMES_IN_TABLES','APPEND_TO_EXISTING_FILES')
cad=str(out/'cad.gdb');arcpy.management.CreateFileGDB(str(out),'cad.gdb')
arcpy.conversion.CADToGeodatabase(dxf,cad,'CadData',1000,sr)

metadata=md.Metadata(points)
metadata.synchronize('ALWAYS')
metadata.title='Synthetic geology control points'
metadata.tags='geology, synthetic, control'
metadata.summary='Test only: two independent control observations.'
metadata.description='Two XYZ observations in NAD83 UTM zone 9N; elevations in meters.'
metadata.save()
metadata=md.Metadata(points)
metadata.saveAsXML(str(out/'metadata_arcgis.xml'))
for kind in ('FGDC_CSDGM','ISO19139'):
    target=out/('metadata_'+kind+'.xml')
    metadata.exportMetadata(str(target),kind,'REMOVE_ALL_SENSITIVE_INFO')
    imported=fc('metadata_'+kind.lower())
    item=md.Metadata(imported);item.importMetadata(str(target),kind);item.save()

route_source=fc('route_source','POLYLINE',False)
fields(route_source,[('RouteID','TEXT'),('FromM','DOUBLE'),('ToM','DOUBLE')])
with arcpy.da.InsertCursor(route_source,['SHAPE@','RouteID','FromM','ToM']) as c:
    for rid,y,frm,to in [('F',4000000,10,110),('R',4000010,110,10)]:
        c.insertRow([arcpy.Polyline(arcpy.Array([arcpy.Point(500000,y),arcpy.Point(500100,y)]),sr),rid,frm,to])
routes=str(Path(gdb)/'routes')
arcpy.lr.CreateRoutes(route_source,'RouteID',routes,'TWO_FIELDS','FromM','ToM')

def table(name,cols,rows):
    p=str(Path(gdb)/name);arcpy.management.CreateTable(gdb,name);fields(p,cols)
    with arcpy.da.InsertCursor(p,[n for n,t in cols]) as c:
        for r in rows:c.insertRow(r)
    return p
point_rows=[(rid+str(m),rid,m) for rid in ('F','R') for m in (10,60,110)]+[('outside','F',0)]
pt=table('point_events',[('EventID','TEXT'),('RouteID','TEXT'),('Meas','DOUBLE')],point_rows)
pl=arcpy.lr.MakeRouteEventLayer(routes,'RouteID',pt,'RouteID POINT Meas','point_event_layer',add_error_field='ERROR_FIELD').getOutput(0)
arcpy.management.CopyFeatures(pl,str(Path(gdb)/'located_points'))
lt=table('line_events',[('EventID','TEXT'),('RouteID','TEXT'),('FromM','DOUBLE'),('ToM','DOUBLE')],[('one','F',10,60),('two','F',40,90),('reverse','R',20,80)])
ll=arcpy.lr.MakeRouteEventLayer(routes,'RouteID',lt,'RouteID LINE FromM ToM','line_event_layer',add_error_field='ERROR_FIELD').getOutput(0)
arcpy.management.CopyFeatures(ll,str(Path(gdb)/'located_lines'))
valid=arcpy.management.MakeFeatureLayer(str(Path(gdb)/'located_points'),'valid_events',"EventID <> 'outside'").getOutput(0)
arcpy.lr.LocateFeaturesAlongRoutes(valid,routes,'RouteID','0.01 Meters',str(Path(gdb)/'located_measures'),'RouteID POINT FoundM',in_fields='NO_FIELDS')
cols=[('RouteID','TEXT'),('FromM','DOUBLE'),('ToM','DOUBLE')]
a=table('event_a',cols,[('F',10,60)]);b=table('event_b',cols,[('F',40,90)])
arcpy.lr.OverlayRouteEvents(a,'RouteID LINE FromM ToM',b,'RouteID LINE FromM ToM','INTERSECT',str(Path(gdb)/'overlap'),'RouteID LINE FromM ToM')
RESULT={'gdb':gdb,'cadGdb':cad,'formats':['Esri JSON XYZ','WGS84 GeoJSON XYZ','GeoPackage XYZ','DXF_R2018 geometry'],
        'metadata':['ArcGIS XML','FGDC_CSDGM','ISO19139'],'routeCases':['forward/reverse measures','endpoint events','overlap','outside measure error'],
        'limits':['GeoJSON geographic case uses WGS84, with no implicit datum conversion.','CAD is checked for geometry and Z; GIS relationship, rules and full attributes are not promised.','Metadata conversion and core fields are checked, not full standards-conformance certification.']}
(out/'recipe-result.json').write_text(json.dumps(RESULT,ensure_ascii=False,indent=2),encoding='utf-8')
OUTPUTS=[str(out)]
