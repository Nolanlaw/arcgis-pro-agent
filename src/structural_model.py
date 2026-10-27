"""Explicit structural chronology using LoopStructural's existing fault/region solvers.

Series are supplied oldest first. Faults are supplied youngest first, with each
fault's affectedBy referencing only previously defined, younger faults. Positive
constant hanging-wall displacement restores points along the supplied slip vector.
"""
import math
import re


def _vector(value, label, positive=False):
    if not isinstance(value,(list,tuple)) or len(value)!=3 or not all(isinstance(x,(int,float)) and not isinstance(x,bool) and math.isfinite(x) for x in value):
        raise ValueError(label+' must contain three finite numbers')
    if positive and min(value)<=0:raise ValueError(label+' must be positive')
    return value


def validate_structural_spec(spec):
    from geology import validate_spec
    series=spec.get('series',[])
    if not isinstance(series,list) or not series:raise ValueError('Explicit series in oldest-first order are required')
    names=set();unit_ids=set();fault_names=set()
    for fault in spec.get('faults',[]):
        name=fault.get('name','')
        if not isinstance(name,str) or not re.fullmatch('[A-Za-z][A-Za-z0-9_]*',name) or name in fault_names:raise ValueError('Fault names must be unique identifiers')
        _vector(fault.get('center'),'Fault center');normal=_vector(fault.get('normal'),'Fault normal');slip=_vector(fault.get('slip'),'Fault slip');_vector(fault.get('axes'),'Fault axes',True)
        nn=math.sqrt(sum(x*x for x in normal));sn=math.sqrt(sum(x*x for x in slip))
        if min(nn,sn)<1e-10 or abs(sum(a*b for a,b in zip(normal,slip))/(nn*sn))>1e-6:raise ValueError('Fault normal and slip must be nonzero and orthogonal')
        if not isinstance(fault.get('displacement'),(int,float)) or isinstance(fault.get('displacement'),bool) or not math.isfinite(fault['displacement']):raise ValueError('Explicit finite fault displacement is required')
        if fault.get('profile') not in ('constant_hanging_wall','BaseFault','BaseFault3D'):raise ValueError('Select an explicit supported fault displacement profile')
        if 'affectedBy' not in fault or not isinstance(fault['affectedBy'],list) or any(n not in fault_names for n in fault['affectedBy']):raise ValueError('Fault affectedBy must reference previously defined younger faults')
        points=fault.get('surfacePoints',[])
        if len(points)<3:raise ValueError('At least three supplied fault surface observations are required')
        for p in points:_vector([p.get('x'),p.get('y'),p.get('z')],'Fault surface point')
        fault_names.add(name)
    for item in series:
        name=item.get('name','')
        if not isinstance(name,str) or not re.fullmatch('[A-Za-z][A-Za-z0-9_]*',name) or name in names or name in fault_names:raise ValueError('Series names must be unique identifiers')
        validate_spec({**spec,**item})
        interpolation=item.get('interpolation',{})
        if not isinstance(interpolation,dict) or set(interpolation)-{'regularisation'}:raise ValueError('Supported interpolation control: regularisation')
        weight=interpolation.get('regularisation',1)
        if not isinstance(weight,(int,float)) or isinstance(weight,bool) or not math.isfinite(weight) or not 0.001<=weight<=100:raise ValueError('regularisation must be between 0.001 and 100')
        for point in item.get('validationPoints',[]):
            _vector([point.get(k) for k in ('x','y','z')],'Validation point')
            if any(not spec['bounds'][0][i]<=point[k]<=spec['bounds'][1][i] for i,k in enumerate(('x','y','z'))) or not isinstance(point.get('value'),(int,float)) or not math.isfinite(point['value']) or not isinstance(point.get('tolerance'),(int,float)) or not math.isfinite(point['tolerance']) or point['tolerance']<=0:raise ValueError('Validation points require finite in-domain values and positive scalar tolerances')
        if 'faults' not in item or not isinstance(item['faults'],list) or any(n not in fault_names for n in item['faults']):raise ValueError('Each series requires explicit known fault relationships, including an empty list')
        for unit in item['classes']:
            if unit['id'] in unit_ids:raise ValueError('Geological unit IDs must be unique across series')
            unit_ids.add(unit['id'])
        if 'unconformity' in item:
            u=item['unconformity']
            if u.get('kind') not in ('erosional','onlap') or not isinstance(u.get('value'),(int,float)) or not math.isfinite(u['value']):raise ValueError('Unconformity requires an explicit kind and finite scalar value')
        names.add(name)


