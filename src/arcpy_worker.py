"""An independent installed-Pro worker. It never claims access to CURRENT.

Arbitrary scripts run as the current Windows user, not inside a security sandbox.
The caller supplies a reviewed project-local script, explicit inputs and outputs.
"""
import json
from pathlib import Path
import runpy
import sys
import traceback

sys.stdout.reconfigure(encoding="utf-8")
request_path = Path(sys.argv[1]).resolve()
request = json.loads(request_path.read_text(encoding="utf-8"))
result_path = request_path.with_suffix(".result.json")
result = {"execution_status": "failed", "verification_status": "unverified", "persistence_status": "unverified"}
try:
    import arcpy
    arcpy.env.overwriteOutput = False
    mode = request["mode"]
    if mode == "catalog":
        result["install"] = arcpy.GetInstallInfo()
        result["tools"] = sorted(arcpy.ListTools())
        result["environments"] = arcpy.ListEnvironments()
    elif mode == "describe":
        result["tool"] = request["tool"]
        result["parameters"] = [{"index": i, "name": p.name, "label": p.displayName, "datatype": str(p.datatype),
            "direction": p.direction, "required": p.parameterType, "multivalue": p.multiValue,
            "default": p.valueAsText, "dependencies": list(p.parameterDependencies or []),
            "filter": {"type": p.filter.type, "values": list(p.filter.list or [])} if p.filter is not None else None} for i, p in enumerate(arcpy.GetParameterInfo(request["tool"]))]
    elif mode in ("reproject", "geometry_audit"):
        from spatial import reproject_checked, geometry_audit
        result.update(reproject_checked(arcpy, request) if mode == "reproject" else geometry_audit(arcpy, request))
    elif mode in ("drillhole_intake", "drillhole_trace", "batch_layout"):
        from drillholes import intake_package, generate_geometry, sha
        for frozen in request.get("inputDigests", []):
            if sha(frozen["path"]) != frozen["sha256"]:
                raise ValueError("SOURCE_DRIFT: prepared input changed before the worker read")
        root = request_path.parents[2]
        if mode == "batch_layout":
            from cartography import batch_layout
            result.update(batch_layout(arcpy, root, request))
        else:
            result.update(intake_package(root, request) if mode == "drillhole_intake" else generate_geometry(arcpy, root, request))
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
        if not script.is_relative_to(request_path.parents[2]):
            raise ValueError("Script must be inside this task project")
        # This is scope discipline, not a sandbox for Python code.
        namespace = runpy.run_path(str(script), init_globals={"TASK": request, "arcpy": arcpy})
        result["outputs"] = namespace.get("OUTPUTS", [])
        result["script_result"] = namespace.get("RESULT", None)
    else:
        raise ValueError("Unknown worker mode")
    result["execution_status"] = "succeeded"
    result["messages"] = arcpy.GetMessages()
    result["warning_count"] = len([line for line in arcpy.GetMessages(1).splitlines() if line.strip()])
except BaseException as exc:
    result["error"] = str(exc)
    result["traceback"] = traceback.format_exc()
finally:
    result_path.write_text(json.dumps(result, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
print(json.dumps({"result_path": str(result_path), "execution_status": result["execution_status"]}, ensure_ascii=False))
sys.exit(0 if result["execution_status"] == "succeeded" else 1)
