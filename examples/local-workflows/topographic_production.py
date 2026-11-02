"""Native topographic contour and hydrography production under an explicit profile."""
from pathlib import Path
import json, datetime
import numpy as np

out=Path(TASK['outputPath']);out.mkdir(parents=True,exist_ok=False)
arcpy.env.parallelProcessingFactor='0'
stages=[]
def stage(name):
 stages.append({'stage':name,'time':datetime.datetime.now(datetime.timezone.utc).isoformat(),'messages':arcpy.GetMessages()})
 (out/'stages.json').write_text(json.dumps(stages,indent=2),encoding='utf8')
stage('initializing')
gdb=out/'topographic.gdb';arcpy.management.CreateFileGDB(str(out),gdb.name)
sr=arcpy.SpatialReference(26909);arcpy.CheckOutExtension('Foundation')
profile={'id':'topographic-control-v1','scale':5000,'horizontalEPSG':26909,'xyUnits':'m','zUnits':'m',
 'schema':{'Contours':{'ELEV_M':'DOUBLE','HQC':'SHORT'},'Hydrography':{'Invisible':'SHORT','Hierarchy':'SHORT','ControlID':'TEXT'}},
 'contourIntervalM':20,'indexIntervalM':100,'HQC':{'index':1,'intermediate':2,'depression':5,'depressionIntermediate':6},
 'smoothingM':0,'contourMinimumLengthM':.001,'finalContourExtent':'ProductionArea','hydroMinimumLengthM':100,'hydroMinimumSpacingM':1,'hierarchyZeroLocked':True,
 'source':'Installed ArcGIS Pro3.7 Topographic Mapping tool contract and its documented HQC defaults; explicit synthetic project production profile, not national-schema certification.',
 'analyticDEM':'Z=100+0.1*(E-500000)+0.2*(N-4000000); 10m cell centres; broader1200m raster supports the1000m AOI buffer.'}
(out/'production-profile.json').write_text(json.dumps(profile,indent=2),encoding='utf8')
x=499900+(np.arange(120)+.5)*10;y=4001100-(np.arange(120)+.5)*10
values=100+.1*(x[None,:]-500000)+.2*(y[:,None]-4000000)
dem=out/'control-dem.tif';r=arcpy.NumPyArrayToRaster(values.astype('float64'),arcpy.Point(499900,3999900),10,10);r.save(str(dem));arcpy.management.DefineProjection(str(dem),sr)
aoi=str(gdb/'ProductionArea');arcpy.management.CreateFeatureclass(str(gdb),'ProductionArea','POLYGON',spatial_reference=sr)
with arcpy.da.InsertCursor(aoi,['SHAPE@']) as cursor:
 cursor.insertRow((arcpy.Polygon(arcpy.Array([arcpy.Point(500000,4000000),arcpy.Point(500000,4001000),arcpy.Point(501000,4001000),arcpy.Point(501000,4000000),arcpy.Point(500000,4000000)]),sr),))
area=arcpy.management.MakeFeatureLayer(aoi,'one_production_area').getOutput(0);arcpy.management.SelectLayerByAttribute(area,'NEW_SELECTION','OBJECTID=1')
contours=str(gdb/'BufferedContours');arcpy.management.CreateFeatureclass(str(gdb),'BufferedContours','POLYLINE',spatial_reference=sr)
arcpy.management.AddField(contours,'ELEV_M','DOUBLE');arcpy.management.AddField(contours,'HQC','SHORT')
stage('generate-topographic-contours-start')
arcpy.topographic.GenerateTopographicContours(str(dem),area,contours,'ELEV_M',scale='1:5,000',resample_raster='NO_RESAMPLE_RASTER',
 contour_interval=20,base_contour=0,z_factor=1,zero_contour='NO_ZERO_CONTOUR',code_field='HQC',index_interval=100,index_code='1',intermediate_code='2',
 depression_code='5',depression_intermediate_code='6',raster_smooth_tolerance=0,minimum_length='0.001 Meters',contour_smooth_tolerance='0 Meters',supplemental_contours='NONE')
