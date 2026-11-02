"""Independent matrix solution, raw-log depth integration and native readback."""
from pathlib import Path
import json, sys, math, hashlib
import numpy as np

root=Path(TASK['inputRoot']);out=Path(TASK['outputPath']);out.mkdir(parents=True,exist_ok=False)
spec=json.loads((root/'spec.json').read_text(encoding='utf8'));report=json.loads((root/'model.json').read_text(encoding='utf8'))
source=Path(TASK['sourceRoot']);components=Path(TASK['componentRoot'])
sys.path.insert(0,str(components/'vendor/lasio-component'))
import lasio
assert hashlib.sha256((source/'spec.json').read_bytes()).hexdigest()==report['specSha256']
for path,digest in report['sourceHashes'].items():assert hashlib.sha256(Path(path).read_bytes()).hexdigest()==digest

def vertical_depth(hole,md):
    log=lasio.read(source/spec['surveys'][hole]);d=np.asarray(log['DEPT'])
    inclination=np.deg2rad(log['BOREHOLE_INCLINATION']);azimuth=np.deg2rad(log['BOREHOLE_AZIMUTH'])
    direction=np.column_stack([np.sin(inclination)*np.sin(azimuth),np.sin(inclination)*np.cos(azimuth),-np.cos(inclination)])
    angle=np.arccos(np.clip(np.sum(direction[:-1]*direction[1:],axis=1),-1,1))
    fraction=np.clip((md-d[:-1])/np.diff(d),0,1);small=angle<1e-8
    safe_angle=np.where(small,1,angle)
    end_z=(np.sin((1-fraction)*safe_angle)*direction[:-1,2]+np.sin(fraction*safe_angle)*direction[1:,2])/np.sin(safe_angle)
    end_z[small]=direction[:-1,2][small]
    partial=angle*fraction;nonzero=abs(partial)>1e-8
    ratio=np.ones_like(partial);ratio[nonzero]=2*np.tan(partial[nonzero]/2)/partial[nonzero]
    return float(-min(md,d[0])*direction[0,2]-np.sum(np.diff(d)*fraction*(direction[:-1,2]+end_z)*ratio/2))

observations=report['observations'];assert len(observations)==12
for row in observations:
    assert row['measuredDepth']==spec['horizons'][row['horizon']][row['hole']]
    assert abs(vertical_depth(row['hole'],row['measuredDepth'])-row['verticalDepth'])<1e-7
    assert abs(row['collarZ']-row['verticalDepth']-row['z'])<1e-10
train=set(spec['trainingHoles']);held=set(spec['holdoutHoles'])
assert len(held)==2 and not train&held
assert not {spec['sites'][h] for h in train}&{spec['sites'][h] for h in held}
origin=np.asarray(spec['bounds'][:2]);scale=spec['coordinateScaleM']

def kernel(x,y):
    distance=np.linalg.norm(x[:,None,:]-y[None,:,:],axis=2)
    return distance**2*np.log(np.where(distance>0,distance,1.))
def independent_fit(rows,smoothing):
    xy=(np.array([[r['x'],r['y']] for r in rows])-origin)/scale
    polynomial=np.column_stack([np.ones(len(xy)),xy]);values=np.array([r['z'] for r in rows])
    matrix=np.block([[kernel(xy,xy)+smoothing*np.eye(len(xy)),polynomial],[polynomial.T,np.zeros((3,3))]])
    coefficients=np.linalg.solve(matrix,np.r_[values,[0.,0.,0.]])
    def evaluate(points):
        points=(np.asarray(points)-origin)/scale
        return kernel(points,xy)@coefficients[:-3]+np.column_stack([np.ones(len(points)),points])@coefficients[-3:]
    return evaluate

x0,y0,x1,y1=spec['bounds'];step=spec['gridStepM']
gx,gy=np.meshgrid(np.arange(x0+step/2,x1,step),np.arange(y1-step/2,y0,-step));grid=np.column_stack([gx.ravel(),gy.ravel()])
fields=np.load(root/'fields.npz');profile=np.asarray(report['section']['xy']);models={};volume_checks={};max_raster_error=0.
nodes,weights=np.polynomial.legendre.leggauss(64)
qx,qy=np.meshgrid(x0+(nodes+1)*(x1-x0)/2,y0+(nodes+1)*(y1-y0)/2)
quadrature=np.column_stack([qx.ravel(),qy.ravel()]);area_weights=np.outer(weights,weights).ravel()*(x1-x0)*(y1-y0)/4
for version in spec['versions']:
    name=version['name'];ids=set(spec['surveys']) if version['useNewObservations'] else train
    assert set(report['versions'][name]['trainingHoles'])==ids
    models[name]={}
    for horizon in spec['horizons']:
        evaluator=independent_fit([r for r in observations if r['hole'] in ids and r['horizon']==horizon],version['smoothing']);models[name][horizon]=evaluator
        expected=evaluator(grid).reshape(gx.shape);array=fields[name+'_'+horizon]
        assert np.max(abs(expected-array))<1e-7
        raster=arcpy.Raster(str(root/(name+'_'+horizon+'.tif')))
        actual=arcpy.RasterToNumPyArray(raster);error=float(np.max(abs(actual-expected)));max_raster_error=max(max_raster_error,error)
        assert error<1e-7 and raster.spatialReference.factoryCode==27700
        assert raster.extent.XMin==x0 and raster.extent.YMin==y0 and raster.extent.XMax==x1 and raster.extent.YMax==y1
        assert raster.meanCellWidth==step and raster.meanCellHeight==step
        assert np.max(abs(evaluator(profile)-np.asarray(report['versions'][name]['profile'][horizon])))<1e-7
    volume=float((area_weights*(models[name][spec['topHorizon']](quadrature)-models[name][spec['bottomHorizon']](quadrature))).sum())
    native=report['versions'][name]['volumeConvergence'][-1]['volumeM3'];relative=abs(volume-native)/volume
    assert relative<spec['relativeVolumeTolerance']
    assert report['versions'][name]['lastRelativeVolumeChange']<spec['relativeVolumeTolerance']
    volume_checks[name]={'independentGauss64VolumeM3':volume,'nativeFinestVolumeM3':native,'relativeDifference':relative}
