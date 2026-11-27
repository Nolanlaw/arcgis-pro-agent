"""Trusted, bounded ArcPy table transport used only by the CodeAct broker."""
import datetime
import itertools
import json
import math
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from arcpy_worker import failed_result, resolve_workspace_root, task_temp, write_result
from core.mount_acl import MountACL


def normalize_cell(value):
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, int):
        return value if abs(value) <= (1 << 53) - 1 else str(value)
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, (datetime.date, datetime.time)):
        return value.isoformat()
    if isinstance(value, str):
        return value[:4096]
    raise ValueError("Table sampling only returns scalar fields")


def sample(arcpy, path, fields, limit):
    if not 1 <= limit <= 100 or not 1 <= len(fields) <= 16 or len(set(fields)) != len(fields):
        raise ValueError("Provide 1..16 distinct fields and a sample limit of 1..100")
    available = {field.name: field.type for field in arcpy.ListFields(path)}
    if any(field not in available or available[field] in ("Geometry", "Blob", "Raster") for field in fields):
        raise ValueError("Sample fields must be existing scalar fields")
    rows = []
    with arcpy.da.SearchCursor(path, fields) as cursor:
        for row in itertools.islice(cursor, limit + 1):
            if len(rows) == limit:
                return {"rows": rows, "fields": fields, "truncated": True}
            rows.append(dict(zip(fields, (normalize_cell(cell) for cell in row))))
    return {"rows": rows, "fields": fields, "truncated": False}


def main():
    request_path = Path(sys.argv[1]).resolve(strict=True)
    result = failed_result()
    try:
        request = json.loads(request_path.read_text(encoding="utf-8"))
        if request["mode"] != "camel_table_sample":
            raise ValueError("Unexpected CodeAct ArcPy request")
        root = resolve_workspace_root(request_path)
        dataset = MountACL(root).check(request["inputPath"])
        with task_temp(request_path):
            import arcpy
            result.update(sample(arcpy, str(dataset), request["fields"], request["limit"]))
        result["execution_status"] = "succeeded"
    except (OSError, KeyError, TypeError, ValueError, RuntimeError) as error:
        result["error"] = str(error)
    write_result(request_path, result)


if __name__ == "__main__":
    main()
