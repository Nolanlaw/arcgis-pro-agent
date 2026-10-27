"""Derive explicit lithology contacts from contiguous observed drillhole intervals."""
import math


def extract_contacts(intervals, rules, tolerance=0.001):
    mapping={}
    for r in rules:
        key=(r.get('above'),r.get('below'))
        if not all(isinstance(v,str) and v for v in key) or key in mapping or not isinstance(r.get('value'),(int,float)) or not math.isfinite(r['value']):
            raise ValueError('Unique explicit transition rules with finite values are required')
        mapping[key]=float(r['value'])
    if not mapping: raise ValueError('At least one explicit transition rule is required')
    groups={}
    for row in intervals:
        values=[row.get('from'),row.get('to')]
        points=[row.get('start',[]),row.get('end',[])]
        if not row.get('hole_id') or not row.get('lithology') or not all(isinstance(v,(int,float)) and math.isfinite(v) for v in values) or values[0]>=values[1] or any(len(p)!=4 or not all(isinstance(v,(int,float)) and math.isfinite(v) for v in p) for p in points):
            raise ValueError('Intervals require finite endpoints and increasing measured depths')
        if abs(points[0][3]-values[0])>tolerance or abs(points[1][3]-values[1])>tolerance:
            raise ValueError('Interval geometry M values do not match recorded depths')
        groups.setdefault(row['hole_id'],[]).append(row)
    contacts=[];issues=[]
    for hole, rows in sorted(groups.items()):
        rows.sort(key=lambda r:r['from'])
        for a,b in zip(rows,rows[1:]):
            gap=b['from']-a['to']
            if gap < -tolerance: raise ValueError('Overlapping lithology intervals')
            if gap > tolerance:
                issues.append({'hole_id':hole,'reason':'interval_gap','from':a['to'],'to':b['from']});continue
            if any(abs(x-y)>tolerance for x,y in zip(a['end'],b['start'])):
                issues.append({'hole_id':hole,'reason':'geometry_mismatch','depth':a['to']});continue
            key=(a['lithology'],b['lithology'])
            if key not in mapping:
                issues.append({'hole_id':hole,'reason':'transition_not_mapped','depth':a['to'],'above':key[0],'below':key[1]});continue
            x,y,z,m=a['end']
            contacts.append({'x':x,'y':y,'z':z,'value':mapping[key],'hole_id':hole,'depth':m,'above':key[0],'below':key[1]})
    return {'contacts':contacts,'issues':issues}


def build_contacts(arcpy, root, request):
    import json
    from pathlib import Path
    from drillholes import dataset_digest, sha, write_json
    from drillhole_reuse.intake import resolve_safe_path

    root=Path(root).resolve(); manifest_path=resolve_safe_path(root,request['geometryPath'])
    manifest=json.loads(manifest_path.read_text(encoding='utf-8'))
    raw=manifest.get('datasets',{}).get('lithology')
    if not raw: raise ValueError('Lithology intervals are required to derive contacts')
    source=Path(raw).resolve()
    if not source.is_relative_to(root) or not arcpy.Exists(str(source)): raise ValueError('Lithology dataset must be staged inside this project')
    before=dataset_digest(arcpy,str(source))
    if before!=manifest.get('datasetDigests',{}).get('lithology'): raise ValueError('SOURCE_DRIFT: lithology geometry differs from manifest')
    rows=[]
    with arcpy.da.SearchCursor(str(source),['SHAPE@','hole_id','depth_from','depth_to','lithology']) as cursor:
        for geom,hole,start,end,rock in cursor:
            a,b=geom.firstPoint,geom.lastPoint
            rows.append({'hole_id':hole,'from':start,'to':end,'lithology':rock,'start':[a.X,a.Y,a.Z,a.M],'end':[b.X,b.Y,b.Z,b.M]})
    result=extract_contacts(rows,request['rules'])
    if dataset_digest(arcpy,str(source))!=before: raise ValueError('SOURCE_DRIFT: lithology changed during extraction')
    output=resolve_safe_path(root,request['outputPath'],must_exist=False);output.mkdir(parents=True,exist_ok=False)
    report={**result,'rules':request['rules'],'coordinateMetadata':manifest['coordinateMetadata'],'sourceGeometry':str(manifest_path),
            'sourceGeometrySha256':sha(manifest_path),'sourceDatasetDigest':before,
            'limits':['Only explicitly mapped consecutive measured-depth transitions are included; no orientation, fault or missing interval is inferred.']}
    write_json(output/'contacts.json',report)
    return {'contacts':report,'outputs':[str(output/'contacts.json')],'verification_status':'unverified','persistence_status':'file_written_requires_independent_readback'}