for row in report['spatialHoldouts']:
    original=next(r for r in observations if r['hole']==row['hole'] and r['horizon']==row['horizon'])
    predicted=float(models[row['version']][row['horizon']]([[original['x'],original['y']]])[0])
    assert abs(predicted-row['predicted'])<1e-7 and abs(predicted-original['z']-row['residualM'])<1e-7
    assert row['independentSpatialHoldout']==(row['version']!='v3_new_site')
assert np.max(abs(fields['v1_training_GlasgowUpperCoalBase']-fields['v2_regularisation_GlasgowUpperCoalBase']))>.001
assert np.max(abs(fields['v1_training_GlasgowUpperCoalBase']-fields['v3_new_site_GlasgowUpperCoalBase']))>1
q=np.array(report['conditionalSensitivity']['quantiles']);assert q.shape==(3,201) and np.isfinite(q).all()
assert np.all(q[0]<=q[1]) and np.all(q[1]<=q[2]) and np.max(q[2]-q[0])>.1
assert 'Not a calibrated' in report['conditionalSensitivity']['interpretation']

with (source/spec['publishedReference']['path']).open() as stream:header={k.lower():float(v) for k,v in [stream.readline().split() for _ in range(6)]}
reference=np.loadtxt(source/spec['publishedReference']['path'],skiprows=6);cell=header['cellsize']
col=(profile[:,0]-header['xllcorner'])/cell-.5;row=reference.shape[0]-.5-(profile[:,1]-header['yllcorner'])/cell
i=np.floor(row).astype(int);j=np.floor(col).astype(int);fy=row-i;fx=col-j
sampled=(1-fy)*((1-fx)*reference[i,j]+fx*reference[i,j+1])+fy*((1-fx)*reference[i+1,j]+fx*reference[i+1,j+1])
assert np.isfinite(sampled).all() and not np.any(sampled==header['nodata_value'])
assert np.max(abs(sampled-report['publishedComparison']['profileElevationM']))<1e-8
updated=models['v3_new_site'][spec['bottomHorizon']](profile)
assert abs(float(np.sqrt(np.mean((updated-sampled)**2)))-report['publishedComparison']['rmseM'])<1e-8

gdb=root/'mine.gdb';fc=str(gdb/'ObservedContacts');sr=arcpy.Describe(fc).spatialReference
assert sr.factoryCode==27700 and sr.VCS.factoryCode==5701 and arcpy.Describe(fc).hasZ
native=list(arcpy.da.SearchCursor(fc,['HoleID','Horizon','MeasuredDepth','VerticalDepth','SpatialHoldout','SHAPE@XYZ']))
assert len(native)==12
for hole,horizon,md,tvd,held_flag,xyz in native:
    original=next(r for r in observations if r['hole']==hole and r['horizon']==horizon)
    assert md==original['measuredDepth'] and tvd==original['verticalDepth'] and held_flag==int(hole in held)
    assert math.dist(xyz,(original['x'],original['y'],original['z']))<=max(sr.XYResolution,sr.ZResolution)*2
assert int(arcpy.management.GetCount(str(gdb/'LoggedTrajectories')).getOutput(0))==6
assert int(arcpy.management.GetCount(str(gdb/'ModelSections')).getOutput(0))==6
project=arcpy.mp.ArcGISProject(str(root/'mine.aprx'));assert len(project.listMaps())==2
assert all(not layer.isBroken for m in project.listMaps() for layer in m.listLayers())
for layer in project.listMaps('Glasgow measured mine model')[0].listLayers():assert layer.getDefinition('V3').featureElevationExpression=='Shape.Z'
spatial=[r for r in report['spatialHoldouts'] if r['independentSpatialHoldout']]
result={'status':'verified','measuredContacts':12,'surveyedHoles':6,'independentHoldoutSites':1,'independentHoldoutHoles':2,
 'holdoutResidualsPreserved':spatial,'updatedModelDoesNotClaimIndependentHoldout':True,'matrixAndNativeRasterMaxErrorM':max_raster_error,
 'volumeChecks':volume_checks,'independentPublishedProfileSamples':len(sampled),'publishedProfileRMSEM':report['publishedComparison']['rmseM'],
 'publishedProfileMeaning':'Separate published model comparison; shared original borehole observations are disclosed.',
 'conditionalSensitivityDraws':report['conditionalSensitivity']['draws'],'sensitivityNotCalibratedCI':True,
 'sourceCollarConflictRetained':spec['coordinateContract']['sourceCollarConflict'],
 'limits':['Initial pre-log interval explicitly extrapolated; LAS azimuth north reference unspecified; contacts use original collar XY.',
           'Held-out site is an extrapolation from two other site clusters. Coal-base error is about7.4m, retained as model-performance evidence.',
           '5m exported grid and finer numerical quadrature do not increase the underlying50m published geological model resolution.',
           'Modeled stratigraphic interval volume is not a coal reserve or excavation volume.']}
(out/'verification.json').write_text(json.dumps(result,indent=2),encoding='utf8');RESULT=result;OUTPUTS=[str(out/'verification.json')]
