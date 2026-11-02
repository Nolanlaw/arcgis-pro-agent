"""Independent readback of known LRS geometry, rules, units and history."""
from pathlib import Path
import json
import xml.etree.ElementTree as ET

out=Path(TASK['outputPath']);out.mkdir(parents=True,exist_ok=False)
case=Path(TASK['casePath']);gdb=case/'schema/lrs.gdb';fd=gdb/'ControlLRS'
results={}
for name,current_x,current_m,current_km in [('StayPoints',500400.,640.,.4),('MovePoints',500250.,400.,.25)]:
    records=[]
    with arcpy.da.SearchCursor(str(fd/name),['EventID','FromDate','ToDate','Measure','LocationError','SHAPE@JSON']) as cursor:
        for ident,start,end,measure,error,geometry in cursor:
            point=json.loads(geometry)
            assert ident==name+'-E1' and error.replace(' ','')=='NOERROR'
            assert point['spatialReference']['wkid']==26909
            if end is None:
                assert start.isoformat()=='2021-01-01T00:00:00'
                assert abs(point['x']-current_x)<.001 and abs(measure-current_m)<.001,(name,point,measure)
                assert abs(point['m']-current_m)<.001
            else:
                assert start.isoformat()=='2020-01-01T00:00:00' and end.isoformat()=='2021-01-01T00:00:00'
                assert point['x']==500400. and measure==400.
            assert point['y']==4000000. and point['z']==0.
            records.append({'from':start.isoformat(),'to':end.isoformat() if end else None,'measure':measure,'point':point})
    assert len(records)==2
    translated=list(arcpy.da.SearchCursor(str(gdb/(name+'KM')),['FromDate','ToDate','Measure_1','Loc_Error']))
    assert len(translated)==2
    for start,end,m,error in translated:
        expected=current_km if end is None else .4
        assert abs(m-expected)<1e-6 and error.replace(' ','')=='NOERROR',(name,translated)
    results[name]={'records':records,'translatedKM':[r[2] for r in translated]}
routes={}
for name,expected_count in [('RoutesM',2),('RoutesKM',1)]:
    rows=list(arcpy.da.SearchCursor(str(fd/name),['FromDate','ToDate','SHAPE@JSON']))
    assert len(rows)==expected_count
    for start,end,geometry in rows:
        line=json.loads(geometry)
        for x,y,z,m in line['paths'][0]:
            if name=='RoutesKM': expected=(x-500000)/1000
            elif end is not None:expected=x-500000
            elif x<=500500:expected=1.6*(x-500000)
            else:expected=800.+.4*(x-500500)
            assert abs(m-expected)<.001 and y==4000000. and z==0.,(name,line)
    routes[name]={'count':len(rows)}
root=ET.parse(case/'schema.xml').getroot()
rules=json.loads(next(n.text for n in root.iter() if n.tag.endswith('EventBehaviorRules')))['eventBehaviorRules']
assert sorted(next(x['BehaviorType'] for x in r['EventBehaviors'] if x['ActivityType']==2) for r in rules)==[1,2]
logs=json.loads((case/'calibration-log.json').read_text(encoding='utf8'))
assert any(x['calibratedPortion']['OldToMeasure']=='500' and x['calibratedPortion']['NewToMeasure']=='800' for x in logs)
aprx=arcpy.mp.ArcGISProject(str(case/'lrs.aprx'));layers=aprx.listMaps()[0].listLayers()
assert len(layers)==5 and all(not layer.isBroken for layer in layers)
assert all(Path(layer.dataSource).is_relative_to(case) for layer in layers)
result={'status':'passed','events':results,'routes':routes,'calibrationRuleCodes':[1,2],
    'projectLayers':len(layers),'spatialReference':26909,'measureTolerance':.001,'kmTolerance':1e-6}
(out/'verification.json').write_text(json.dumps(result,indent=2),encoding='utf8');RESULT=result;OUTPUTS=[str(out/'verification.json')]
