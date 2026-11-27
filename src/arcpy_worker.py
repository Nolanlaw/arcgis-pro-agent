"""An independent installed-Pro worker. It never claims access to CURRENT.

Arbitrary scripts run as the current Windows user, not inside a security sandbox.
The caller supplies a reviewed project-local script, explicit inputs and outputs.
"""
import json
import os
from pathlib import Path
import runpy
import sys
import traceback
import tempfile


def resolve_workspace_root(request_path):
    configured = os.environ.get("ARCGIS_PRO_AGENT_WORKSPACE_ROOT", "")
    if not configured.strip():
        return request_path.parents[2]
    try:
        root = Path(configured).resolve(strict=True)
        if not root.is_dir():
            raise NotADirectoryError(root)
    except (OSError, RuntimeError, ValueError) as exc:
        raise ValueError("ARCGIS_PRO_AGENT_WORKSPACE_ROOT must resolve to an existing directory") from exc
    return root


sys.stdout.reconfigure(encoding="utf-8")
request_path = Path(sys.argv[1]).resolve()
request = json.loads(request_path.read_text(encoding="utf-8"))
result_path = request_path.with_suffix(".result.json")
result = {"execution_status": "failed", "verification_status": "unverified", "persistence_status": "unverified"}
try:
    workspace_root = resolve_workspace_root(request_path)
    # Each child owns its TEMP before ArcPy/native libraries initialize. Native
    # image tools may use fixed intermediate names even with an explicit output.
    worker_temp = request_path.parent / (request_path.stem + ".temp")
    worker_temp.mkdir(exist_ok=False)
    for variable in ("TEMP", "TMP", "ARCTMPDIR"):
        os.environ[variable] = str(worker_temp)
    tempfile.tempdir = str(worker_temp)
    result["temporary_workspace"] = str(worker_temp)
    mode = request["mode"]
    pure_model = mode in ('model_create', 'model_inspect')
    if not pure_model:
        import arcpy
        arcpy.env.overwriteOutput = False
        arcpy.env.scratchWorkspace = str(worker_temp)
    if mode == "catalog":
        result["install"] = arcpy.GetInstallInfo()
        result["tools"] = sorted(arcpy.ListTools())
        result["environments"] = arcpy.ListEnvironments()
    elif mode == 'workflow':
        from gp_workflow import run_workflow, WorkflowFailure
        try:
            result.update(run_workflow(arcpy, workspace_root, request))
        except WorkflowFailure as exc:
            result.update(outputs=[request['outputPath']], workflowReport=exc.report_path)
            raise
    elif mode in ('model_create', 'model_inspect'):
        from tool_models import create_staged_model, inspect_staged_model
        result.update((create_staged_model if mode == 'model_create' else inspect_staged_model)(workspace_root, request))
    elif mode in ('raster_statistics', 'dataset_schema', 'schema_clone', 'topology_audit'):
        from tool_workflows import raster_statistics, inspect_dataset, schema_clone, topology_audit
        handlers = {'raster_statistics': raster_statistics, 'dataset_schema': inspect_dataset,
                    'schema_clone': schema_clone, 'topology_audit': topology_audit}
        result.update(handlers[mode](arcpy, workspace_root, request))
    elif mode in ('gp','command_catalog'):
        from runtime_tools import run_gp, command_catalog
        result.update(run_gp(arcpy,workspace_root,request) if mode=='gp' else command_catalog(arcpy,request.get('query',''),request.get('limit',100)))
    elif mode == "extensions":
        codes = ("3D", "Aeronautical", "Airports", "ArcScan", "Bathymetry", "BusinessPrem", "DataReviewer", "DataInteroperability", "Defense", "Foundation", "GeoStats", "Indoors", "ImageAnalyst", "JTX", "LocationReferencing", "LocateXT", "Nautical", "Network", "Publisher", "Schematics", "SMPAsiaPacific", "SMPEurope", "SMPJapan", "SMPLatinAmerica", "SMPMiddleEastAfrica", "SMPNorthAmerica", "Spatial", "Tracking")
        result["extensions"] = []
        for code in codes:
            try:
                status = arcpy.CheckExtension(code)
                result["extensions"].append({"code": code, "status": status if status in ("Available", "Unavailable", "NotLicensed", "Failed") else "Unrecognized", **({"detail": status} if status not in ("Available", "Unavailable", "NotLicensed", "Failed") else {})})
            except Exception as exc:
                result["extensions"].append({"code": code, "status": "CheckFailed", "error": str(exc)})
        result["note"] = "License status only; real tools must be tested separately."
    elif mode == "describe":
        result["tool"] = request["tool"]
        result['parameters'] = []
        call_index = result_index = 0
        for index, p in enumerate(arcpy.GetParameterInfo(request['tool'])):
            output = p.direction.lower() == 'output'
            derived = output and p.parameterType.lower() == 'derived'
            result['parameters'].append({'index':index, 'callIndex':None if derived else call_index,
                'resultIndex':result_index if output else None, 'name':p.name, 'label':p.displayName,
                'datatype':str(p.datatype), 'direction':p.direction, 'required':p.parameterType,
                'multivalue':p.multiValue, 'default':p.valueAsText, 'dependencies':list(p.parameterDependencies or []),
                'filter':{'type':p.filter.type,'values':list(p.filter.list or [])} if p.filter is not None else None})
            call_index += int(not derived)
            result_index += int(output)
        result['parameterOrder'] = 'Build positional arguments by callIndex; derived outputs have no callable argument. Read result values by resultIndex.'
    elif mode in ("toolbox_catalog", "toolbox_run"):
        from drillholes import sha
        toolbox = Path(request["toolboxPath"]).resolve()
        if not toolbox.is_relative_to(workspace_root) or toolbox.suffix.lower() not in ('.pyt', '.tbx', '.atbx'):
            raise ValueError('Toolbox must be a staged project-local file')
        if not request.get('inputDigests') or sha(toolbox) != request['inputDigests'][0]['sha256']:
            raise ValueError('SOURCE_DRIFT: reviewed toolbox changed')
        module = arcpy.ImportToolbox(str(toolbox), 'geoagentcustom')
        names = list(module.__all__)
        if mode == 'toolbox_catalog':
            descriptions = []
            for name in names:
                try:
                    params = arcpy.GetParameterInfo(f'{name}_geoagentcustom')
                    descriptions.append({'name': name, 'parameters': [{'index':i,'name':p.name,'label':p.displayName,'datatype':str(p.datatype),'direction':p.direction,'required':p.parameterType,'multivalue':p.multiValue,'default':p.valueAsText,'dependencies':list(p.parameterDependencies or [])} for i,p in enumerate(params)]})
                except Exception as exc:
                    descriptions.append({'name':name,'metadataError':str(exc)})
            result['tools'] = descriptions
            if toolbox.suffix.lower() == '.atbx':
                from tool_models import inspect_staged_model
                result['modelGraph'] = inspect_staged_model(workspace_root, request)
            result['note'] = 'Toolbox import can execute code as the current user; review toolbox and dependencies. Discovery is not an execution test.'
        else:
            name = request['tool']
            if name not in names:
                raise ValueError('Tool was not present in the imported toolbox')
            output = Path(request['outputPath']).resolve()
            if not output.is_relative_to(workspace_root) or output.exists() or arcpy.Exists(str(output)):
                raise ValueError('Toolbox output must be a new staged dataset')
            scratch = workspace_root / 'workspace' / 'scratch' / request_path.stem
            scratch.mkdir(parents=True, exist_ok=False)
            with arcpy.EnvManager(workspace=str(scratch), scratchWorkspace=str(scratch), overwriteOutput=False):
                gp_result = getattr(module, name)(*request['parameters'])
            if not output.exists() and not arcpy.Exists(str(output)):
                raise ValueError('Tool returned without creating the declared output')
            result['tool'] = name
            result['outputs'] = [str(output)]
            result['toolMessages'] = gp_result.getMessages() if hasattr(gp_result,'getMessages') else ''
            result['note'] = 'Output exists; independently verify content. Reviewed toolbox code is not sandboxed.'
    elif mode in ("reproject", "geometry_audit"):
        from spatial import reproject_checked, geometry_audit
        result.update(reproject_checked(arcpy, request) if mode == "reproject" else geometry_audit(arcpy, request))
    elif mode in ("drillhole_intake", "drillhole_trace", "batch_layout", "section_book", "section", "contacts", "geology_model", "real_mine", "model_section"):
        from drillholes import intake_package, generate_geometry, sha
        for frozen in request.get("inputDigests", []):
            if sha(frozen["path"]) != frozen["sha256"]:
                raise ValueError("SOURCE_DRIFT: prepared input changed before the worker read")
        if mode == "real_mine":
            from real_mine_native import build_native_mine
            result.update(build_native_mine(arcpy, workspace_root, request))
        elif mode == "section_book":
            from cartography import section_book
            result.update(section_book(arcpy, workspace_root, request))
        elif mode == "contacts":
            from contacts import build_contacts
            result.update(build_contacts(arcpy, workspace_root, request))
        elif mode == "model_section":
            from model_section import build_model_section
            result.update(build_model_section(arcpy, workspace_root, request))
        elif mode == "geology_model":
            from geology import build_model
            result.update(build_model(arcpy, workspace_root, request))
        elif mode == "section":
            from sections import build_section
            result.update(build_section(arcpy, workspace_root, request))
        elif mode == "batch_layout":
            from cartography import batch_layout
            result.update(batch_layout(arcpy, workspace_root, request))
        else:
            result.update(intake_package(workspace_root, request) if mode == "drillhole_intake" else generate_geometry(arcpy, workspace_root, request))
    elif mode == "verify":
        checks = []
        for spec in request["checks"]:
            path = spec["path"]
            actual = {"path": path, "exists": arcpy.Exists(path)}
            if Path(path).suffix.lower() == '.shp':
                # A cancelled tool may leave sidecars even without a readable
                # feature class. Inventory only this declared output's group.
                components = [Path(path).with_suffix(ext) for ext in ['.shp','.shx','.dbf','.prj','.cpg','.sbn','.sbx','.shp.xml']]
                actual['physical_components'] = [{'path':str(f),'bytes':f.stat().st_size} for f in components if f.is_file()]
            if actual["exists"]:
                d = arcpy.Describe(path)
                if hasattr(d, "spatialReference"):
                    actual["wkid"] = d.spatialReference.factoryCode
                    actual["crs_name"] = d.spatialReference.name
                if hasattr(d, "fields"):
                    actual["fields"] = [{"name": f.name, "type": f.type} for f in d.fields]
                    actual["count"] = int(arcpy.management.GetCount(path)[0])
                if "sums" in spec:
                    actual["sums"] = {name: sum(row[0] or 0 for row in arcpy.da.SearchCursor(path, [name])) for name in spec["sums"]}
                if "cell_size" in spec:
                    actual["cell_size"] = [float(d.meanCellWidth), float(d.meanCellHeight)]
            expected = {k: v for k, v in spec.items() if k not in ("path", "sums")}
            actual["passed"] = all(actual.get(k) == v for k, v in expected.items()) if expected else None
            checks.append(actual)
        result["checks"] = checks
        result["verification_status"] = "passed" if checks and all(c["passed"] is True for c in checks) else "partial" if any(c["passed"] is True for c in checks) else "failed" if any(c["passed"] is False for c in checks) else "unverified"
        result["persistence_status"] = "readback_verified" if checks and all(c["exists"] for c in checks) else "partial"
    elif mode == "script":
        script = Path(request["scriptPath"]).resolve()
        if not script.is_relative_to(workspace_root):
            raise ValueError("Script must be inside this task project")
        # This is scope discipline, not a sandbox for Python code.
        namespace = runpy.run_path(str(script), init_globals={"TASK": request, "arcpy": arcpy})
        result["outputs"] = namespace.get("OUTPUTS", [])
        result["script_result"] = namespace.get("RESULT", None)
    else:
        raise ValueError("Unknown worker mode")
    result["execution_status"] = "succeeded"
    result['messages'] = '' if pure_model else arcpy.GetMessages()
    result['warning_count'] = 0 if pure_model else len([line for line in arcpy.GetMessages(1).splitlines() if line.strip()])
except BaseException as exc:
    result["error"] = str(exc)
    result["traceback"] = traceback.format_exc()
finally:
    result_path.write_text(json.dumps(result, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
print(json.dumps({"result_path": str(result_path), "execution_status": result["execution_status"]}, ensure_ascii=False))
sys.exit(0 if result["execution_status"] == "succeeded" else 1)
