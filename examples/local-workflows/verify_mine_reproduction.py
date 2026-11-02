"""Read independent-root native data and VTK/OBJ roundtrip against frozen results."""
from pathlib import Path
import json
import hashlib
import numpy as np
import pyvista as pv
from scipy.spatial import cKDTree

root=Path(TASK['packageRoot']).resolve();mine=Path(TASK['inputRoot']);old=Path(TASK['baselineRoot'])
exchange=Path(TASK['exchangeRoot']);out=Path(TASK['outputPath']);out.mkdir(parents=True,exist_ok=False)
rebuilt=json.loads((mine/'model.json').read_text(encoding='utf8'))
baseline=json.loads((old/'model.json').read_text(encoding='utf8'))
spec=json.loads((mine/'spec.json').read_text(encoding='utf8'))
assert json.loads((old/'spec.json').read_text(encoding='utf8'))==spec
arrays=np.load(mine/'fields.npz');prior=np.load(old/'fields.npz')
assert set(arrays.files)==set(prior.files) and len(arrays.files)==6
array_errors={}
for key in arrays.files:
    assert arrays[key].shape==prior[key].shape==(44,28)
    array_errors[key]=float(np.max(abs(arrays[key]-prior[key])))
    assert array_errors[key]<1e-8
for name in ['observations','trajectories','versions','spatialHoldouts','conditionalSensitivity','coordinateContract']:
    assert rebuilt[name]==baseline[name],name
assert {Path(p).name:h for p,h in rebuilt['sourceHashes'].items()}=={Path(p).name:h for p,h in baseline['sourceHashes'].items()}
assert all(Path(p).resolve().is_relative_to(root) for p in rebuilt['sourceHashes'])
native_counts={}
for name,count,attributes in [('ObservedContacts',12,['HoleID','SiteID','Horizon','MeasuredDepth','VerticalDepth','SpatialHoldout']),
                              ('LoggedTrajectories',6,['HoleID','StationCount','InitialExtrapM']),
                              ('ModelSections',6,['Version','Horizon'])]:
    fresh=str(mine/'mine.gdb'/name);original=str(old/'mine.gdb'/name)
    rows=[(tuple(values[:-1]),bytes(values[-1])) for values in arcpy.da.SearchCursor(fresh,attributes+['SHAPE@WKB'])]
    expected=[(tuple(values[:-1]),bytes(values[-1])) for values in arcpy.da.SearchCursor(original,attributes+['SHAPE@WKB'])]
    assert len(rows)==count and rows==expected,name
    sr=arcpy.Describe(fresh).spatialReference;assert sr.factoryCode==27700 and sr.VCS.factoryCode==5701
    native_counts[name]=len(rows)
project=arcpy.mp.ArcGISProject(str(mine/'mine.aprx'))
assert len(project.listMaps())==2
for m in project.listMaps():
    for layer in m.listLayers():
        assert not layer.isBroken
        if layer.supports('DATASOURCE'):assert Path(layer.dataSource).resolve().is_relative_to(root),layer.dataSource

manifest=json.loads((exchange/'manifest.json').read_text(encoding='utf8'))
version=spec['versions'][-1]['name'];assert manifest['modelVersion']==version
surface_results=[]
for entry in manifest['surfaces']:
    assert hashlib.sha256((exchange/entry['vts']).read_bytes()).hexdigest()==entry['vtsSHA256']
    assert hashlib.sha256((exchange/entry['obj']).read_bytes()).hexdigest()==entry['objSHA256']
    mesh=pv.read(exchange/entry['vts']);elevation=arrays[version+'_'+entry['horizon']]
    rows,cols=elevation.shape;step=spec['gridStepM'];x0,y0,x1,y1=spec['bounds']
    expected=np.array([[x0+(col+.5)*step,y1-(row+.5)*step,elevation[row,col]]
                       for row in range(rows) for col in range(cols)])
    assert mesh.n_points==1232 and np.max(cKDTree(expected).query(mesh.points)[0])<1e-9
    assert set(mesh.point_data['horizon_id'].tolist())=={entry['id']}
    assert str(mesh.field_data['model_version'][0])==version
    assert str(mesh.field_data['horizon_name'][0])==entry['horizon']
    assert int(mesh.field_data['horizontal_epsg'][0])==27700 and int(mesh.field_data['vertical_epsg'][0])==5701
    target=entry['nativeClass'];desc=arcpy.Describe(target)
    assert desc.shapeType=='MultiPatch' and desc.hasZ
    assert desc.spatialReference.factoryCode==27700 and desc.spatialReference.VCS.factoryCode==5701
    values=list(arcpy.da.SearchCursor(target,['HorizonID','HorizonName','ModelVersion','SHAPE@']))
    assert len(values)==1 and values[0][:3]==(entry['id'],entry['horizon'],version)
    points=np.array([[p.X,p.Y,p.Z] for part in values[0][3] for p in part if p is not None])
    forward=float(np.max(cKDTree(expected).query(points)[0]))
    backward=float(np.max(cKDTree(points).query(expected)[0]))
    assert max(forward,backward)<.0002,(entry['horizon'],forward,backward,points.min(axis=0),points.max(axis=0))
    surface_results.append({'horizon':entry['horizon'],'id':entry['id'],'version':version,
                            'vtkPoints':mesh.n_points,'nativePoints':len(points),
                            'maxNativeToSourceErrorM':forward,'maxSourceToNativeErrorM':backward})
assert len(surface_results)==2
scene_project=arcpy.mp.ArcGISProject(str(exchange/'exchange.aprx'))
assert all(not l.isBroken for m in scene_project.listMaps() for l in m.listLayers())
result={'status':'verified','independentRoot':str(root),'nativeCounts':native_counts,
        'modelVersions':list(rebuilt['versions']),'surfaceArrayMaximumDifferences':array_errors,
        'observationsTrajectoriesVersionsHoldoutsSensitivity':'Exact equality against independently verified earlier baseline',
        'nativeAttributesAndWKB':'Exact equality for contacts, trajectories and model sections',
        'vtkObjNativeRoundtrip':surface_results,'horizontalEPSG':27700,'verticalEPSG':5701,
        'scope':'Reconstruction on this machine in a separately bundled, auto-detected directory; this does not claim a second machine or different Pro version. Open horizon surfaces exchanged, not a solid volume.'}
(out/'verification.json').write_text(json.dumps(result,indent=2),encoding='utf8');RESULT=result;OUTPUTS=[str(out/'verification.json')]
