"""An independent installed-Pro worker. It never claims access to CURRENT.

Arbitrary scripts run as the current Windows user, not inside a security sandbox.
The caller supplies a reviewed project-local script, explicit inputs and outputs.
"""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import runpy
import sys
import traceback
import tempfile
from core.mount_acl import MountACL


def resolve_workspace_root(request_path, *, declared_root=None):
    configured = os.environ.get("ARCGIS_PRO_AGENT_WORKSPACE_ROOT", "")
    if not configured.strip():
        if declared_root is not None:
            raise ValueError("Warm workers require a configured workspace root")
        return request_path.parents[2]
    try:
        root = Path(configured).resolve(strict=True)
        if not root.is_dir():
            raise NotADirectoryError(root)
    except (OSError, RuntimeError, ValueError) as exc:
        raise ValueError("ARCGIS_PRO_AGENT_WORKSPACE_ROOT must resolve to an existing directory") from exc
    if declared_root is not None and Path(declared_root).resolve(strict=True) != root:
        raise ValueError("Declared workspace root does not match the worker workspace")
    return root


@contextmanager
def task_temp(request_path):
    worker_temp = request_path.parent / (request_path.stem + ".temp")
    worker_temp.mkdir(exist_ok=False)
    variables = ("TEMP", "TMP", "ARCTMPDIR")
    previous = {key: os.environ.get(key) for key in variables}
    previous_tempdir = tempfile.tempdir
    try:
        for key in variables:
            os.environ[key] = str(worker_temp)
        tempfile.tempdir = str(worker_temp)
        yield worker_temp
    finally:
        tempfile.tempdir = previous_tempdir
        for key, value in previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def failed_result():
    return {"execution_status": "failed", "verification_status": "unverified", "persistence_status": "unverified"}


