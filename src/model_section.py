"""Vertical slice of an existing bounded voxel model, in section coordinates."""
import math


def sample_profile(scalar, classes, bounds, start, end, samples):
    import numpy as np
    if len(start)!=2 or len(end)!=2 or not all(math.isfinite(float(v)) for v in (*start,*end)):
        raise ValueError('Finite section endpoints required')
    length=math.hypot(end[0]-start[0],end[1]-start[1])
    if length < 1e-6 or not isinstance(samples,int) or not 1<=samples<=5000:
        raise ValueError('Nonzero section and 1..5000 samples required')
    if scalar.ndim!=3 or classes.shape!=scalar.shape:
        raise ValueError('Model arrays must share a Z,Y,X grid')
    if any(not bounds[0][i] <= p[i] <= bounds[1][i] for p in (start,end) for i in (0,1)):
        raise ValueError('Section endpoints must lie within the model domain')
    nz,ny,nx=scalar.shape
    dx=(bounds[1][0]-bounds[0][0])/nx;dy=(bounds[1][1]-bounds[0][1])/ny;dz=(bounds[1][2]-bounds[0][2])/nz
    if min(dx,dy,dz)<=0: raise ValueError('Model domain must be increasing')
    cells=[]
    for iz in range(nz):
        z0=bounds[0][2]+iz*dz
        for i in range(samples):
            t=(i+0.5)/samples
            x=start[0]+t*(end[0]-start[0]);y=start[1]+t*(end[1]-start[1])
            ix=min(nx-1,max(0,int((x-bounds[0][0])/dx)))
            iy=min(ny-1,max(0,int((y-bounds[0][1])/dy)))
            value=float(scalar[iz,iy,ix]); unit=int(classes[iz,iy,ix])
            if not math.isfinite(value) or unit==-9999: continue
            cells.append({'rect':[i*length/samples,z0,(i+1)*length/samples,z0+dz], 'scalar':value,'unit':unit})
    return cells


def build_model_section(arcpy, root, request):
    import json
    from pathlib import Path
    import numpy as np
    from netCDF4 import Dataset
    from drillholes import sha, write_json
    from drillhole_reuse.intake import resolve_safe_path

    root=Path(root).resolve()
    manifest_path=resolve_safe_path(root,request['modelPath'])
    meta=json.loads(manifest_path.read_text(encoding='utf-8'))
    source=resolve_safe_path(root,meta['outputs']['netcdf'])
    if sha(source)!=meta.get('outputDigests',{}).get('netcdf'):
        raise ValueError('SOURCE_DRIFT: voxel file does not match model manifest')
    with Dataset(str(source)) as nc:
        f=nc.variables['stratigraphic_scalar'];c=nc.variables['geological_unit']
        if f.dimensions!=('z','y','x') or c.dimensions!=('z','y','x'):
            raise ValueError('Unsupported model axis order')
        scalar=np.ma.filled(f[:],np.nan);classes=np.ma.filled(c[:],-9999)
    if request['samples']*scalar.shape[0]>1000000:
        raise ValueError('Section exceeds one million cells')
    cells=sample_profile(scalar,classes,meta['bounds'],request['start'],request['end'],request['samples'])
    output=resolve_safe_path(root,request['outputPath'],must_exist=False)
    output.mkdir(parents=True,exist_ok=False)
    arcpy.management.CreateFileGDB(str(output),'model_section.gdb')
    gdb=str(output/'model_section.gdb')
    arcpy.management.CreateFeatureclass(gdb,'units','POLYGON')
    target=str(Path(gdb)/'units')
    arcpy.management.AddField(target,'unit_id','LONG')
    arcpy.management.AddField(target,'scalar','DOUBLE')
    arcpy.management.AddField(target,'series_name','TEXT',field_length=120)
    arcpy.management.AddField(target,'scalar_unit','TEXT',field_length=120)
    unit_series={c['id']:c.get('series','strata') for c in meta['classes']}
    series_units={s['name']:s['scalarUnit'] for s in meta.get('series',[{'name':'strata','scalarUnit':meta.get('scalarUnit','')}])}
    with arcpy.da.InsertCursor(target,['SHAPE@','unit_id','scalar','series_name','scalar_unit']) as cursor:
        for cell in cells:
            x0,y0,x1,y1=cell['rect']
            ring=arcpy.Array([arcpy.Point(x,y) for x,y in ((x0,y0),(x0,y1),(x1,y1),(x1,y0),(x0,y0))])
            series=unit_series[cell['unit']]
            cursor.insertRow([arcpy.Polygon(ring),cell['unit'],cell['scalar'],series,series_units[series]])
    actual=int(arcpy.management.GetCount(target)[0])
    if actual!=len(cells) or sha(source)!=meta['outputDigests']['netcdf']:
        raise ValueError('Model section count mismatch or source changed during slice')
    report={'method':'nearest voxel cell sampling','sourceModel':str(manifest_path),'sourceModelSha256':sha(manifest_path),
            'sourceNetcdfSha256':sha(source),'start':request['start'],'end':request['end'],'samples':request['samples'],
            'sourceCoordinateMetadata':{'wkid':meta['wkid'],'units':meta['units'],'verticalDatum':meta['verticalDatum']},
            'sectionAxes':{'x':'distance along baseline in metres','y':'source elevation in metres','spatialReference':'local section coordinates; not source CRS'},
            'classes':meta['classes'],'dataset':target,'count':actual,'missingCells':request['samples']*scalar.shape[0]-actual,
            'limits':['Nearest-cell slice, not a fitted geological boundary; resolution equals the source voxel grid and requested section sampling.']}
    write_json(output/'model_section.json',report)
    return {'modelSection':report,'outputs':[target,str(output/'model_section.json')], 'verification_status':'passed','persistence_status':'gis_count_readback_verified'}
