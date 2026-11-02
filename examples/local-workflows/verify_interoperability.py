"""Independent readback of synthetic interchange, metadata and route events."""
from pathlib import Path
import json,math,xml.etree.ElementTree as ET
from arcpy import metadata as md
out=Path(TASK['inputRoot']).resolve();gdb=out/'data.gdb'
metadata_root=Path(TASK.get('metadataRoot',out)).resolve()
expected=[('P01',(500000,4000000,150.5),12.34),('P02',(500100,4000050,160),56.78)]
format_checks=[]
for name in ('points','esri_roundtrip','gpkg_roundtrip'):
    p=str(gdb/name);d=arcpy.Describe(p)
    assert d.hasZ and d.spatialReference.factoryCode==26909
    rows=sorted(arcpy.da.SearchCursor(p,['SiteID','SHAPE@XYZ','ValueNum']))
    assert len(rows)==2
    for (site,xyz,value),(es,ep,ev) in zip(rows,expected):
        assert site==es and math.dist(xyz,ep)<1e-6 and math.isclose(value,ev,abs_tol=1e-10),(name,rows)
    format_checks.append({'format':name,'count':2,'hasZ':True,'wkid':26909})
geographic=[('P01',(-120,35,150.5),12.34),('P02',(-119.9999,35.00005,160),56.78)]
p=str(gdb/'geojson_roundtrip');assert arcpy.Describe(p).spatialReference.factoryCode==4326
rows=sorted(arcpy.da.SearchCursor(p,['SiteID','SHAPE@XYZ','ValueNum']));assert len(rows)==2
for a,b in zip(rows,geographic):assert a[0]==b[0] and math.dist(a[1],b[1])<1e-7 and math.isclose(a[2],b[2],abs_tol=1e-10)
geojson=json.loads((out/'points.geojson').read_text(encoding='utf-8'))
assert geojson['type']=='FeatureCollection' and len(geojson['features'])==2
assert all(f['geometry']['type']=='Point' and len(f['geometry']['coordinates'])==3 for f in geojson['features'])
format_checks.append({'format':'GeoJSON','count':2,'hasZ':True,'wkid':4326})
cad=out/'cad.gdb'/'CadData'
cadpoints=sorted(row[0] for row in arcpy.da.SearchCursor(str(cad/'Point'),['SHAPE@XYZ']))
assert len(cadpoints)==2
for p,e in zip(cadpoints,sorted(r[1] for r in expected)):assert math.dist(p,e)<1e-6
cadlines=list(arcpy.da.SearchCursor(str(cad/'Polyline'),['SHAPE@']))
assert len(cadlines)==1
vertices=[(p.X,p.Y,p.Z) for p in cadlines[0][0].getPart(0)]
assert vertices==[(500000,4000000,100),(500050,4000050,110),(500100,4000100,120)],vertices
format_checks.append({'format':'DXF_R2018','points':2,'lines':1,'hasZ':True,'attributeFields':[f.name for f in arcpy.ListFields(str(cad/'Point')) if f.name in ('SiteID','ValueNum')],'scope':'Geometry/Z roundtrip; full GIS schema not promised'})

metadata_checks=[]
for name in ('points','metadata_fgdc_csdgm','metadata_iso19139'):
    item=md.Metadata(str(gdb/name))
    assert item.title=='Synthetic geology control points',(name,item.title)
    assert 'two independent control observations' in item.summary.lower()
    assert 'elevations in meters' in item.description.lower()
    assert {'geology','synthetic','control'} <= {t.strip() for t in item.tags.split(',')}
    metadata_checks.append({'item':name,'title':item.title,'tags':item.tags})