def solve_structural_model(spec):
    import numpy as np
    import pandas as pd
    from LoopStructural import GeologicalModel
    from LoopStructural.modelling.features.fault import FaultDisplacement
    from LoopStructural.modelling.features import AnalyticalGeologicalFeature
    from scipy.sparse.linalg import lsmr
    validate_structural_spec(spec)
    origin=np.asarray(spec['bounds'][0],dtype=float)
    rows=[]
    for fault in spec.get('faults',[]):
        rows += [{'X':p['x'],'Y':p['y'],'Z':p['z'],'val':0.0,'coord':0,'feature_name':fault['name']} for p in fault['surfacePoints']]
    for series in spec['series']:
        rows += [{'X':p['x'],'Y':p['y'],'Z':p['z'],'val':p['value'],'feature_name':series['name']} for p in series['contacts']]
        rows += [{'X':p['x'],'Y':p['y'],'Z':p['z'],'nx':p['nx'],'ny':p['ny'],'nz':p['nz'],'feature_name':series['name']} for p in series.get('orientations',[])]
    data=pd.DataFrame(rows)
    data.loc[:,['X','Y','Z']]=data[['X','Y','Z']].to_numpy(float)-origin
    # LoopStructural 1.9 exposes world-coordinate features, but its fault factory
    # still projects the supplied centre. An explicit translated model keeps all
    # factory/solver coordinates consistent and preserves world XYZ at our boundary.
    model=GeologicalModel(np.zeros(3),np.asarray(spec['bounds'][1])-origin);model.data=data
    model.agent_world_origin=origin.tolist()
    faults={};features={};solver_reports=[]
    def checked_solver(matrix,rhs):
        solved=lsmr(matrix,rhs,atol=1e-9,btol=1e-9,conlim=1e12,maxiter=20000)
        solver_reports.append({'method':'SciPy lsmr','termination':int(solved[1]),'iterations':int(solved[2]),'residualNorm':float(solved[3]),'normalResidualNorm':float(solved[4]),'conditionEstimate':float(solved[6])})
        if solved[1] not in (0,1,2,4,5):raise ValueError('SOLVER_NOT_CONVERGED: '+str(solver_reports[-1]))
        return solved[0]
    for f in spec.get('faults',[]):
        profile=FaultDisplacement(gx=lambda s:(s>0).astype(float),scale=1) if f['profile']=='constant_hanging_wall' else f['profile']
        faults[f['name']]=model.create_and_add_fault(f['name'],f['displacement'],fault_center=np.asarray(f['center'])-origin,fault_normal_vector=f['normal'],fault_slip_vector=f['slip'],
            major_axis=f['axes'][0],minor_axis=f['axes'][1],intermediate_axis=f['axes'][2],faultfunction=profile,faults=[faults[n] for n in f['affectedBy']],nelements=f.get('nelements',spec.get('nelements',5000)),solver=checked_solver)
        if faults[f['name']] is None:raise ValueError('Fault construction returned no feature: '+f['name'])
        if f['profile']=='constant_hanging_wall':
            # A constant world slip direction is an explicit contract of this
            # profile. Reuse the native analytical frame component rather than
            # allowing a numerically warped slip gradient to change that vector.
            direction=np.asarray(f['slip'],dtype=float);direction/=np.linalg.norm(direction)
            faults[f['name']].features[1]=AnalyticalGeologicalFeature(f['name']+'_fixed_slip',direction,np.asarray(f['center'])-origin,model=model)
    for s in spec['series']:
        feature=model.create_and_add_foliation(s['name'],faults=[faults[n] for n in s['faults']],nelements=s.get('nelements',spec.get('nelements',5000)),solver=checked_solver,**s.get('interpolation',{}))
        if feature is None:raise ValueError('Series construction returned no feature: '+s['name'])
        features[s['name']]=feature
        if s.get('unconformity'):
            u=s['unconformity']
            (model.add_unconformity if u['kind']=='erosional' else model.add_onlap_unconformity)(feature,u['value'])
    model.update(progressbar=False)
    model.agent_solver_reports=solver_reports
    return model,features,faults


def check_validation_points(spec,features):
    import numpy as np
    reports=[]
    for s in spec['series']:
        points=s.get('validationPoints',[])
        if not points:continue
        values=features[s['name']].evaluate_value(np.array([[p['x'],p['y'],p['z']] for p in points])-np.asarray(spec['bounds'][0]))
        for p,actual in zip(points,values):
            record={'series':s['name'],'xyz':[p['x'],p['y'],p['z']],'expected':p['value'],'actual':float(actual) if np.isfinite(actual) else None,'tolerance':p['tolerance'],'scalarUnit':s['scalarUnit']}
            record['passed']=bool(np.isfinite(actual) and abs(actual-p['value'])<=p['tolerance']);reports.append(record)
    if any(not p['passed'] for p in reports):raise ValueError('VALIDATION_FAILED: withheld observations exceed their explicit tolerance: '+str([p for p in reports if not p['passed']]))
    return reports


def evaluate_structural(spec,features,xyz):
    import numpy as np
    from geology import classify_values
    ids=np.full(len(xyz),-9999,dtype=np.int16);owner=np.full(len(xyz),-9999,dtype=np.int16);active=np.full(len(xyz),np.nan)
    fields={}
    for index,s in enumerate(spec['series']):
        values=np.asarray(features[s['name']].evaluate_value(np.asarray(xyz)-np.asarray(spec['bounds'][0])),dtype=float)
        codes=np.asarray(classify_values(values,s['classes']),dtype=np.int16)
        admitted=codes!=-9999
        fields[s['name']]=values
        ids[admitted]=codes[admitted];owner[admitted]=index;active[admitted]=values[admitted]
    return {'unitIds':ids,'seriesIndex':owner,'activeScalar':active,'fields':fields}
