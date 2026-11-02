"""Independent analytic plane, production schema, hydro flags and map-scale checks."""
from pathlib import Path
import json
import math
import sys
import numpy as np
sys.path.insert(0,TASK['pyprojRoot'])
from pyproj import Transformer,Geod

out=Path(TASK['outputPath']);out.mkdir(parents=True,exist_ok=False)
root=Path(TASK['inputRoot']);data_root=Path(TASK['dataRoot']);gdb=data_root/'topographic.gdb'
profile=json.loads((data_root/'production-profile.json').read_text(encoding='utf8'))
assert profile['id']=='topographic-control-v1' and profile['scale']==5000
assert profile['contourMinimumLengthM']==.001
schema={}
types={'DOUBLE':'Double','SHORT':'SmallInteger','TEXT':'String'}
for name,fields in profile['schema'].items():
 path=str(gdb/name);actual={f.name:f.type for f in arcpy.ListFields(path)}
 assert arcpy.Describe(path).spatialReference.factoryCode==26909
 for field,kind in fields.items():assert actual[field]==types[kind],(name,field,actual[field])
 schema[name]={f:actual[f] for f in fields}
raster=arcpy.Raster(str(TASK.get('demPath',data_root/'control-dem.tif')))
array=arcpy.RasterToNumPyArray(raster)
assert array.shape==(120,120) and raster.meanCellWidth==raster.meanCellHeight==10
xs=raster.extent.XMin+(np.arange(array.shape[1])+.5)*raster.meanCellWidth
ys=raster.extent.YMax-(np.arange(array.shape[0])+.5)*raster.meanCellHeight
expected=(xs[None,:]-500000)/10+(ys[:,None]-4000000)/5+100
assert np.max(np.abs(array-expected))<1e-10
plane_errors=[];aoi_errors=[];edge_clamp_errors=[];levels=[];codes={}
for elevation,code,geometry in arcpy.da.SearchCursor(str(gdb/'Contours'),['ELEV_M','HQC','SHAPE@']):
 assert not geometry.isMultipart and geometry.pointCount>=2
 assert elevation%20==0 and code==(1 if elevation%100==0 else 2)
 assert geometry.length>.001
 levels.append(elevation);codes[elevation]=code
 for part in geometry:
  points=[p for p in part if p is not None]
  for a,b in zip(points,points[1:]):
   t0,t1=0.,1.
   for origin,delta,lower,upper in [(a.X,b.X-a.X,500000,501000),(a.Y,b.Y-a.Y,4000000,4001000)]:
    if delta==0:
     if not lower<=origin<=upper:t0,t1=1.,0.;break
    else:
     ends=sorted([(lower-origin)/delta,(upper-origin)/delta]);t0=max(t0,ends[0]);t1=min(t1,ends[1])
   if t0<=t1:
    for t in [t0,t1]:
     x=a.X+t*(b.X-a.X);y=a.Y+t*(b.Y-a.Y)
     aoi_errors.append(abs((x-500000)/10+(y-4000000)/5+100-elevation))
  for p in part:
   if p is not None:
    plane_errors.append(abs((p.X-500000)/10+(p.Y-4000000)/5+100-elevation))
    if 500000<=p.X<=501000 and 4000000<=p.Y<=4001000:aoi_errors.append(plane_errors[-1])
    # Contouring extends to the raster edge with its edge-cell value, whereas
    # the analytic plane is defined at cell centres. Check that boundary
    # convention separately instead of accepting a1m interior elevation error.
    edge_x=min(max(p.X,float(xs.min())),float(xs.max()))
    edge_y=min(max(p.Y,float(ys.min())),float(ys.max()))
    edge_clamp_errors.append(abs((edge_x-500000)/10+(edge_y-4000000)/5+100-elevation))
assert sorted(levels)==list(range(120,381,20))
assert aoi_errors and max(aoi_errors)<.001,(max(aoi_errors,default=None),len(aoi_errors))
assert max(plane_errors)<.001,(max(plane_errors),len(plane_errors))
expected_hydro={
 'main_locked':([(500000,4000500),(500250,4000500),(500750,4000500),(501000,4000500)],0,0),
 'short_branch':([(500250,4000500),(500250,4000550)],2,0),
 'long_branch':([(500750,4000500),(500750,4000800)],2,0),
 'short_isolated':([(500500,4000050),(500500,4000100)],2,1)}
hydro={}
for key,invisible,hierarchy,geometry in arcpy.da.SearchCursor(str(gdb/'Hydrography'),['ControlID','Invisible','Hierarchy','SHAPE@']):
 xy=[(p.X,p.Y) for part in geometry for p in part if p is not None]
 expected_xy,expected_hierarchy,expected_invisible=expected_hydro[key]
 assert xy==expected_xy and hierarchy==expected_hierarchy and invisible==expected_invisible,(key,xy,hierarchy,invisible)
 hydro[key]={'invisible':invisible,'hierarchy':hierarchy,'lengthM':geometry.length}
assert set(hydro)==set(expected_hydro)
project=arcpy.mp.ArcGISProject(str(root/'topographic.aprx'));maps=project.listMaps()
assert len(maps)==1 and maps[0].referenceScale==5000 and maps[0].spatialReference.factoryCode==26909
assert all(not layer.isBroken for layer in maps[0].listLayers())
contours=maps[0].listLayers('Contours')[0];streams=maps[0].listLayers('Hydrography')[0]
assert contours.symbology.renderer.type=='UniqueValueRenderer' and contours.symbology.renderer.fields==['HQC']
assert contours.showLabels and contours.listLabelClasses()[0].expression=='$feature.ELEV_M'
assert streams.definitionQuery.replace(' ','')=='Invisible=0'
layout=project.listLayouts()[0];frame=layout.listElements('MAPFRAME_ELEMENT')[0]
assert layout.pageUnits=='CENTIMETER' and (layout.pageWidth,layout.pageHeight)==(24,23)
assert abs(frame.elementWidth-20)<1e-10 and abs(frame.elementHeight-20)<1e-10
assert frame.camera.scale==5000
extent=frame.camera.getExtent();transform=Transformer.from_crs(26909,4269,always_xy=True);geod=Geod(ellps='GRS80')
centre_y=(extent.YMin+extent.YMax)/2
left=transform.transform(extent.XMin,centre_y);right=transform.transform(extent.XMax,centre_y)
ground_width=geod.inv(*left,*right)[2]
assert abs(ground_width-1000)<1,(ground_width,extent.width)
result={'status':'verified','profile':profile['id'],'schema':schema,'DEMCells':int(array.size),
 'contourLevelsM':sorted(levels),'HQC':codes,'contourVertices':len(plane_errors),'maximumAOIAnalyticElevationErrorM':max(aoi_errors),
 'maximumRasterEdgeClampingErrorM':max(edge_clamp_errors),'maximumUnclampedPlaneDifferenceAtRasterEdgeM':max(plane_errors),
 'hydrography':hydro,'generalization':'Isolated50m line suppressed; hierarchy-zero connected network retained with original geometry',
 'nativeMap':{'referenceScale':maps[0].referenceScale,'cameraScale':frame.camera.scale,'frameWidthCM':frame.elementWidth,'geodesicGroundWidthM':ground_width},
 'scope':'Explicit project production profile, not a claim of national TDS compliance; PDF/PNG are separately rendered and inspected.'}
(out/'verification.json').write_text(json.dumps(result,indent=2),encoding='utf8');RESULT=result;OUTPUTS=[str(out/'verification.json')]
