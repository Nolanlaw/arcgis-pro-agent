"""Installed ArcPy/DAML discovery; generic execution stays on staged datasets."""
from pathlib import Path
import re
import xml.etree.ElementTree as ET
import zipfile
from core.mount_acl import MountACL


# Tools whose output is assembled from an output location plus a dataset name.
# Other derived-output-only tools require explicit working-copy mutation mode.
_CONSTRUCTORS = {'createfilegdb_management','createfolder_management','createfeatureclass_management',
                 'createtable_management','createfeaturedataset_management','createmobilegdb_management',
                 'createrasterdataset_management','createsqlitedatabase_management','createfileknowledgegraph_kg'}


def validate_gp_request(root, request, *, acl=None):
    from gp_values import QUERY_TOOL_ALLOWLIST, validate_parameter, extract_param_paths
    acl = acl if acl is not None else MountACL(root)
    root = acl.root
    acl.validate_writes(request)
    tool = request.get('tool', '')
    if not re.fullmatch(r'[A-Za-z][A-Za-z0-9_]*', tool):
        raise ValueError('Use the exact installed ListTools name, e.g. Buffer_analysis')
    if tool.lower() == 'project_management':
        raise ValueError('USE_CHECKED_REPROJECT: use worker.reproject with explicit datum handling')
    mode = request.get('executionMode', 'create')
    if mode not in ('create', 'query', 'in_place'):
        raise ValueError('Unknown GP executionMode')
    parameters = request.get('parameters')
    if not isinstance(parameters, list) or len(parameters) > 256:
        raise ValueError('Provide an ordered GP parameter list')
    constructor = tool.lower() in _CONSTRUCTORS and len(parameters) >= 2 and all(isinstance(p, str) for p in parameters[:2])
    if constructor:
        acl.check(parameters[0], write=True, directory=True)
    for index, value in enumerate(parameters):
        validate_parameter(root, value, acl=acl, directory=constructor and index == 0)
    leaves = extract_param_paths(parameters)
    outputs = list(dict.fromkeys(([request['outputPath']] if request.get('outputPath') else []) + request.get('outputPaths', [])))
    outputs = [acl.check(p, write=True) for p in outputs]
    leaf_paths = {(root / p).resolve() for p in leaves if "\0" not in p}
    for output in outputs:
        if output == root:
            raise ValueError('GP output must be a new dataset')
        if output.exists():
            raise ValueError('GP output already exists')
        direct = output in leaf_paths
        assembled = constructor and acl.check(str(Path(parameters[0]) / parameters[1]), write=True) == output
        if not direct and not assembled:
            raise ValueError('Declared output must occur in explicit GP parameters or a known constructor location/name')
    if mode == 'create' and not outputs:
        raise ValueError('create requires an explicit new output')
    if mode == 'query' and (tool.lower() not in QUERY_TOOL_ALLOWLIST or outputs):
        raise ValueError('query requires an admitted read-only tool without file outputs')
    targets = request.get('inPlacePaths', [])
    if mode == 'in_place':
        if request.get('confirmInPlace') is not True or not targets:
            raise ValueError('in_place requires confirmInPlace:true and explicit workspace working copies')
        for target in targets:
            if acl.in_place(target) not in leaf_paths:
                raise ValueError('In-place target must occur in explicit GP parameters')
    elif targets or request.get('confirmInPlace'):
        raise ValueError('Explicit mutation targets require in_place mode')
    return tool, outputs