def run_request(arcpy, workspace_root, request_path, request, worker_temp, *, scratch_workspace=None, acl=None):
    result = {**failed_result(), "temporary_workspace": str(worker_temp)}
    mode = request["mode"]
    pure_model = arcpy is None
    try:
        acl = acl if acl is not None else MountACL(workspace_root)
        acl.validate_writes(request)
        for key in ("inputPath", "resultPath"):
            if request.get(key):
                request[key] = str(acl.check(request[key]))
        if mode == "catalog":
            result["install"] = arcpy.GetInstallInfo()
            result["tools"] = sorted(arcpy.ListTools())
            result["environments"] = arcpy.ListEnvironments()
        elif mode in ("portal_status", "portal_search_readonly", "portal_stage_service_draft"):
            from portal_bridge import portal_whoami_status, portal_search_readonly, portal_stage_service_draft
            if mode == "portal_status":
                result.update(portal_whoami_status(arcpy))
            elif mode == "portal_search_readonly":
                result.update(portal_search_readonly(request))
            else:
                result.update(portal_stage_service_draft(arcpy, request, acl, worker_temp))
        elif mode in ("open_geo_query", "open_geo_export"):
            from open_geo_coprocessor import run_open_geo
            result.update(run_open_geo(request, acl, arcpy=arcpy, scratch=worker_temp))
        elif mode in ("project_snapshot", "project_apply"):
            from core.project_snapshot import project_snapshot, project_apply
            handler = project_snapshot if mode == "project_snapshot" else project_apply
            result.update(handler(arcpy, request, acl, worker_temp))
        elif mode == "recipe":
            from core.recipe_native import run_recipe
            if request["outputPath"] != request["recipe"]["parameters"]["outputPath"]:
                raise ValueError("Recipe output differs from the admitted job destination")
            result.update(run_recipe(arcpy, workspace_root, request["recipe"], acl))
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
            if mode == 'gp':
                result.update(run_gp(arcpy, workspace_root, request, scratch_workspace=scratch_workspace, acl=acl))
            else:
                result.update(command_catalog(arcpy, request.get('query', ''), request.get('limit', 100)))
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
            toolbox = acl.check(request["toolboxPath"], workspace_only=True)
            if toolbox.suffix.lower() not in ('.pyt', '.tbx', '.atbx'):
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
                output = acl.check(request['outputPath'], write=True)
                if output.exists() or arcpy.Exists(str(output)):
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
            key = "outputPath" if mode == "reproject" else "reportPath"
            request[key] = str(acl.check(request[key], write=True))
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
                path = str(acl.check(spec["path"]))
                actual = {"path": spec["path"], "exists": arcpy.Exists(path)}
                if Path(path).suffix.lower() == '.shp':
                    # A cancelled tool may leave sidecars even without a readable
                    # feature class. Inventory only this declared output's group.
                    components = [Path(path).with_suffix(ext) for ext in ['.shp','.shx','.dbf','.prj','.cpg','.sbn','.sbx','.shp.xml']]
                    actual['physical_components'] = []
                    for component in components:
                        if component.is_file():
                            physical = acl.check(component, format_of=Path(path))
                            actual['physical_components'].append({'path': str(physical), 'bytes': physical.stat().st_size})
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
            try:
                script = acl.check(request["scriptPath"], workspace_only=True)
            except ValueError as exc:
                if str(exc).startswith("MOUNT_READ_DENIED:"):
                    raise ValueError("Script must be inside this task project") from exc
                raise
            # This is scope discipline, not a sandbox for Python code.
            namespace = runpy.run_path(str(script), init_globals={"TASK": request, "arcpy": arcpy})
            result["outputs"] = namespace.get("OUTPUTS", [])
            result["script_result"] = namespace.get("RESULT", None)
        else:
            raise ValueError("Unknown worker mode")
        analysis_failed = mode in ("portal_stage_service_draft", "recipe") and result["verification_status"] == "failed"
        result["execution_status"] = "failed" if analysis_failed else "succeeded"
        if acl.warnings:
            result["mountWarnings"] = sorted(acl.warnings)
        # ArcPy's process-global messages can refer to the previous operation
        # when a metadata read does not invoke geoprocessing.
        metadata = mode in ('catalog', 'extensions', 'describe', 'dataset_schema', 'command_catalog',
                            'portal_status', 'portal_search_readonly', 'open_geo_query', 'project_snapshot')
        result['messages'] = '' if pure_model or (scratch_workspace is not None and metadata) else arcpy.GetMessages()
        result['warning_count'] = 0 if not result['messages'] else len([line for line in arcpy.GetMessages(1).splitlines() if line.strip()])
    except BaseException as exc:
        result["execution_status"] = "failed"
        result["error"] = str(exc)
        result["traceback"] = traceback.format_exc()
    return result


def write_result(request_path, result):
    result_path = request_path.with_suffix(".result.json")
    result_path.write_text(json.dumps(result, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    return result_path


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    request_path = Path(sys.argv[1]).resolve()
    request = json.loads(request_path.read_text(encoding="utf-8"))
    result = failed_result()
    try:
        workspace_root = resolve_workspace_root(request_path)
        acl = MountACL(workspace_root)
        acl.validate_writes(request)
        # Set temp before initializing ArcPy or any of its native libraries.
        with task_temp(request_path) as worker_temp:
            result["temporary_workspace"] = str(worker_temp)
            arcpy = None
            if request["mode"] not in ("model_create", "model_inspect"):
                import arcpy
                arcpy.env.overwriteOutput = False
                arcpy.env.scratchWorkspace = str(worker_temp)
            result = run_request(arcpy, workspace_root, request_path, request, worker_temp, acl=acl)
    except BaseException as exc:
        result["error"] = str(exc)
        result["traceback"] = traceback.format_exc()
    result_path = write_result(request_path, result)
    print(json.dumps({"result_path": str(result_path), "execution_status": result["execution_status"]}, ensure_ascii=False))
    return 0 if result["execution_status"] == "succeeded" else 1


if __name__ == "__main__":
    sys.exit(main())
