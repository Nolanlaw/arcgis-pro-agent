"""Independent GIS readback against the analytic demonstration and source tables."""
import json,sys,math
from pathlib import Path
import arcpy
import numpy as np
from netCDF4 import Dataset
run=Path(sys.argv[1]).resolve();atlas_dir=run/(sys.argv[2] if len(sys.argv)>2 else 'atlas');report={}
meta=json.loads((run/'model/model.json').read_text(encoding='utf-8'))
with Dataset(str(run/'model/model.nc')) as nc:
    data={k:np.ma.filled(v[:],np.nan if v.dtype.kind=='f' else 0 if k=='voxel_unit' else -9999) for k,v in nc.variables.items()}
    assert nc.variables['scalar_old'].units=='m' and nc.variables['scalar_young'].units=='1'
    assert 'units' not in nc.variables['stratigraphic_scalar'].ncattrs()
    assert list(nc.variables['voxel_unit'].esri_unique_values)==[1,2,3]
    assert nc.variables['voxel_unit'].esri_unique_labels==['1 lower','2 upper','3 young cover']
    assert nc.variables['stratigraphic_scalar'].dimensions==('z','y','x')
assert np.all(data['geological_unit'][9]==-9999) and np.all(data['voxel_unit'][9]==0)
assert np.all(data['geological_unit'][6:9]==3)
assert np.all(np.isnan(data['scalar_old'][6:])) and np.all(np.isnan(data['scalar_young'][:6]))
heldout=[]
for ix in (2,7):
    x=float(data['x'][ix])-500000;expected=35+.25*x+(10 if x>50 else 0);actual=float(data['scalar_old'][3,4,ix])
    assert abs(actual-expected)<.2,(actual,expected)
    heldout.append({'xyz':[500000+x,7000045,35],'actual':actual,'expected':expected})
assert meta['terrain']['aboveTerrainCells']==100 and meta['terrain']['missingTerrainCells']==0
assert sum(v['volumeM3'] for v in meta['volumes'])==900000 and sum(v['cells'] for v in meta['volumes'])==900
for v in meta['volumes']:assert v['cells']==int((data['geological_unit']==v['unitId']).sum())
report['structuralModel']={'heldout':heldout,'maxAbsErrorM':max(abs(p['actual']-p['expected']) for p in heldout),'volumeM3':900000,'finiteCells':900,'terrainExcludedCells':100,'voxelCodeMapping':meta['voxelDisplay']['codeMapping']}
contacts=json.loads((run/'contacts/contacts.json').read_text(encoding='utf-8'))
assert [(p['hole_id'],p['depth'],p['z'],p['value']) for p in contacts['contacts']]==[('A',40.,45.,50.),('B',65.,20.,50.)]
assert len(contacts['issues'])==2 and all(p['reason']=='transition_not_mapped' for p in contacts['issues'])
geometry=json.loads((run/'geometry/geometry.json').read_text(encoding='utf-8'))
trace=geometry['datasets']['traces'];assert arcpy.Describe(trace).hasZ and arcpy.Describe(trace).hasM
vertices=0
for shape,hole in arcpy.da.SearchCursor(trace,['SHAPE@','hole_id']):
    for part in shape:
        for point in part:
            if point is None:continue
            assert abs(point.X-(500020 if hole=='A' else 500080))<.001 and abs(point.Y-7000050)<.001 and abs(point.Z-(85-point.M))<.001
            vertices+=1
report['drillholeChain']={'holes':2,'checkedTraceVertices':vertices,'contacts':2,'unmappedCoverContactsRetainedAsIssues':2}
meshes=[]
for entry in meta['meshes']:
    target=entry['multipatch'];d=arcpy.Describe(target)
    assert d.shapeType=='MultiPatch' and d.hasZ and d.spatialReference.factoryCode==26909
    arcpy.ddd.IsClosed3D(target);closed=next(arcpy.da.SearchCursor(target,['IsClosed']))[0];assert closed=='Yes',closed
    arcpy.ddd.AddZInformation(target,'VOLUME;SURFACE_AREA');volume,area=next(arcpy.da.SearchCursor(target,['Volume','SArea']))
    assert abs(volume-entry['meshVolumeM3'])<1 and abs(area-entry['surfaceAreaM2'])<1,(volume,area,entry)
    meshes.append({'unitId':entry['unitId'],'closed':True,'arcgisVolumeM3':volume,'meshVolumeM3':entry['meshVolumeM3'],'surfaceAreaM2':area})
report['multipatches']=meshes
atlas=json.loads((atlas_dir/'delivery_manifest.json').read_text(encoding='utf-8'));assert len(atlas['pages'])==2
assert atlas['scene']['minimum']==[500000,7000000,0] and atlas['scene']['maximum']==[500100,7000100,100]
pages=[]
for page in atlas['pages']:
    section=page['section'];assert section['count']==90 and section['missingCells']==10
    count=0
    for (station,z),unit,scalar,series,unit_label in arcpy.da.SearchCursor(section['dataset'],['SHAPE@XY','unit_id','scalar','series_name','scalar_unit']):
        assert 0<station<100 and 0<z<90
        if z>=60:assert unit==3 and series=='young' and unit_label=='1' and abs(scalar-z/100)<.01
        else:assert series=='old' and unit_label=='m'
        count+=1
    pages.append({'id':page['id'],'cells':count,'mixedScalarUnitsPreserved':True})
project=arcpy.mp.ArcGISProject(atlas['project']);assert not project.listBrokenDataSources()
assert len(project.listMaps('Generated geology 3D'))==1
for page in atlas['pages']:
    frame=project.listLayouts(page['layout'])[0].listElements('MAPFRAME_ELEMENT','Evidence map')[0]
    assert frame.map.name==page['map']
report['atlas']={'pages':pages,'projectReopenedWithoutBrokenLinks':True,'scene':atlas['scene']}
(run/('independent-readback-'+atlas_dir.name+'.json')).write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps(report,ensure_ascii=False))