def run_gp(arcpy, root, request, *, scratch_workspace=None, acl=None):
    from contextlib import ExitStack
    from gp_values import materialize_parameter, extract_param_paths, check_staged_path
    from tool_workflows import checked_environment
    acl = acl if acl is not None else MountACL(root)
    root = acl.root
    tool, outputs = validate_gp_request(root, request, acl=acl)
    if tool not in arcpy.ListTools():
        raise ValueError('Tool is not installed: ' + tool)
    mode = request.get('executionMode', 'create')
    targets = [acl.in_place(p) for p in request.get('inPlacePaths', [])]
    parameters = list(request['parameters'])
    exists = lambda p: Path(p).exists() or arcpy.Exists(str(p))
    for output in outputs:
        if exists(output):
            raise ValueError('GP output already exists')
    for target in targets:
        if not exists(target):
            raise ValueError('In-place working-copy target does not exist: ' + str(target))
    metadata = list(arcpy.GetParameterInfo(tool))
    explicit_outputs = 0
    declared = set(outputs)
    admitted_targets = set(targets)
    # ArcPy callable signatures omit derived outputs, including those interleaved
    # before later inputs (e.g. CreateUtilityNetwork's version parameter).
    callable_metadata = [p for p in metadata if not (str(p.direction).lower() == 'output' and str(p.parameterType).lower() == 'derived')]
    for index, p in enumerate(callable_metadata):
        direction = str(p.direction).lower()
        derived = str(p.parameterType).lower() == 'derived'
        value = parameters[index] if index < len(parameters) else None
        if direction == 'output' and not derived:
            explicit_outputs += 1
            if value not in (None, '', '#'):
                if not isinstance(value, str) or acl.check(value, write=True) not in declared:
                    raise ValueError('Every explicit GP output must be declared, new and staged')
                parameters[index] = str(acl.check(value, write=True))
        if mode == 'in_place' and direction == 'input':
            for source in extract_param_paths(value):
                candidate = check_staged_path(root, source, acl=acl)
                if candidate is not None and exists(candidate) and candidate not in admitted_targets:
                    raise ValueError('Declare every existing data input as an explicit workspace-copy target for in_place')
    if mode == 'create' and explicit_outputs == 0 and tool.lower() not in _CONSTRUCTORS:
        raise ValueError('Derived-output-only tools require query or explicit in_place workspace-copy mode')
    if mode == 'create':
        mutation_inputs = {name.lower() for p in metadata
                           if str(p.direction).lower() == 'output' and str(p.parameterType).lower() == 'derived'
                           for name in (getattr(p, 'parameterDependencies', None) or [])}
        for parameter, value in zip(callable_metadata, parameters):
            if str(parameter.name).lower() in mutation_inputs:
                for source in extract_param_paths(value):
                    resolved = check_staged_path(root, source, acl=acl)
                    if resolved is not None and exists(resolved):
                        acl.check(source, write=True)
    if tool.lower() in _CONSTRUCTORS:
        parameters[0] = str(acl.check(parameters[0], write=True, directory=True))
    environment = checked_environment(root, request.get('environment'), acl=acl)
    if 'outputCoordinateSystem' in environment:
        environment['outputCoordinateSystem'] = arcpy.SpatialReference(environment['outputCoordinateSystem'])
    values = [p if index == 0 and tool.lower() in _CONSTRUCTORS else materialize_parameter(arcpy, p, root, acl=acl)
              for index, p in enumerate(parameters)]
    execute = getattr(arcpy, tool, None)
    if execute is None:
        execute = getattr(arcpy.gp, tool)
    if scratch_workspace is None:
        workspace = scratch_workspace = acl.check(root / 'workspace', write=True, directory=True)
        workspace.mkdir(exist_ok=True)
    else:
        workspace = scratch_workspace.parent
    # Select once before execution. Tool exceptions are never replayed through
    # another ArcPy spelling or call path.
    staged_models = []
    with ExitStack() as stack:
        for index, parameter in enumerate(callable_metadata):
            if parameter.name in ('in_model_definition', 'in_model_definition_file') and index < len(values):
                value = values[index]
                if isinstance(value, str) and Path(value).suffix.lower() in ('.dlpk', '.emd') and not str(Path(value).resolve()).isascii():
                    from native_models import staged_model
                    staged = stack.enter_context(staged_model(value, asset_root=Path(value).parent))
                    values[index] = str(staged)
                    staged_models.append({'parameter': parameter.name, 'source': value,
                                          'compatibility': 'temporary ASCII model copy; original unchanged'})
        with arcpy.EnvManager(workspace=str(workspace), scratchWorkspace=str(scratch_workspace), overwriteOutput=False, **environment):
            result = execute(*values)
    for output in outputs:
        if not exists(output):
            raise ValueError('Tool returned without the declared output: ' + str(output))
    output_meta = [p for p in metadata if str(p.direction).lower() == 'output']
    derived_values = []
    for index in range(int(getattr(result, 'outputCount', 0))):
        value = result.getOutput(index)
        if value is not None and not isinstance(value, (str, int, float, bool, list, dict)):
            value = {'type': type(value).__name__, 'json': value.JSON} if hasattr(value, 'JSON') else str(value)
        p = output_meta[index] if index < len(output_meta) else None
        derived_values.append({'index': index, 'name': p.name if p else None,
                               'datatype': str(p.datatype) if p else None, 'direction': 'Output', 'value': value})
    persistence = 'no_file_output_query_only' if mode == 'query' else 'workspace_target_modified_requires_readback' if mode == 'in_place' else 'output_exists_requires_content_readback'
    return {'tool': tool, 'executionMode': mode, 'outputs': [str(p) for p in dict.fromkeys(outputs + targets)],
            'derivedValues': derived_values, 'toolMessages': result.getMessages(), 'environment': request.get('environment', {}),
            'stagedModels': staged_models,
            'mountWarnings': sorted(acl.warnings),
            'verification_status': 'unverified', 'persistence_status': persistence,
            'note': 'Uses installed ArcPy with scoped environments and explicit staged paths. Independently read output content and working-copy changes; this same-user process is not a security sandbox.'}


