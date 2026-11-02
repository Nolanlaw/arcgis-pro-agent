"""Record-driven file-geodatabase fabric with independently declared COGO controls.

The rectangle geometry is 100 by 50 m. The first observed distance is 100.02 m,
so the independently computed east-west closure is +0.02 m. Dimensions are
observations, not values calculated by the native adjustment result.
"""
from pathlib import Path
import json,math
out=Path(TASK['outputPath']).resolve();out.mkdir(parents=True,exist_ok=False)
db=str(out/'parcel.gdb');arcpy.management.CreateFileGDB(str(out),'parcel.gdb')
sr=arcpy.SpatialReference(26909);arcpy.management.CreateFeatureDataset(db,'Survey',sr)
fd=Path(db)/'Survey';fabric=str(fd/'ControlFabric')
arcpy.parcel.CreateParcelFabric(str(fd),'ControlFabric');parcel_type=arcpy.parcel.AddParcelType(fabric,'Lots')
type_outputs=[str(parcel_type.getOutput(i)) for i in range(1,parcel_type.outputCount)]
lines=next(p for p in type_outputs if arcpy.Describe(p).shapeType=='Polyline')
arcpy.management.AddFields(lines,[['SourceRecord','TEXT','',80],['ControlKey','TEXT','',20]])
vertices=[(500000,4000000),(500100,4000000),(500100,4000050),(500000,4000050),(500000,4000000)]
directions=[90.,0.,270.,180.];distances=[100.02,50.,100.,50.]
editor=arcpy.da.Editor(db);editor.startEditing(False,False);editor.startOperation()
try:
 with arcpy.da.InsertCursor(lines,['SHAPE@','Direction','Distance','SourceRecord','ControlKey']) as c:
  for i,(a,b) in enumerate(zip(vertices,vertices[1:])):
   c.insertRow([arcpy.Polyline(arcpy.Array([arcpy.Point(*a),arcpy.Point(*b)]),sr),directions[i],distances[i],'Original survey','L'+str(i+1)])
 editor.stopOperation();editor.stopEditing(True)
except Exception:editor.abortOperation();editor.stopEditing(False);raise
arcpy.parcel.CreateParcelRecords(lines,'SourceRecord',record_name_method='FIELD')
arcpy.parcel.CreateParcelSeeds(fabric,'Original survey');arcpy.parcel.BuildParcelFabric(fabric,record_name='Original survey')
adjust=arcpy.parcel.AnalyzeParcelsByLeastSquaresAdjustment(fabric,'CONSISTENCY_CHECK','0.001 Meters')
layers={}
for path,dirs,names in arcpy.da.Walk(db,datatype='FeatureClass'):
 for name in names:
  fc=str(Path(path)/name);layers[name]={'path':fc,'count':int(arcpy.management.GetCount(fc)[0]),'fields':[{'name':f.name,'type':f.type} for f in arcpy.ListFields(fc)]}
project=arcpy.mp.ArcGISProject(TASK['templatePath']);project.homeFolder=str(out)
for m in list(project.listMaps()):project.deleteItem(m)
m=project.createMap('Parcel acceptance','MAP');m.addDataFromPath(fabric);m.defaultCamera.setExtent(arcpy.Extent(499975,3999975,500125,4000075))
project.saveACopy(str(out/'parcel.aprx'))
closure={'east':sum(d*math.sin(math.radians(a)) for d,a in zip(distances,directions)),'north':sum(d*math.cos(math.radians(a)) for d,a in zip(distances,directions))}
(out/'manifest.json').write_text(json.dumps({'fabric':fabric,'crs':26909,'unit':'metre','controlGeometry':vertices,'observedDirections':directions,'observedDistances':distances,'independentClosure':closure,'nativeAdjustmentMessages':adjust.getMessages(),'layers':layers,'project':str(out/'parcel.aprx'),'sourceScope':'New synthetic observations and new file geodatabase; no original parcel data'},indent=2),encoding='utf8')
RESULT={'status':'created','fabric':fabric,'independentClosure':closure,'counts':{n:d['count'] for n,d in layers.items()},'messages':adjust.getMessages()};OUTPUTS=[str(out)]