stage('generate-topographic-contours-complete')
buffered_contours=contours;contours=str(gdb/'Contours')
arcpy.analysis.Clip(buffered_contours,aoi,contours)
stage('production-AOI-clip-complete')
hydro=str(gdb/'Hydrography');arcpy.management.CreateFeatureclass(str(gdb),'Hydrography','POLYLINE',spatial_reference=sr)
for name,kind in [('ControlID','TEXT'),('Invisible','SHORT'),('Hierarchy','SHORT')]:arcpy.management.AddField(hydro,name,kind)
lines=[('main_locked',[(500000,4000500),(500250,4000500),(500750,4000500),(501000,4000500)],0),
       ('short_branch',[(500250,4000500),(500250,4000550)],2),('long_branch',[(500750,4000500),(500750,4000800)],2),
       ('short_isolated',[(500500,4000050),(500500,4000100)],2)]
with arcpy.da.InsertCursor(hydro,['SHAPE@','ControlID','Invisible','Hierarchy']) as cursor:
 for key,xy,hierarchy in lines:cursor.insertRow((arcpy.Polyline(arcpy.Array([arcpy.Point(*p) for p in xy]),sr),key,0,hierarchy))
stage('thin-hydrology-start')
arcpy.topographic.ThinHydrologyLines(hydro,'Invisible','100 Meters','1 Meters','Hierarchy',unsplit_lines='UNSPLIT_LINES',use_angles='USE_ANGLES')
stage('thin-hydrology-complete')
project=arcpy.mp.ArcGISProject(TASK['templatePath'])
for m in project.listMaps():project.deleteItem(m)
for layout in project.listLayouts():project.deleteItem(layout)
project.homeFolder=str(out);project.defaultGeodatabase=str(gdb)
project.updateFolderConnections([{'connectionString':str(out),'alias':'Topographic production','isHomeFolder':True}])
m=project.createMap('Topographic production','MAP');m.spatialReference=sr;m.referenceScale=5000
for layer in list(m.listLayers()):m.removeLayer(layer)
layer=m.addDataFromPath(contours);sym=layer.symbology;sym.updateRenderer('UniqueValueRenderer');sym.renderer.fields=['HQC']
for group in sym.renderer.groups:
 for item in group.items:
  code=int(item.values[0][0]);item.label='Index100m' if code==1 else 'Intermediate20m';item.symbol.color={'RGB':[90,60,35,100]};item.symbol.size=1.2 if code==1 else .45
layer.symbology=sym;layer.showLabels=True
labels=layer.listLabelClasses()[0];labels.expression='$feature.ELEV_M';labels.expressionEngine='Arcade'
stream=m.addDataFromPath(hydro);stream.definitionQuery='Invisible=0'
sym=stream.symbology;sym.renderer.symbol.color={'RGB':[0,114,178,100]};sym.renderer.symbol.size=1.1;stream.symbology=sym
layout=project.createLayout(24,23,'CENTIMETER','Topographic control sheet')
frame=layout.createMapFrame(arcpy.Polygon(arcpy.Array([arcpy.Point(1,1),arcpy.Point(21,1),arcpy.Point(21,21),arcpy.Point(1,21),arcpy.Point(1,1)])),m,'Production frame')
frame.camera.setExtent(arcpy.Extent(500000,4000000,501000,4001000));frame.camera.scale=5000
project.createTextElement(layout,arcpy.Point(1,22),'POINT','TOPOGRAPHIC CONTROL  |  1:5000',12,'Arial','Regular')
project.createTextElement(layout,arcpy.Point(1,.4),'POINT','20m contours / 100m index | HQC native codes | synthetic metric controls',8,'Arial','Regular')
layout.exportToPDF(str(out/'topographic.pdf'),resolution=150);layout.exportToPNG(str(out/'topographic.png'),resolution=100)
stage('layout-export-complete')
aprx=out/'topographic.aprx';project.saveACopy(str(aprx))
result={'status':'created','project':str(aprx),'profile':profile,'contourCount':int(arcpy.management.GetCount(contours).getOutput(0)),
 'contourClasses':sorted(set(tuple(r) for r in arcpy.da.SearchCursor(contours,['ELEV_M','HQC']))),
 'hydroVisibility':[list(r) for r in arcpy.da.SearchCursor(hydro,['ControlID','Invisible','Hierarchy','SHAPE@LENGTH'])]}
(out/'manifest.json').write_text(json.dumps(result,indent=2),encoding='utf8');RESULT=result;OUTPUTS=[str(aprx),str(gdb),str(out/'topographic.pdf')]
