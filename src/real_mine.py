"""Measured borehole horizons, spatial holdouts and explicit model sensitivity.

AGS and LAS parsing reuse python-ags4 and lasio. The surface solver is SciPy's
thin-plate RBF. This local horizon model does not infer an unobserved fault or
turn interval volumes into mineral resources.
"""
from pathlib import Path
import hashlib
import json
import math


def source_hash(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read_observations(spec, base):
    import numpy as np
    import lasio
    from python_ags4 import AGS4
    from drillhole_reuse.trajectory import desurvey

    base = Path(base)
    ags_path = (base/spec['collarsAGS']).resolve()
    tables, _ = AGS4.AGS4_to_dataframe(ags_path, rename_duplicate_headers=False)
    loca = tables['LOCA']; unit = loca[loca.HEADING == 'UNIT'].iloc[0]
    assert all(unit[k] == 'm' for k in ['LOCA_NATE', 'LOCA_NATN', 'LOCA_GL', 'LOCA_FDEP'])
    collars = {row['LOCA_ID']: row for row in loca[loca.HEADING == 'DATA'].to_dict('records')}
    hashes = {str(ags_path): source_hash(ags_path)}
    observations = []; trajectories = []; input_notes = []
    assert spec['contactXYPolicy'] == 'collar_projection', 'Declare the horizon XY convention'
    assert spec['surveyAzimuthReference'] == 'as_published_unspecified'
    assert spec['initialSurveyPolicy'] == 'extend_first_logged_direction_to_collar'
    horizon_names = list(spec['horizons'])
    for hole, survey_file in spec['surveys'].items():
        row = collars[hole]
        assert row['LOCA_DATM'] == 'mOD', (hole, row['LOCA_DATM'])
        collar = dict(x=float(row['LOCA_NATE']), y=float(row['LOCA_NATN']), z=float(row['LOCA_GL']),
                      max_depth=float(row['LOCA_FDEP']), hole_path='CURVED')
        survey_path = (base/survey_file).resolve(); hashes[str(survey_path)] = source_hash(survey_path)
        log = lasio.read(survey_path)
        assert str(log.well.WELL.value).strip() == hole
        for name, units in [('DEPT', 'M'), ('BOREHOLE_INCLINATION', 'DEG'), ('BOREHOLE_AZIMUTH', 'DEG')]:
            assert log.curves[name].unit.upper() == units
        depth = np.asarray(log['DEPT']); inclination = np.asarray(log['BOREHOLE_INCLINATION']); azimuth = np.asarray(log['BOREHOLE_AZIMUTH'])
        assert np.isfinite(np.stack([depth, inclination, azimuth])).all()
        assert np.diff(depth).min() > 0 and depth.min() >= 0 and depth.max() <= collar['max_depth']
        assert np.min(inclination) >= 0 and np.max(inclination) <= 90
        stations = [dict(depth=float(d), dip=float(i)-90, azimuth=float(a)) for d, i, a in zip(depth, inclination, azimuth)]
        for horizon in horizon_names:
            measured_depth = float(spec['horizons'][horizon][hole])
            assert depth[0] <= measured_depth <= depth[-1], 'A contact lies outside the logged interval'
            x, y, z, _, _ = desurvey(collar, stations, measured_depth)
            observations.append(dict(hole=hole, site=spec['sites'][hole], horizon=horizon,
                                     x=collar['x'], y=collar['y'], z=z, measuredDepth=measured_depth,
                                     verticalDepth=collar['z']-z, collarZ=collar['z'],
                                     loggedXYAssumingGridAzimuth=[x, y], horizontalOffsetM=math.hypot(x-collar['x'], y-collar['y'])))
        samples = sorted(set([0., float(depth[0]), float(depth[-1])] + list(np.arange(5., depth[-1], 5.))))
        xyz = [list(desurvey(collar, stations, float(d))[:3]) for d in samples]
        trajectories.append(dict(hole=hole, site=spec['sites'][hole], depths=samples, xyz=xyz,
                                 measuredDepthRange=[float(depth[0]), float(depth[-1])], stationCount=len(depth),
                                 initialExtrapolatedM=float(depth[0]), azimuthReference=spec['surveyAzimuthReference']))
        input_notes.append(dict(hole=hole, collarSource='AGS LOCA final', collarXY=[collar['x'],collar['y']],
                                sourceLASLocation=str(log.well['LOC'].value),
                                policy='AGS collar controls the model. LAS azimuth north reference is unspecified; horizon XY uses collar projection. Logged inclinations correct vertical depth. Display trajectories assume the published azimuth is grid bearing.'))
    for path in spec.get('referenceFiles', []):
        resolved = (base/path).resolve(); hashes[str(resolved)] = source_hash(resolved)
    return observations, trajectories, input_notes, hashes


def solve_mine(spec, observations):
    import numpy as np
    import scipy
    from scipy.interpolate import RBFInterpolator

    x0, y0, x1, y1 = spec['bounds']
    assert x1 > x0 and y1 > y0
    origin = np.array([x0, y0]); scale = float(spec['coordinateScaleM'])
    assert scale > 0
    training = set(spec['trainingHoles']); holdout = set(spec['holdoutHoles'])
    holes = set(spec['surveys'])
    assert not training & holdout and training | holdout == holes
    assert not {spec['sites'][h] for h in training} & {spec['sites'][h] for h in holdout}, 'Whole sites must be withheld'
    names = list(spec['horizons']); top, bottom = spec['topHorizon'], spec['bottomHorizon']
    assert set(names) == {top, bottom}
    versions = {}; models = {}
    profile_xy = np.linspace(spec['section'][0], spec['section'][1], spec['sectionSamples'])
    profile_distance = np.linalg.norm(profile_xy-profile_xy[0], axis=1)
    def fit(rows, smoothing):
        xy = np.array([[r['x'], r['y']] for r in rows]); values = np.array([r['z'] for r in rows])
        assert np.linalg.matrix_rank(np.column_stack([np.ones(len(xy)), (xy-origin)/scale])) == 3
        return RBFInterpolator((xy-origin)/scale, values, kernel='thin_plate_spline', degree=1, smoothing=smoothing)
    step = float(spec['gridStepM'])
    xs = np.arange(x0+step/2, x1, step); ys = np.arange(y1-step/2, y0, -step)
    gx, gy = np.meshgrid(xs, ys); grid_xy = np.column_stack([gx.ravel(), gy.ravel()])
    arrays = {}; predictions = []
    for version in spec['versions']:
        name = version['name']; ids = holes if version['useNewObservations'] else training
        selected = [r for r in observations if r['hole'] in ids]
        models[name] = {h:fit([r for r in selected if r['horizon']==h], version['smoothing']) for h in names}
        profile = {}; fields = {}
        for horizon, model in models[name].items():
            field = model((grid_xy-origin)/scale).reshape(gx.shape)
            assert np.isfinite(field).all()
            arrays[name+'_'+horizon] = field
            profile[horizon] = model((profile_xy-origin)/scale).tolist()
            fields[horizon] = field
            validation_rows = [r for r in observations if r['horizon']==horizon and r['hole'] in holdout]
            actual = model((np.array([[r['x'],r['y']] for r in validation_rows])-origin)/scale)
            for row, predicted in zip(validation_rows, actual):
                predictions.append(dict(version=name,hole=row['hole'],site=row['site'],horizon=horizon,
                                        observed=row['z'],predicted=float(predicted),residualM=float(predicted-row['z']),
                                        independentSpatialHoldout=not version['useNewObservations']))
        thickness = fields[top]-fields[bottom]
        assert thickness.min()>0, 'Crossed horizons produce an invalid interval volume'
        convergence = []
        for cell in spec['volumeCellsM']:
            xx, yy = np.meshgrid(np.arange(x0+cell/2,x1,cell), np.arange(y0+cell/2,y1,cell))
            assert len(xx[0])*cell == x1-x0 and len(xx)*cell == y1-y0
            xy = (np.column_stack([xx.ravel(),yy.ravel()])-origin)/scale
            thicknesses = models[name][top](xy)-models[name][bottom](xy)
            assert np.isfinite(thicknesses).all() and thicknesses.min()>0
            convergence.append(dict(cellM=cell,cells=len(xy),volumeM3=float(thicknesses.sum()*cell**2)))
        relative_delta = abs(convergence[-1]['volumeM3']-convergence[-2]['volumeM3'])/convergence[-1]['volumeM3']
        assert relative_delta < spec['relativeVolumeTolerance']
        versions[name] = dict(trainingHoles=sorted(ids),smoothing=version['smoothing'],usesNewObservations=version['useNewObservations'],
                              kernel='thin_plate_spline',degree=1,profile=profile,volumeConvergence=convergence,
                              lastRelativeVolumeChange=relative_delta,minIntervalThicknessM=float(thickness.min()))
    updated = spec['versions'][-1]; assert updated['useNewObservations']
    sensitivity = spec['sensitivity']; rng = np.random.default_rng(sensitivity['seed']); ensembles = []
    sites = sorted(set(spec['sites'].values()))
    for _ in range(sensitivity['draws']):
        # Site-level elevation errors are shared by both holes and horizons;
        # these are declared sensitivity assumptions, not measured error bars.
        dz = dict(zip(sites,rng.normal(0,sensitivity['siteElevationStdM'],len(sites))))
        dxy = {site:rng.normal(0,sensitivity['siteHorizontalStdM'],2) for site in sites}
        perturbed = [{**r,'x':r['x']+dxy[r['site']][0],'y':r['y']+dxy[r['site']][1],
                      'z':r['z']+dz[r['site']]+rng.normal(0,sensitivity['contactDepthStdM'])} for r in observations]
        model = fit([r for r in perturbed if r['horizon']==bottom],updated['smoothing'])
        ensembles.append(model((profile_xy-origin)/scale))
    quantiles = np.quantile(ensembles,[.025,.5,.975],axis=0)
    result = dict(status='modeled',coordinateContract=spec['coordinateContract'],coordinateOrigin=origin.tolist(),coordinateScaleM=scale,
                  bounds=spec['bounds'],gridStepM=step,gridShape=list(gx.shape),versions=versions,spatialHoldouts=predictions,
                  section=dict(xy=profile_xy.tolist(),distanceM=profile_distance.tolist()),
                  conditionalSensitivity=dict(**sensitivity,quantiles=quantiles.tolist(),
                    interpretation='Conditional 2.5/50/97.5 percentiles under the declared input perturbations. Not a calibrated predictive confidence interval.'),
                  scope='Local horizon/interval model on measured mine-district boreholes. No inferred fault, coal reserve, or increased geological resolution is claimed.',
                  software=dict(scipy=scipy.__version__,numpy=np.__version__))
    return result, arrays
