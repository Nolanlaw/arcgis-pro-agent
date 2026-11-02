"""Exchange declared mine horizons through PyVista/VTK and native OBJ multipatches."""
from pathlib import Path
import json
import hashlib
import numpy as np
import pyvista as pv

root=Path(TASK['inputRoot']);out=Path(TASK['outputPath']);out.mkdir(parents=True,exist_ok=False)
model=json.loads((root/'model.json').read_text(encoding='utf8'))
spec=json.loads((root/'spec.json').read_text(encoding='utf8'))
fields=np.load(root/'fields.npz');version=spec['versions'][-1]['name']
sr=arcpy.SpatialReference(27700,5701);arcpy.CheckOutExtension('3D')
gdb=out/'exchange.gdb';arcpy.management.CreateFileGDB(str(out),gdb.name)
anchors=str(gdb/'ModelAnchors');arcpy.management.CreateFeatureclass(str(gdb),'ModelAnchors','POINT',has_z='ENABLED',spatial_reference=sr)
arcpy.management.AddField(anchors,'FileName','TEXT',field_length=255)
records=[]
for unit_id,horizon in enumerate(spec['horizons'],1):
    values=fields[version+'_'+horizon]
    rows,cols=values.shape;step=spec['gridStepM'];x0,y0,x1,y1=spec['bounds']
    x=x0+(np.arange(cols)+.5)*step;y=y1-(np.arange(rows)+.5)*step
    xx,yy=np.meshgrid(x,y)
    grid=pv.StructuredGrid(xx,yy,values)
    grid.point_data['horizon_id']=np.full(grid.n_points,unit_id,dtype=np.int32)
    grid.field_data['horizon_name']=np.asarray([horizon])
    grid.field_data['model_version']=np.asarray([version])
    grid.field_data['horizontal_epsg']=np.asarray([27700],dtype=np.int32)
    grid.field_data['vertical_epsg']=np.asarray([5701],dtype=np.int32)
    vts=out/(horizon+'.vts');grid.save(vts)
    restored=pv.read(vts)
    assert np.array_equal(restored.points,grid.points)
    assert np.array_equal(restored.point_data['horizon_id'],grid.point_data['horizon_id'])
    surface=restored.extract_surface(algorithm='dataset_surface').triangulate()
    bounds=np.asarray(surface.bounds).reshape(3,2)
    origin=bounds.mean(axis=1)
    surface.points=surface.points-origin
    obj=out/(horizon+'.obj');surface.save(obj)
    with arcpy.da.InsertCursor(anchors,['SHAPE@XYZ','FileName']) as cursor:cursor.insertRow((origin.tolist(),obj.name))
    layer=arcpy.management.MakeFeatureLayer(anchors,'anchor_'+str(unit_id),"FileName='"+obj.name+"'").getOutput(0)
    target=str(gdb/('Horizon_'+str(unit_id)))
    arcpy.ddd.Import3DFiles(str(obj),target,'ONE_FILE_ONE_FEATURE',sr,'Z_IS_UP','OBJ',layer,'FileName')
    assert int(arcpy.management.GetCount(target)[0])==1
    for name,kind in [('HorizonID','LONG'),('HorizonName','TEXT'),('ModelVersion','TEXT')]:arcpy.management.AddField(target,name,kind)
    name=str(restored.field_data['horizon_name'][0]);restored_version=str(restored.field_data['model_version'][0])
    with arcpy.da.UpdateCursor(target,['HorizonID','HorizonName','ModelVersion']) as cursor:
        for row in cursor:cursor.updateRow((unit_id,name,restored_version))
    records.append({'id':unit_id,'horizon':name,'version':restored_version,'vts':vts.name,'obj':obj.name,
                    'nativeClass':target,'localOriginXYZ':origin.tolist(),'points':restored.n_points,'triangles':surface.n_cells,
                    'vtsSHA256':hashlib.sha256(vts.read_bytes()).hexdigest(),'objSHA256':hashlib.sha256(obj.read_bytes()).hexdigest(),
                    'coordinateConvention':'VTK world XYZ in metres; OBJ local XYZ at the bounding-box centre, native placement uses the matching Z anchor point.'})
    (out/'mesh-attributes.json').write_text(json.dumps(records,indent=2),encoding='utf8')
project=arcpy.mp.ArcGISProject(str(root/'mine.aprx'))
scene=next(m for m in project.listMaps() if m.mapType=='SCENE')
for item in records:
    layer=scene.addDataFromPath(item['nativeClass']);cim=layer.getDefinition('V3');cim.layerElevation=None;cim.featureElevationExpression='Shape.Z';layer.setDefinition(cim)
project.saveACopy(str(out/'exchange.aprx'))
result={'status':'created','modelVersion':version,'horizontalEPSG':27700,'verticalEPSG':5701,
        'sourceFieldsSHA256':hashlib.sha256((root/'fields.npz').read_bytes()).hexdigest(),
        'pyvista':pv.__version__,'vtk':str(pv.vtk_version_info),'surfaces':records,
        'attributeConvention':'VTK retains named fields. OBJ stores geometry; hash-bound JSON sidecar restores its declared horizon/version fields in the native multipatch.',
        'scope':'Two open interpreted horizon surfaces. Neither a closed solid volume nor a new reserve estimate.'}
(out/'manifest.json').write_text(json.dumps(result,indent=2),encoding='utf8');RESULT=result;OUTPUTS=[str(out/'manifest.json'),str(out/'exchange.aprx'),str(gdb)]
