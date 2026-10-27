"""Reusable drillhole intake and trajectory workflows, with explicit provenance."""
import csv
import hashlib
import json
import math
from pathlib import Path

from drillhole_reuse.intake import inspect_intake, resolve_safe_path, number
from drillhole_reuse.trajectory import desurvey


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def write_json(path, value):
    Path(path).write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")


def read_csv(path):
    with Path(path).open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def trace_vertices(collar, stations, step=5, end_policy="reject"):
    """Return (easting, northing, elevation, measured_depth), without inventing surveys."""
    step = number(step)
    maximum = number(collar["max_depth"])
    if step <= 0 or maximum <= 0 or maximum / step > 100000:
        raise ValueError("Invalid sampling step or excessive requested vertex count")
    if end_policy not in ("reject", "hold_last", "extend_arc"):
        raise ValueError("Explicit supported end policy required")
    ordered = sorted(({key: number(s[key]) for key in ("depth", "dip", "azimuth")} for s in stations), key=lambda s: s["depth"])
    if not ordered or any(s["depth"] < 0 or s["depth"] > maximum or abs(s["dip"]) > 90 or not 0 <= s["azimuth"] <= 360 for s in ordered):
        raise ValueError("INVALID_SURVEY: missing or out-of-range measured observations")
    if any(b["depth"] <= a["depth"] for a, b in zip(ordered, ordered[1:])):
        raise ValueError("INVALID_SURVEY: duplicate survey depth")
    if ordered[0]["depth"] != 0:
        raise ValueError("SURVEY_COVERAGE: an actual collar station at depth zero is required")
    if ordered[-1]["depth"] < maximum:
        if end_policy == "reject":
            raise ValueError("SURVEY_COVERAGE: terminal depth exceeds observed surveys; select an explicit end policy")
        if end_policy == "hold_last":
            ordered.append({**ordered[-1], "depth": maximum})
    depths = sorted({0., maximum, *(s["depth"] for s in ordered), *(min(maximum, i * step) for i in range(int(maximum / step) + 1))})
    model = {**collar, "hole_path": "CURVED"}
    return [(*desurvey(model, ordered, d)[:3], d) for d in depths]


def intake_package(root, request):
    root = Path(root).resolve()
    conventions = {"crs": f"EPSG:{request['wkid']}", "units": request["units"],
                   "dip_convention": request["dipConvention"], "azimuth_convention": "AZIMUTH_0_360_CW"}
    receipt = inspect_intake(root, paths=request.get("paths"), workbook=request.get("workbook"),
                             mapping=request.get("mapping"), conventions=conventions, normalize=True,
                             expected_source_hashes=request.get("expectedSourceHashes"), output_dir=request["outputPath"])
    receipt["coordinate_metadata"] = {"wkid": request["wkid"], "units": request["units"],
                                      "vertical_datum": request.get("verticalDatum", "UNKNOWN"),
                                      "north_reference": request["northReference"],
                                      "analyte_units": request.get("analyteUnits", {})}
    receipt["source_label"] = request.get("sourceLabel", "User-provided drillhole inputs")
    receipt["normalized_hashes"] = {table: sha(root / file) for table, file in (receipt["normalized_outputs"] or {}).items()}
    if request["northReference"] == "SOURCE_NORTH_UNCONFIRMED":
        receipt["limits"].append("Survey north reference is unconfirmed; source azimuths retained, no magnetic/grid correction or orientation certification")
    target = Path(request["outputPath"]) / "intake_receipt.json"
    write_json(target, receipt)
    return {"intake": receipt, "receiptPath": str(target), "outputs": [str(target), *(str(root / p) for p in (receipt["normalized_outputs"] or {}).values())],
            "verification_status": "passed" if receipt["can_proceed_to_native"] else "failed",
            "persistence_status": "normalized_copy_and_report_persisted" if receipt["normalized_outputs"] else "rejection_report_persisted"}