arc=ET.parse(metadata_root/'metadata_arcgis.xml').getroot();assert arc.findtext('./dataIdInfo/idCitation/resTitle')=='Synthetic geology control points'
fgdc=ET.parse(metadata_root/'metadata_FGDC_CSDGM.xml').getroot();assert fgdc.findtext('./idinfo/citation/citeinfo/title')=='Synthetic geology control points'
ns={'gmd':'http://www.isotc211.org/2005/gmd','gco':'http://www.isotc211.org/2005/gco'}
iso=ET.parse(metadata_root/'metadata_ISO19139.xml').getroot();assert iso.tag=='{'+ns['gmd']+'}MD_Metadata'
assert iso.findtext('./gmd:identificationInfo/*/gmd:citation/gmd:CI_Citation/gmd:title/gco:CharacterString',namespaces=ns)=='Synthetic geology control points'

routes=str(gdb/'routes');assert arcpy.Describe(routes).hasM
route_rows=list(arcpy.da.SearchCursor(routes,['RouteID','SHAPE@']));assert len(route_rows)==2
for rid,shape in route_rows:
    vertices=sorted((p.X,p.Y,p.M) for p in shape.getPart(0))
    assert math.isclose(vertices[0][0],500000) and math.isclose(vertices[-1][0],500100)
    assert [vertices[0][2],vertices[-1][2]]==([10,110] if rid=='F' else [110,10])
    assert math.isclose(shape.length,100,abs_tol=1e-6)
point_rows=list(arcpy.da.SearchCursor(str(gdb/'located_points'),['EventID','RouteID','Meas','LOC_ERROR','SHAPE@']))
valid=[];invalid=[]
for eid,rid,m,error,shape in point_rows:
    if eid=='outside':
        assert shape is None or shape.pointCount==0
        assert str(error).strip().upper() in ('ROUTE MEASURE NOT FOUND','未找到路径测量'),error
        invalid.append({'event':eid,'error':str(error)})
    else:
        x=500000+(m-10 if rid=='F' else 110-m);y=4000000+(0 if rid=='F' else 10)
        assert shape is not None and math.dist([shape.firstPoint.X,shape.firstPoint.Y],[x,y])<1e-6,(eid,shape.JSON if shape else None)
        assert not error or str(error).strip().upper() in ('NO ERROR','NO_ERROR','无错误'),error
        valid.append(eid)
assert len(valid)==6 and len(invalid)==1,(valid,invalid)
line_rows=list(arcpy.da.SearchCursor(str(gdb/'located_lines'),['EventID','RouteID','FromM','ToM','SHAPE@']))
assert len(line_rows)==3
for eid,rid,frm,to,shape in line_rows:
    xs=sorted(p.X for p in shape.getPart(0))
    wanted=sorted([500000+(m-10 if rid=='F' else 110-m) for m in (frm,to)])
    assert math.isclose(xs[0],wanted[0],abs_tol=1e-6) and math.isclose(xs[-1],wanted[-1],abs_tol=1e-6)
    assert math.isclose(shape.length,abs(to-frm),abs_tol=1e-6)
located=sorted((r,float(m)) for r,m in arcpy.da.SearchCursor(str(gdb/'located_measures'),['RouteID','FoundM']))
assert len(located)==6
for a,b in zip(located,[(r,m) for r in ('F','R') for m in (10,60,110)]):assert a[0]==b[0] and math.isclose(a[1],b[1],abs_tol=1e-6)
overlap=list(arcpy.da.SearchCursor(str(gdb/'overlap'),['RouteID','FromM','ToM']))
assert len(overlap)==1 and overlap[0][0]=='F' and list(overlap[0][1:])==[40,60],overlap
RESULT={'formats':format_checks,'metadata':metadata_checks,'metadataXmlRoots':{'ArcGIS':arc.tag,'FGDC':fgdc.tag,'ISO19139':iso.tag},'routeDirections':2,'locatedValidPoints':6,'invalidEvents':invalid,'lineEvents':3,'locatedMeasures':located,'intersectionInterval':[40,60],'allNativeReadbackAssertionsPassed':True,'limits':'Core metadata fields and native conversion; no full standard-conformance certificate, BIM or enterprise LRS acceptance'}
OUTPUTS=[]
