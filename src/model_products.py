"""Voxel products reuse NumPy, scikit-image and ArcGIS native 3D import."""
from pathlib import Path


def voxel_display_codes(codes,classes):
    import numpy as np
    if len(classes)>253:raise ValueError('ArcGIS discrete voxel display supports at most 253 explicit classes plus other values; group the display classes first')
    output=np.zeros(codes.shape,dtype=np.uint8);mapping=[]
    for index,unit in enumerate(classes,1):
        output[codes==unit['id']]=index;mapping.append({'code':index,'unitId':unit['id'],'label':str(unit['id'])+' '+unit['name']})
    return output,mapping


def sample_terrain(xyz, heights, extent, cell_width, cell_height):
    import numpy as np
    if cell_width<=0 or cell_height<=0 or heights.ndim!=2:raise ValueError('Invalid terrain raster geometry')
    ix=np.floor((xyz[:,0]-extent[0])/cell_width).astype(int)
    iy=np.floor((extent[3]-xyz[:,1])/cell_height).astype(int)
    valid=(ix>=0)&(iy>=0)&(ix<heights.shape[1])&(iy<heights.shape[0])
    sampled=np.full(len(xyz),np.nan);sampled[valid]=heights[iy[valid],ix[valid]]
    known=np.isfinite(sampled);above=known&(xyz[:,2]>sampled)
    return known&~above,{'aboveTerrainCells':int(above.sum()),'missingTerrainCells':int((~known).sum())}


def terrain_mask(arcpy, root, spec, xyz):
    import numpy as np
    from drillhole_reuse.intake import resolve_safe_path
    from drillholes import sha
    terrain=spec['terrain']
    if terrain.get('verticalDatum')!=spec['verticalDatum'] or terrain.get('units')!='m' or terrain.get('nodataPolicy')!='exclude':
        raise ValueError('Terrain requires matching explicit verticalDatum, metre elevations and nodataPolicy exclude')
    source=resolve_safe_path(root,terrain['path'])
    if source.suffix.lower() not in ('.tif','.tiff'):raise ValueError('Stage a self-contained georeferenced TIFF terrain raster')
    digest=sha(source);raster=arcpy.Raster(str(source));sr=raster.spatialReference
    if sr.factoryCode!=spec['wkid'] or sr.type!='Projected' or abs(sr.metersPerUnit-1)>1e-10 or raster.bandCount!=1:
        raise ValueError('Terrain must be a single band raster in the exact model metre CRS')
    heights=arcpy.RasterToNumPyArray(raster).astype(float)
    if raster.noDataValue is not None:heights[heights==raster.noDataValue]=np.nan
    e=raster.extent
    if abs((e.XMax-e.XMin)/raster.meanCellWidth-raster.width)>1e-6 or abs((e.YMax-e.YMin)/raster.meanCellHeight-raster.height)>1e-6:raise ValueError('Rectify a rotated terrain grid before clipping the model')
    keep,report=sample_terrain(xyz,heights,[e.XMin,e.YMin,e.XMax,e.YMax],raster.meanCellWidth,raster.meanCellHeight)
    del raster
    if sha(source)!=digest:raise ValueError('SOURCE_DRIFT: terrain changed during sampling')
    return keep,{**report,'path':str(source),'sha256':digest,'sampling':'nearest raster cell at voxel centre; NoData and outside excluded'}


def voxel_volumes(codes,bounds,unit_ids):
    import numpy as np
    cell_volume=float(np.prod(np.subtract(bounds[1],bounds[0]))/codes.size)
    return [{'unitId':int(code),'cells':int((codes==code).sum()),'volumeM3':float((codes==code).sum()*cell_volume)} for code in unit_ids]


def unit_mesh(codes,unit_id,bounds):
    import numpy as np
    from skimage.measure import marching_cubes, mesh_surface_area
    mask=np.pad((codes==unit_id).astype(np.uint8),1)
    if not mask.any():return None
    step=np.subtract(bounds[1],bounds[0])/np.array(codes.shape[::-1])
    vertices,faces,_,_=marching_cubes(mask,level=.5,spacing=tuple(step[::-1]),allow_degenerate=False)
    vertices=vertices[:,::-1]+np.asarray(bounds[0])-step/2
    faces=faces[:,::-1]
    relative=vertices-np.asarray(bounds[0])
    tri=relative[faces]
    volume=abs(float(np.einsum('ij,ij->i',tri[:,0],np.cross(tri[:,1],tri[:,2])).sum()/6))
    return {'vertices':vertices,'faces':faces,'volumeM3':volume,'areaM2':float(mesh_surface_area(vertices,faces))}


def export_meshes(arcpy,output,codes,spec,classes,sr):
    from drillholes import sha
    mesh_dir=output/'meshes';mesh_dir.mkdir()
    gdb=output/'geology.gdb'
    arcpy.management.CreateFileGDB(str(output),gdb.name)
    entries=[];outputs=[]
    for unit in classes:
        mesh=unit_mesh(codes,unit['id'],spec['bounds'])
        if mesh is None:continue
        obj=mesh_dir/('unit_'+str(unit['id'])+'.obj')
        with obj.open('w',encoding='ascii',newline='\n') as stream:
            stream.write('# World projected XYZ metres; Z is up\n')
            for x,y,z in mesh['vertices']:stream.write(f'v {x:.9f} {y:.9f} {z:.9f}\n')
            for a,b,c in mesh['faces']+1:stream.write(f'f {a} {b} {c}\n')
        target=str(gdb/('unit_'+str(unit['id'])))
        arcpy.ddd.Import3DFiles(str(obj),target,'ONE_FILE_ONE_FEATURE',sr,'Z_IS_UP','OBJ')
        if int(arcpy.management.GetCount(target)[0])!=1:raise ValueError('3D import did not create one unit multipatch')
        arcpy.management.AddField(target,'unit_id','LONG');arcpy.management.AddField(target,'unit_name','TEXT',field_length=255)
        with arcpy.da.UpdateCursor(target,['unit_id','unit_name']) as cursor:
            for row in cursor:cursor.updateRow([unit['id'],unit['name']])
        entries.append({'unitId':unit['id'],'obj':str(obj),'objSha256':sha(obj),'multipatch':target,'vertices':len(mesh['vertices']),'triangles':len(mesh['faces']),
                        'meshVolumeM3':mesh['volumeM3'],'surfaceAreaM2':mesh['areaM2']})
        outputs += [str(obj),target]
    return entries,outputs
