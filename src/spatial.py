"""Small ArcPy workflows: explicit coordinate semantics and independent geometry audit."""

def reference_info(sr):
    vcs = getattr(sr, 'VCS', None)
    return {'wkid':sr.factoryCode, 'name':sr.name, 'xy_unit':sr.linearUnitName,
            'datum':sr.GCS.datumName, 'vertical_wkid':vcs.factoryCode if vcs else None,
            'vertical_name':vcs.name if vcs else None, 'vertical_unit':vcs.linearUnitName if vcs else None}


def reproject_checked(arcpy, request):
    source = request['inputPath']
    output = request['outputPath']
    if arcpy.Exists(output):
        raise ValueError('OUTPUT_EXISTS: choose a new staged output')
    desc = arcpy.Describe(source)
    src = desc.spatialReference
    if src.name.lower() in ('unknown','未知'):
        raise ValueError('UNKNOWN_CRS: no coordinate label or transformation will be guessed')
    if 'outputWkt' in request:
        dst = arcpy.SpatialReference()
        dst.loadFromString(request['outputWkt'])
    else:
        dst = arcpy.SpatialReference(request['outputWkid'], request.get('outputVerticalWkid'))
    if dst.name.lower() in ('unknown','未知'):
        raise ValueError('UNKNOWN_OUTPUT_CRS')
    vertical = bool(request.get('vertical'))
    a, b = reference_info(src), reference_info(dst)
    if vertical and (not desc.hasZ or not a['vertical_name'] or not b['vertical_name']):
        raise ValueError('UNKNOWN_VERTICAL_CRS: actual input/output VCS and source Z are required')
    if desc.hasZ and a['vertical_name'] != b['vertical_name'] and not vertical:
        raise ValueError('VERTICAL_INTENT_REQUIRED: do not silently relabel or retain Z in different units/datums')
    required = a['datum'] != b['datum'] or (vertical and (a['vertical_name'],a['vertical_unit']) != (b['vertical_name'],b['vertical_unit']))
    candidates = arcpy.ListTransformations(src, dst, desc.extent, vertical=vertical)
    transform = request.get('transformation') or ''
    if required and not transform:
        raise ValueError('MISSING_TRANSFORMATION: provide an explicit installed transformation; candidates=' + repr(candidates))
    if transform and transform not in candidates:
        raise ValueError('UNAVAILABLE_TRANSFORMATION: no installed applicable path; required coordinate grid may be absent; candidates=' + repr(candidates))
    result = arcpy.management.Project(source, output, dst, transform, vertical='VERTICAL' if vertical else 'NO_VERTICAL')
    return {'outputPath':output, 'input_reference':a, 'output_reference':reference_info(arcpy.Describe(output).spatialReference),
            'transformation':transform or None, 'vertical':vertical, 'outputs':[output],
            'verification_status':'unverified', 'persistence_status':'output_reported; independently read coordinates and units',
            'tool_messages':result.getMessages()}


def geometry_audit(arcpy, request):
    source, output, report = request['inputPath'], request['resultPath'], request['reportPath']
    if arcpy.Exists(report):
        raise ValueError('OUTPUT_EXISTS: geometry audit report must be a new output')
    arcpy.management.CheckGeometry(source, report)
    problems = [{'objectId':int(oid),'problem':problem} for oid,problem in arcpy.da.SearchCursor(report,['FEATURE_ID','PROBLEM'])]
    input_count = int(arcpy.management.GetCount(source)[0])
    output_count = int(arcpy.management.GetCount(output)[0])
    skipped = max(0,input_count-output_count) if request.get('oneOutputPerFeature') else None
    partial = bool(problems) or bool(skipped)
    return {'input_count':input_count,'output_count':output_count,'geometry_problems':problems,
            'invalid_feature_count':len(set(x['objectId'] for x in problems)), 'skipped_count':skipped,
            'source_repaired':False, 'outputs':[report,output],
            'verification_status':'partial' if partial else 'passed', 'persistence_status':'readback_verified',
            'impact':'Partial result; original invalid inputs unchanged' if partial else 'No geometry/count issue in this declared one-to-one workflow'}
