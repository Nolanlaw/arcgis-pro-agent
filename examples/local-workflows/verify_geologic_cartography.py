"""Independent geometry, topology, symbol, annotation and atlas readback."""
from pathlib import Path
import json,math,uuid,numpy as np
r=Path(TASK['inputRoot']).resolve();db=str(r/'geology.gdb');fd=str(Path(db)/'Map')
m=json.loads((r/'manifest.json').read_text(encoding='utf8'))
assert int(arcpy.management.GetCount(str(Path(fd)/'MapUnits'))[0])==6
areas={};bounds={}
for geometry,unit in arcpy.da.SearchCursor(str(Path(fd)/'MapUnits'),['SHAPE@','Unit']):
 areas[unit]=areas.get(unit,0)+geometry.area;assert geometry.spatialReference.factoryCode==26909
 y=geometry.trueCentroid.Y-4000000;assert unit==['K1','J2','T3'][int(y//100)]
assert areas=={'K1':40000.,'J2':40000.,'T3':40000.},areas
errors={n:int(arcpy.management.GetCount(str(Path(db)/('TopologyErrors_'+n)))[0]) for n in ['point','line','poly']};assert not any(errors.values()),errors
assert np.array_equal(arcpy.RasterToNumPyArray(str(r/'dem.tif')),np.broadcast_to((295-10*np.arange(30))[:,None],(30,40)))
assert arcpy.Raster(str(r/'hillshade.tif')).width==40
section={u:g.area for g,u in arcpy.da.SearchCursor(str(Path(db)/'SectionUnits'),['SHAPE@','Unit'])};assert section=={'K1':25000.,'J2':15000.,'T3':5000.},section
column={u:(g.extent.YMin,g.extent.YMax,t) for g,u,t in arcpy.da.SearchCursor(str(Path(db)/'ColumnUnits'),['SHAPE@','Unit','ThicknessM'])};assert column=={'K1':(0.,100.,100.),'J2':(100.,200.,100.),'T3':(200.,300.,100.)}
for geometry,side in arcpy.da.SearchCursor(str(Path(fd)/'ThrustTeeth'),['SHAPE@','HangingWall']):assert geometry.extent.XMax==500200 and geometry.trueCentroid.X<500200 and side=='west'
p=arcpy.mp.ArcGISProject(str(r/'geologic-atlas.aprx'));mp=p.listMaps('Geologic sheet')[0];assert mp.referenceScale==3000
assert type(mp.getDefinition('V3').generalPlacementProperties).__name__=='CIMMaplexGeneralPlacementProperties'
probe=r/('independent-read-'+uuid.uuid4().hex[:8]);probe.mkdir();bl=mp.listLayers('Bedding')[0];bl.saveACopy(str(probe/'native-bedding.lyrx'))
c=json.loads((probe/'native-bedding.lyrx').read_text(encoding='utf-8-sig'))['layerDefinitions'][0]
directions={};rotations={};dips={i:d for i,d in arcpy.da.SearchCursor(str(Path(fd)/'Bedding'),['CaseID','Dip'])}
for group in c['renderer']['groups']:
 for symbol in group['classes']:
  idx=int(symbol['values'][0]['fieldValues'][0]);v=symbol['symbol']['symbol']['symbolLayers'][0];angle=v.get('rotation',0)
  assert v['type']=='CIMVectorMarker' and abs(v['size']-5*72/25.4)<1e-8
  paths=v['markerGraphics'][0]['geometry']['paths'];assert paths==[[[-2.5,0],[2.5,0]],[[0,0],[0,-1]]]
  heading=math.degrees(math.atan2(math.sin(math.radians(angle)),-math.cos(math.radians(angle))))%360
  if abs(heading-360)<1e-9:heading=0.
  directions[idx]=heading;rotations[idx]=angle
for idx,expected in enumerate([0,90,180,270,45],1):assert abs((directions[idx]-expected+180)%360-180)<1e-8
annos=[]
for fc in arcpy.ListFeatureClasses(feature_type='Annotation',feature_dataset='') or []:pass
with arcpy.EnvManager(workspace=db):annos=arcpy.ListFeatureClasses(feature_type='Annotation')
assert len(annos)==1,annos
rows=list(arcpy.da.SearchCursor(str(Path(db)/annos[0]),['TextString','Status']));assert len(rows)==5 and {t for t,s in rows}=={'30','40','50','60','70'} and all(s==0 for t,s in rows),rows
layouts=p.listLayouts();assert len(layouts)==3
west=p.listLayouts('West adjoining sheet')[0].listElements('MAPFRAME_ELEMENT','Geologic map')[0].camera.getExtent();east=p.listLayouts('East adjoining sheet')[0].listElements('MAPFRAME_ELEMENT','Geologic map')[0].camera.getExtent()
assert abs(west.XMax-east.XMin)<.001 and abs(west.XMax-500200)<.001 and abs(west.YMin-east.YMin)<.001 and abs(west.YMax-east.YMax)<.001,(west.JSON,east.JSON)
assert all(not l.isBroken for mm in p.listMaps() for l in mm.listLayers())
RESULT={'status':'passed','mapUnitAreasM2':areas,'topologyErrors':errors,'beddingDipDirections':directions,'beddingRotationsCCW':rotations,'placedAnnotation':5,'faultTeethWest':6,'sectionAreasM2':section,'columnUnits':column,'adjoiningBoundaryEastingM':500200,'nativeLayouts':3,'nativeMaplex':True,'scope':'Declared analytic controls; PDF rendering and fonts inspected separately'}
(r/'verification.json').write_text(json.dumps(RESULT,indent=2),encoding='utf8');OUTPUTS=[str(probe)]
