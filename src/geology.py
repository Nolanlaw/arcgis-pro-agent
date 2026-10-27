"""Bounded implicit geology using explicit observations and structural chronology."""
import json
import math
from pathlib import Path
import sys


def _finite(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def validate_spec(spec):
    if not isinstance(spec.get('wkid'), int) or spec['wkid'] <= 0 or spec.get('units') != 'm' or not isinstance(spec.get('verticalDatum'),str) or not spec['verticalDatum'].strip() or not isinstance(spec.get('scalarUnit'),str) or not spec['scalarUnit'].strip():
        raise ValueError('Explicit projected metre WKID, scalar units and vertical datum or UNKNOWN are required')
    bounds = spec.get('bounds', [])
    if len(bounds) != 2 or any(len(v) != 3 or not all(_finite(x) for x in v) for v in bounds) or any(a >= b for a,b in zip(*bounds)):
        raise ValueError('A finite, increasing 3D model domain is required')
    grid = spec.get('grid', [])
    if len(grid) != 3 or any(not isinstance(n,int) or isinstance(n,bool) or n < 2 or n > 200 for n in grid) or math.prod(grid) > 2000000:
        raise ValueError('Grid must have 2..200 cells per axis and at most 2 million cells')
    contacts = spec.get('contacts', [])
    if len(contacts) < 4 or len({p.get('value') for p in contacts}) < 2:
        raise ValueError('At least four explicit contacts and two scalar values are required')
    for p in contacts:
        if any(not _finite(p.get(k)) for k in ('x','y','z','value')) or any(not bounds[0][i] <= p[k] <= bounds[1][i] for i,k in enumerate(('x','y','z'))):
            raise ValueError('Contacts require finite coordinates and values inside the domain')
    for p in spec.get('orientations', []):
        if any(not _finite(p.get(k)) for k in ('x','y','z','nx','ny','nz')) or any(not bounds[0][i] <= p[k] <= bounds[1][i] for i,k in enumerate(('x','y','z'))) or sum(p[k]**2 for k in ('nx','ny','nz')) < 1e-20:
            raise ValueError('Orientations require finite in-domain coordinates and nonzero normals')
    classes = spec.get('classes', [])
    if not classes:
        raise ValueError('Explicit scalar intervals are required for geological classes')
    ids = set()
    last = None
    for c in sorted(classes, key=lambda c:c.get('min', float('inf'))):
        if not isinstance(c.get('id'), int) or isinstance(c.get('id'),bool) or not 1 <= c['id'] <= 32767 or c['id'] in ids or not isinstance(c.get('name'),str) or not c['name'].strip() or not _finite(c.get('min')) or not _finite(c.get('max')) or c['min'] >= c['max'] or (last is not None and c['min'] < last):
            raise ValueError('Classes require unique IDs and non-overlapping finite half-open intervals')
        ids.add(c['id']); last = c['max']
    nelements = spec.get('nelements', 5000)
    if not isinstance(nelements, int) or isinstance(nelements,bool) or not 1000 <= nelements <= 100000:
        raise ValueError('nelements must be an integer between 1000 and 100000')


def classify_values(values, classes):
    return [next((c['id'] for c in classes if _finite(float(v)) and c['min'] <= v < c['max']), -9999) for v in values]


def merge_contact_document(spec, document):
    metadata=document.get('coordinateMetadata',{})
    if metadata.get('wkid')!=spec.get('wkid') or metadata.get('units')!=spec.get('units') or metadata.get('vertical_datum')!=spec.get('verticalDatum'):
        raise ValueError('Contact CRS, units or vertical datum differs from the model')
    if not isinstance(document.get('contacts'),list):
        raise ValueError('Contact document is missing its contact list')
    if 'series' in spec:
        target=spec.get('contactSeries')
        if target not in [s['name'] for s in spec['series']]:raise ValueError('contactsPath requires an explicit known contactSeries in a structural model')
        return {**spec,'series':[{**s,'contacts':[*s.get('contacts',[]),*document['contacts']]} if s['name']==target else s for s in spec['series']]}
    return {**spec,'contacts':[*spec.get('contacts',[]),*document['contacts']]}


def build_model(arcpy, root, request):
    from drillholes import sha, write_json
    from drillhole_reuse.intake import resolve_safe_path

    root = Path(root).resolve()
    source = resolve_safe_path(root, request['modelPath'])
    spec = json.loads(source.read_text(encoding='utf-8'))
    contacts_path = resolve_safe_path(root,request['contactsPath']) if request.get('contactsPath') else None
    contact_document = json.loads(contacts_path.read_text(encoding='utf-8')) if contacts_path else None
    if contact_document is not None:
        spec = merge_contact_document(spec,contact_document)
    from structural_model import validate_structural_spec, solve_structural_model, evaluate_structural, check_validation_points
    legacy='series' not in spec
    if legacy:
        validate_spec(spec)
        structural={**spec,'series':[{**spec,'name':'strata','faults':[]}],'faults':[]}
    else:
        validate_structural_spec(spec)
        structural=spec
    if 'meshes' in spec and not isinstance(spec['meshes'],bool):raise ValueError('meshes must be a boolean')
    sr = arcpy.SpatialReference(spec['wkid'])
    if sr.type != 'Projected' or abs(sr.metersPerUnit - 1) > 1e-10:
        raise ValueError('Model WKID must describe a projected metre CRS')
    sys.path.insert(0, str(root / 'python_libs'))
    import numpy as np
    from netCDF4 import Dataset
    from model_products import terrain_mask, voxel_volumes, export_meshes, voxel_display_codes
    model,features,faults=solve_structural_model(structural)
    heldout=check_validation_points(structural,features)
    axes = [np.linspace(a + (b-a)/(2*n), b - (b-a)/(2*n), n) for a,b,n in zip(*spec['bounds'],spec['grid'])]
    z,y,x = np.meshgrid(axes[2], axes[1], axes[0], indexing='ij')
    xyz = np.column_stack((x.ravel(), y.ravel(), z.ravel()))
    evaluated=evaluate_structural(structural,features,xyz)
    scalar=evaluated['activeScalar'];owner=evaluated['seriesIndex']
    if len(scalar) != len(xyz) or not np.isfinite(scalar).any():
        raise ValueError('Model returned no finite values within the requested domain')
    terrain=None
    if spec.get('terrain'):
        keep,terrain=terrain_mask(arcpy,root,spec,xyz)
        scalar[~keep]=np.nan;evaluated['unitIds'][~keep]=-9999;owner[~keep]=-9999
        for values in evaluated['fields'].values():values[~keep]=np.nan
    codes=evaluated['unitIds'].reshape(z.shape)
    classes=[{**c,**({} if legacy else {'series':s['name']})} for s in structural['series'] for c in s['classes']]
    scalar_units={s['scalarUnit'] for s in structural['series']}
    display_codes,display_mapping=voxel_display_codes(codes,classes)
    output = resolve_safe_path(root, request['outputPath'], must_exist=False)
    output.mkdir(parents=True, exist_ok=False)
    nc = output / 'model.nc'
    with Dataset(str(nc), 'w', format='NETCDF4') as ds:
        ds.Conventions = 'CF-1.8'
        ds.title = 'Implicit geological model from explicit observations and chronology'
        ds.vertical_datum=spec['verticalDatum'];ds.wkid=spec['wkid']
        ds.esri_pe_string=sr.exportToString()
        for name, values, axis, standard in (('x',axes[0],'X','projection_x_coordinate'),('y',axes[1],'Y','projection_y_coordinate'),('z',axes[2],'Z','height')):
            ds.createDimension(name,len(values))
            var=ds.createVariable(name,'f8',(name,)); var[:] = values; var.units='m'; var.axis=axis; var.standard_name=standard
            if name == 'z': var.positive='up'
        field=ds.createVariable('stratigraphic_scalar','f4',('z','y','x'),fill_value=-9999.0)
        field.long_name='Scalar of the active geological series';field.ancillary_variables='series_index'
        if len(scalar_units)==1:field.units=next(iter(scalar_units))
        else:field.comment='Mixed scalar units: consult series_index and the per-series scalar variables; do not compare scalars across series.'
        field[:]=np.ma.masked_invalid(scalar.reshape(z.shape))
        series_index=ds.createVariable('series_index','i2',('z','y','x'),fill_value=-9999)
        series_index[:]=np.ma.masked_equal(owner.reshape(z.shape),-9999)
        series_index.long_name='Oldest-first geological series index'
        for s in structural['series']:
            variable=ds.createVariable('scalar_'+s['name'],'f4',('z','y','x'),fill_value=-9999.)
            variable.units=s['scalarUnit'];variable.long_name='Scalar of '+s['name']
            variable[:]=np.ma.masked_invalid(evaluated['fields'][s['name']].reshape(z.shape))
        category=ds.createVariable('geological_unit','i2',('z','y','x'),fill_value=-9999)
        category.long_name='User-defined stratigraphic unit'; category[:] = np.ma.masked_equal(codes,-9999)
        category.flag_values=np.asarray([c['id'] for c in classes],dtype=np.int16)
        category.flag_meanings=' '.join('unit_'+str(c['id']) for c in classes)
        display=ds.createVariable('voxel_unit','u1',('z','y','x'),fill_value=0)
        display[:]=np.ma.masked_equal(display_codes,0);display.long_name='Geological units: display code mapped to original IDs'
        display.esri_unique_values=np.asarray([m['code'] for m in display_mapping],dtype=np.int32)
        display.setncattr('esri_unique_labels',[m['label'] for m in display_mapping])
    (output / 'model.prj').write_text(sr.exportToString(), encoding='utf-8')
    result_layer=arcpy.md.MakeMultidimensionalVoxelLayer(str(nc),'geology_voxel',variables=[[True,'voxel_unit','DISCRETE']],voxel_position='CENTER',exaggeration_mode='FROM_VOXEL_DATASET_ORIGIN',exaggeration=1,offset=0,optimize_performance='NOT_OPTIMIZED')
    layer_path=output / 'geology_voxel.lyrx'
    arcpy.management.SaveToLayerFile(result_layer.getOutput(0), str(layer_path), 'RELATIVE')
    meshes,mesh_outputs=export_meshes(arcpy,output,codes,spec,classes,sr) if spec.get('meshes') else ([],[])
    fit=[]
    for s in structural['series']:
        observed=np.array([[p['x'],p['y'],p['z']] for p in s['contacts']]);expected=np.array([p['value'] for p in s['contacts']])
        predicted=features[s['name']].evaluate_value(observed-np.asarray(spec['bounds'][0]));valid=np.isfinite(predicted);residual=predicted[valid]-expected[valid]
        fit.append({'series':s['name'],'evaluatedContacts':int(valid.sum()),'maskedContacts':int((~valid).sum()),'rmse':float(np.sqrt(np.mean(residual**2))) if valid.any() else None,'maxAbsError':float(np.max(np.abs(residual))) if valid.any() else None,'scalarUnit':s['scalarUnit']})
    volumes=voxel_volumes(codes,spec['bounds'],[c['id'] for c in classes])
    write_json(output/'volumes.json',{'method':'classified voxel count times cell volume','units':'m3','unitsByClass':volumes,'unclassifiedCells':int((codes==-9999).sum()),'limits':['Voxel approximation at the declared resolution; no density, grade or resource estimate is inferred.']})
    meta={'method':'LoopStructural implicit structural chronology','source':str(source),'sourceSha256':sha(source),'wkid':spec['wkid'],
          'units':'m','scalarUnit':next(iter(scalar_units)) if len(scalar_units)==1 else None,'verticalDatum':spec['verticalDatum'],'bounds':spec['bounds'],'gridXYZ':spec['grid'],'classes':classes,
          'series':[{'index':i,'name':s['name'],'scalarUnit':s['scalarUnit'],'faults':s['faults'],'unconformity':s.get('unconformity'),'interpolation':s.get('interpolation',{})} for i,s in enumerate(structural['series'])],
          'faults':spec.get('faults',[]),'fit':fit,'terrain':terrain,'volumes':volumes,'meshes':meshes,
          'withheldValidation':heldout,'solverReports':model.agent_solver_reports,'voxelDisplay':{'variable':'voxel_unit','type':'DISCRETE','position':'CENTER','exaggeration':1,'offset':0,'codeMapping':display_mapping},
          'solverCoordinateTransform':{'translationOriginXYZ':model.agent_world_origin,'rotation':'identity','scale':1,'outputCoordinates':'original projected world metres'},
          'orientationCount':sum(len(s.get('orientations',[])) for s in structural['series']),'contactCount':sum(len(s['contacts']) for s in structural['series']),'nelements':spec.get('nelements',5000),
          'contactSource':str(contacts_path) if contacts_path else None,'contactSourceSha256':sha(contacts_path) if contacts_path else None,
          'contactSourceIssueCount':len(contact_document.get('issues',[])) if contact_document else 0,
          'finiteCells':int(np.isfinite(scalar).sum()),'unclassifiedCells':int((codes == -9999).sum()),
          'outputs':{'netcdf':str(nc),'projection':str(output/'model.prj'),'layer':str(layer_path),'volumes':str(output/'volumes.json')},
          'outputDigests':{'netcdf':sha(nc)},
          'limits':['No geological observation, fault relationship, unconformity, datum or topography is invented.', 'Values inside the specified domain can extrapolate beyond observation support.', 'Meshes use scikit-image marching cubes on classified voxels and can differ in volume from cell counts.', 'Model is a conditional interpolation, not geological truth or resource estimation.']}
    write_json(output/'model.json',meta)
    return {'model':meta,'outputs':[str(nc),str(output/'model.prj'),str(layer_path),str(output/'model.json'),str(output/'volumes.json'),*mesh_outputs],
            'verification_status':'unverified','persistence_status':'files_written_requires_independent_readback'}