def load_admitted(root, receipt_path):
    root = Path(root).resolve()
    file = resolve_safe_path(root, receipt_path)
    receipt = json.loads(file.read_text(encoding="utf-8"))
    if not receipt.get("can_proceed_to_native") or not receipt.get("normalized_outputs"):
        raise ValueError("INTAKE_NOT_ADMITTED: inspect and fix source-linked issues before generating GIS data")
    tables = {}
    for table, relative in receipt["normalized_outputs"].items():
        path = resolve_safe_path(root, relative)
        if sha(path) != receipt["normalized_hashes"][table]:
            raise ValueError("SOURCE_DRIFT: normalized input changed after intake")
        tables[table] = read_csv(path)
    for meta in receipt["source_files"].values():
        if sha(resolve_safe_path(root, meta["path"])) != meta["sha256"]:
            raise ValueError("SOURCE_DRIFT: authoritative staged source changed after intake")
    return receipt, tables


def generate_geometry(arcpy, root, request):
    receipt, tables = load_admitted(root, request["receiptPath"])
    sr = arcpy.SpatialReference(receipt["coordinate_metadata"]["wkid"])
    if sr.type != "Projected" or abs(sr.metersPerUnit - 1) > 1e-10:
        raise ValueError("CRS_UNITS: this workflow requires an explicit projected metre CRS")
    holes = []
    for c in tables["collar"]:
        hole = c["hole_id"]
        stations = [s for s in tables["survey"] if s["hole_id"] == hole]
        numeric = {k: number(c[k]) for k in ("x", "y", "z", "max_depth")}
        vertices = trace_vertices(numeric, stations, request.get("step", 5), request.get("endPolicy", "reject"))
        holes.append((hole, numeric, stations, vertices))
    # All hole/coverage checks occur before creating the first GIS dataset.
    output = resolve_safe_path(Path(root), request["outputPath"], must_exist=False)
    output.mkdir(parents=True, exist_ok=False)
    gdb = str(output / "drillholes.gdb")
    arcpy.management.CreateFileGDB(str(output), "drillholes.gdb")
    paths = {}
    specifications = {
        "collars": ("POINT", [("hole_id", "TEXT"), ("max_depth", "DOUBLE")]),
        "traces": ("POLYLINE", [("hole_id", "TEXT"), ("max_depth", "DOUBLE"), ("end_policy", "TEXT")]),
        "lithology": ("POLYLINE", [("hole_id", "TEXT"), ("depth_from", "DOUBLE"), ("depth_to", "DOUBLE"), ("lithology", "TEXT")]),
        "assay": ("POLYLINE", [("hole_id", "TEXT"), ("depth_from", "DOUBLE"), ("depth_to", "DOUBLE"), ("sample_id", "TEXT"), ("zn_raw", "TEXT"), ("pb_raw", "TEXT"), ("cu_raw", "TEXT")]),
    }
    for name, (shape, fields) in specifications.items():
        if name in ("lithology", "assay") and name not in tables:
            continue
        paths[name] = str(Path(gdb) / name)
        arcpy.management.CreateFeatureclass(gdb, name, shape, has_z="ENABLED", has_m="ENABLED", spatial_reference=sr)
        for field, typ in fields:
            arcpy.management.AddField(paths[name], field, typ, field_length=512 if typ == "TEXT" else None)
    with arcpy.da.InsertCursor(paths["collars"], ["SHAPE@", "hole_id", "max_depth"]) as cursor:
        for hole, c, _, _ in holes:
            cursor.insertRow([arcpy.PointGeometry(arcpy.Point(c["x"], c["y"], c["z"], 0), sr, True, True), hole, c["max_depth"]])
    with arcpy.da.InsertCursor(paths["traces"], ["SHAPE@", "hole_id", "max_depth", "end_policy"]) as cursor:
        for hole, c, _, vertices in holes:
            cursor.insertRow([arcpy.Polyline(arcpy.Array([arcpy.Point(*v) for v in vertices]), sr, True, True), hole, c["max_depth"], request.get("endPolicy", "reject")])
    for name in ("lithology", "assay"):
        if name not in tables:
            continue
        fields = [f[0] for f in specifications[name][1]]
        with arcpy.da.InsertCursor(paths[name], ["SHAPE@", *fields]) as cursor:
            for row in tables[name]:
                hole, c, stations, trace = next(h for h in holes if h[0] == row["hole_id"])
                start, stop = number(row["from"]), number(row["to"])
                # Reuse sampled path, inserting exact interval endpoints on the same curve.
                sample_depths = sorted({start, stop, *(v[3] for v in trace if start < v[3] < stop)})
                interpolation_stations = stations
                if request.get("endPolicy") == "hold_last" and number(stations[-1]["depth"]) < c["max_depth"]:
                    interpolation_stations = [*stations, {**stations[-1], "depth": c["max_depth"]}]
                geometry = arcpy.Polyline(arcpy.Array([arcpy.Point(*desurvey({**c, "hole_path": "CURVED"}, interpolation_stations, d)[:3], d) for d in sample_depths]), sr, True, True)
                values = [hole, start, stop, row.get("lithology", "")] if name == "lithology" else [hole, start, stop, row.get("sample_id", ""), row.get("zn", ""), row.get("pb", ""), row.get("cu", "")]
                cursor.insertRow([geometry, *values])
    # Persist original normalized observations as GIS tables alongside derived geometry.
    observations = {}
    for table, relative in receipt["normalized_outputs"].items():
        raw = read_csv(Path(root) / relative)
        name = "observations_" + table
        arcpy.management.CreateTable(gdb, name)
        target = str(Path(gdb) / name)
        mapping = {column: arcpy.ValidateFieldName(column, gdb) for column in raw[0]}
        for column, field in mapping.items():
            arcpy.management.AddField(target, field, "TEXT", field_length=max(64, max(len(str(r.get(column, ""))) for r in raw)))
        with arcpy.da.InsertCursor(target, list(mapping.values())) as cursor:
            for row in raw:
                cursor.insertRow([row.get(column, "") for column in mapping])
        observations[table] = {"path": target, "fieldMapping": mapping, "count": len(raw)}
    counts = {name: int(arcpy.management.GetCount(path)[0]) for name, path in paths.items()}
    expected = {"collars": len(holes), "traces": len(holes), **{name: len(tables[name]) for name in ("lithology", "assay") if name in tables}}
    if counts != expected:
        raise ValueError(f"GEOMETRY_COUNT_MISMATCH: {counts} != {expected}")
    payload = {"method": "minimum_curvature_circular_arc", "sourceReceipt": request["receiptPath"],
               "coordinateMetadata": receipt["coordinate_metadata"], "endPolicy": request.get("endPolicy", "reject"),
               "stepMetres": request.get("step", 5), "counts": counts, "datasets": paths, "observations": observations,
               "sourceHashes": receipt["normalized_hashes"], "limits": receipt["limits"],
               "sampledEndPoints": [{"hole_id": hole, "collar": vertices[0], "end": vertices[-1], "observedMaximumDepth": max(number(s["depth"]) for s in stations), "extrapolatedLength": max(0, c["max_depth"] - max(number(s["depth"]) for s in stations))} for hole, c, stations, vertices in holes]}
    payload["datasetDigests"] = {name: dataset_digest(arcpy, path) for name, path in paths.items()}
    write_json(output / "geometry.json", payload)
    return {"geometry": payload, "outputs": [str(output / "geometry.json"), gdb, *paths.values()],
            "verification_status": "passed", "persistence_status": "gis_counts_readback_verified"}


def dataset_digest(arcpy, path):
    fields = [f.name for f in arcpy.ListFields(path) if f.type not in ("OID", "Geometry")]
    rows = [[json.loads(row[0]), *row[1:]] for row in arcpy.da.SearchCursor(path, ["SHAPE@JSON", *fields])]
    content = json.dumps(sorted(rows, key=lambda row: json.dumps(row, sort_keys=True)), sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(content.encode("utf-8")).hexdigest()