def command_catalog(arcpy,query='',limit=100):
    base=Path(arcpy.GetInstallInfo()['InstallDir'])/'bin'
    files=sorted((base/'Extensions').rglob('*.daml'))
    types={'button','tool','comboBox','editBox','splitButton','customControl'}
    found={};errors=[];addins=[]
    def record(tree,source):
        for element in tree.iter():
            kind=element.tag.rsplit('}',1)[-1];identity=element.get('id')
            if kind not in types or not identity:continue
            caption=element.get('caption','')
            if query.lower() not in (identity+' '+caption).lower():continue
            entry={'id':identity,'caption':caption,'type':kind,'source':source,'execution':'requires live invoke_command CanExecute check and independent readback'}
            if identity not in found or ('zh-CN' in source and 'zh-CN' not in found[identity]['source']):found[identity]=entry
    for file in files:
        try:
            record(ET.parse(file),str(file))
        except (OSError,ET.ParseError) as exc:errors.append({'file':str(file),'error':str(exc)})
    import ctypes
    documents=ctypes.create_unicode_buffer(32768)
    if ctypes.windll.shell32.SHGetFolderPathW(None,5,None,0,documents)==0:
        for package in sorted((Path(documents.value)/'ArcGIS/AddIns/ArcGISPro').rglob('*.esriAddinX')):
            try:
                with zipfile.ZipFile(package) as archive:
                    configs=[i for i in archive.infolist() if i.filename.lower().endswith('config.daml') and i.file_size<=4*1024*1024]
                    for info in configs:record(ET.fromstring(archive.read(info)),str(package)+'!'+info.filename)
                    addins.append({'path':str(package),'configs':len(configs),'status':'declared; live load not checked'})
            except (OSError,ValueError,zipfile.BadZipFile,ET.ParseError) as exc:errors.append({'file':str(package),'error':str(exc)})
    return {'commands':list(found.values())[:limit],'matchingCount':len(found),'scannedDamlFiles':len(files),'installedAddins':addins,'parseErrors':errors,
            'note':'Installed DAML declarations only. Discovery does not establish availability, licensing, CanExecute or successful execution.'}
