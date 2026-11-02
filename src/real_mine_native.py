"""Native persistence for the measured AGS4/LAS mine workflow."""

def build_native_mine(arcpy, root, request):
    from pathlib import Path
    import json, sys, math
    import numpy as np
    
    components=Path(root)
    sys.path[:0]=[str(components/'src'),str(components/'vendor/python-ags4-component'),str(components/'vendor/lasio-component')]
    from real_mine import read_observations, solve_mine, source_hash
    spec_path=Path(request['specPath']);spec=json.loads(spec_path.read_text(encoding='utf8'))
    out=Path(request['outputPath']);out.mkdir(parents=True,exist_ok=False)
    observations,trajectories,notes,hashes=read_observations(spec,spec_path.parent)
    if spec.get('schema')!='arcgis-agent/real-mine-v1' or spec.get('coordinateContract',{}).get('horizontalEPSG')!=27700:
     raise ValueError('Expected real-mine-v1 British National Grid/Ordnance Datum contract')
    model,arrays=solve_mine(spec,observations)
    reference_path=spec_path.parent/spec['publishedReference']['path']
    with reference_path.open() as stream:header={k.lower():float(v) for k,v in [stream.readline().split() for _ in range(6)]}
    reference=np.loadtxt(reference_path,skiprows=6)
    assert reference.shape==(int(header['nrows']),int(header['ncols']))
    reference[reference==header['nodata_value']]=np.nan
    xy=np.asarray(model['section']['xy']);cell=header['cellsize']
    xs=header['xllcorner']+cell*(np.arange(reference.shape[1])+.5)
    ys=header['yllcorner']+cell*(np.arange(reference.shape[0])+.5)
    from scipy.interpolate import RegularGridInterpolator
    published=RegularGridInterpolator((ys,xs),reference[::-1],bounds_error=False,fill_value=np.nan)(xy[:,[1,0]])
    updated=spec['versions'][-1]['name'];predicted=np.array(model['versions'][updated]['profile'][spec['bottomHorizon']]);valid=np.isfinite(published)
    assert valid.sum()>100,'Insufficient independent published profile coverage'
    model['publishedComparison']={'profileElevationM':[float(v) if np.isfinite(v) else None for v in published],
     'validSamples':int(valid.sum()),'missingSamples':int((~valid).sum()),'rmseM':float(np.sqrt(np.mean((predicted[valid]-published[valid])**2))),
     'meanBiasM':float(np.mean(predicted[valid]-published[valid])),'maxAbsM':float(np.max(abs(predicted[valid]-published[valid]))),
     'source':spec['publishedReference'],'interpretation':'Separate implementation comparison, not independent field validation; the published model used these regional observations.'}
    model['observations']=observations;model['trajectories']=trajectories;model['inputNotes']=notes
    model['sourceHashes']=hashes;model['specSha256']=source_hash(spec_path)
    np.savez_compressed(out/'fields.npz',**arrays)
    (out/'model.json').write_text(json.dumps(model,indent=2),encoding='utf8')
    (out/'spec.json').write_text(json.dumps(spec,indent=2),encoding='utf8')
    gdb=out/'mine.gdb';arcpy.management.CreateFileGDB(str(out),gdb.name)
    sr=arcpy.SpatialReference(27700,5701)
    contacts=str(gdb/'ObservedContacts');arcpy.management.CreateFeatureclass(str(gdb),'ObservedContacts','POINT',has_z='ENABLED',spatial_reference=sr)
    fields=[('HoleID','TEXT',20),('SiteID','TEXT',8),('Horizon','TEXT',40),('MeasuredDepth','DOUBLE',None),('VerticalDepth','DOUBLE',None),('SpatialHoldout','SHORT',None)]
    for name,kind,length in fields:arcpy.management.AddField(contacts,name,kind,field_length=length)
    with arcpy.da.InsertCursor(contacts,['SHAPE@XYZ']+[f[0] for f in fields]) as cursor:
     for row in observations:cursor.insertRow(((row['x'],row['y'],row['z']),row['hole'],row['site'],row['horizon'],row['measuredDepth'],row['verticalDepth'],int(row['hole'] in spec['holdoutHoles'])))
    survey_fc=str(gdb/'LoggedTrajectories');arcpy.management.CreateFeatureclass(str(gdb),'LoggedTrajectories','POLYLINE',has_z='ENABLED',spatial_reference=sr)
    for name,kind in [('HoleID','TEXT'),('StationCount','LONG'),('InitialExtrapM','DOUBLE')]:arcpy.management.AddField(survey_fc,name,kind)
    with arcpy.da.InsertCursor(survey_fc,['SHAPE@','HoleID','StationCount','InitialExtrapM']) as cursor:
     for row in trajectories:cursor.insertRow((arcpy.Polyline(arcpy.Array([arcpy.Point(*xyz) for xyz in row['xyz']]),sr,True),row['hole'],row['stationCount'],row['initialExtrapolatedM']))
    rasters=[]
    for name,values in arrays.items():
     path=out/(name+'.tif');raster=arcpy.NumPyArrayToRaster(values,arcpy.Point(*spec['bounds'][:2]),spec['gridStepM'],spec['gridStepM'])
     raster.save(str(path));arcpy.management.DefineProjection(str(path),sr);rasters.append(str(path))
    profiles=str(gdb/'ModelSections');arcpy.management.CreateFeatureclass(str(gdb),'ModelSections','POLYLINE',has_z='ENABLED',spatial_reference=sr)
    for name in ['Version','Horizon']:arcpy.management.AddField(profiles,name,'TEXT',field_length=64)
    with arcpy.da.InsertCursor(profiles,['SHAPE@','Version','Horizon']) as cursor:
     for name,version in model['versions'].items():
      for horizon,values in version['profile'].items():
       points=[arcpy.Point(float(p[0]),float(p[1]),float(z)) for p,z in zip(xy,values)]
       cursor.insertRow((arcpy.Polyline(arcpy.Array(points),sr,True),name,horizon))
    aprx=arcpy.mp.ArcGISProject(request['projectPath'])
    for m in aprx.listMaps():aprx.deleteItem(m)
    for layout in aprx.listLayouts():aprx.deleteItem(layout)
    aprx.homeFolder=str(out);aprx.defaultGeodatabase=str(gdb)
    aprx.updateFolderConnections([{'connectionString':str(out),'alias':'Measured mine model','isHomeFolder':True}])
    scene=aprx.createMap('Measured mine model','SCENE');scene.spatialReference=sr
    for layer in list(scene.listLayers()):scene.removeLayer(layer)
    for fc in [contacts,survey_fc,profiles]:
     layer=scene.addDataFromPath(fc);cim=layer.getDefinition('V3');cim.layerElevation=None;cim.featureElevationExpression='Shape.Z';layer.setDefinition(cim)
    overview=aprx.createMap('Horizon comparisons','MAP');overview.spatialReference=sr
    for layer in list(overview.listLayers()):overview.removeLayer(layer)
    overview.addDataFromPath(rasters[-1]);overview.addDataFromPath(contacts)
    project=out/'mine.aprx';aprx.saveACopy(str(project))
    summary={'status':'created','project':str(project),'geodatabase':str(gdb),'observedContacts':len(observations),'loggedHoles':len(trajectories),
     'versions':{name:{k:v for k,v in version.items() if k!='profile'} for name,version in model['versions'].items()},
     'spatialHoldouts':model['spatialHoldouts'],'publishedComparison':{k:v for k,v in model['publishedComparison'].items() if k!='profileElevationM'},
     'sensitivityDraws':spec['sensitivity']['draws'],'scope':spec['scope']}
    (out/'manifest.json').write_text(json.dumps(summary,indent=2),encoding='utf8')
    return {**summary,'outputs':[str(project),str(gdb),str(out/'model.json'),str(out/'fields.npz')]+rasters}
