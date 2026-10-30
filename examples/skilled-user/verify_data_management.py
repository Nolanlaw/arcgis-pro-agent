"""Independent verifier for data management recipe outputs.

Executes under worker.script in ArcGIS Pro / ArcPy with init_globals={"TASK": request, "arcpy": arcpy}.
Verifies schema, domains, subtypes, relationship class, join outputs, and spatial selections using
strictly read-only inspection (da.SearchCursor, ListDomains, ListSubtypes, Describe).
Does NOT rerun the creating geoprocessing tools.
"""
from __future__ import annotations

import json
import math
from pathlib import Path
import sys
import traceback
from typing import Any, Dict, List

# Interoperability: resolve TASK and arcpy from globals or fallbacks
if "arcpy" not in globals():
    try:
        import arcpy  # type: ignore
    except ImportError:
        arcpy = None

if "TASK" not in globals():
    if len(sys.argv) > 1:
        try:
            arg = sys.argv[1]
            TASK = json.loads(arg) if arg.startswith("{") else json.loads(Path(arg).read_text(encoding="utf-8"))
        except Exception:
            TASK = {}
    else:
        TASK = {}


def verify_outputs(task: Dict[str, Any], arcpy_module: Any) -> Dict[str, Any]:
    """Perform read-only analytical verification of geodatabase artifacts."""
    if arcpy_module is None:
        raise RuntimeError("arcpy module is required but could not be imported")

    # Locate inputs root
    inputs = task.get("inputs", {})
    root_str = inputs.get("root") or inputs.get("root_path") or task.get("root")
    if not root_str:
        raise ValueError("TASK['inputs']['root'] is required to locate test artifacts")
    root_dir = Path(root_str).resolve()

    # Locate output report path
    output_path_str = task.get("outputPath") or task.get("output_path")
    if not output_path_str:
        raise ValueError("TASK['outputPath'] is required for the verification report")
    report_path = Path(output_path_str).resolve()
    report_path.parent.mkdir(parents=True, exist_ok=True)

    checks: List[Dict[str, Any]] = []

    def record_check(name: str, passed: bool, details: Dict[str, Any], error: str | None = None):
        checks.append({
            "name": name,
            "passed": passed,
            "details": details,
            "error": error,
        })

    data_gdb = root_dir / "data.gdb"
    joined_gdb = root_dir / "joined.gdb"

    # Preliminary: verify geodatabases exist
    if not data_gdb.exists() or not joined_gdb.exists():
        record_check(
            "geodatabase_presence",
            False,
            {"data_gdb_exists": data_gdb.exists(), "joined_gdb_exists": joined_gdb.exists()},
            error="Required geodatabase missing from output directory",
        )
        report = {
            "status": "failed",
            "total_checks": len(checks),
            "passed_checks": sum(1 for c in checks if c["passed"]),
            "failed_checks": sum(1 for c in checks if not c["passed"]),
            "report_path": str(report_path),
            "checks": checks,
        }
        report_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
        return report

    boreholes_fc = str(data_gdb / "boreholes")
    intervals_table = str(data_gdb / "intervals")
    rel_class = str(data_gdb / "bh_to_intervals")
    joined_fc = str(joined_gdb / "joined_boreholes")
    selected_fc = str(data_gdb / "selected_bh1")

    # -------------------------------------------------------------------------
    # Check 1: Point coordinates and counts (EPSG 26909 metres, 3 synthetic points)
    # -------------------------------------------------------------------------
    try:
        desc_bh = arcpy_module.Describe(boreholes_fc)
        sr = desc_bh.spatialReference
        wkid_match = (getattr(sr, "factoryCode", None) == 26909)

        expected_pts = {
            "BH1": {"kind": 1, "quality": 1, "value": 10.0, "x": 500000.0, "y": 6000000.0},
            "BH2": {"kind": 1, "quality": 1, "value": 20.0, "x": 500100.0, "y": 6000000.0},
            "BH3": {"kind": 2, "quality": 2, "value": 30.0, "x": 500200.0, "y": 6000000.0},
        }
        observed_pts: Dict[str, Dict[str, Any]] = {}
        with arcpy_module.da.SearchCursor(boreholes_fc, ["BH_ID", "kind", "quality", "value", "SHAPE@X", "SHAPE@Y"]) as cur:
            for row in cur:
                bhid, kind, quality, val, x, y = row
                observed_pts[bhid] = {
                    "kind": kind,
                    "quality": quality,
                    "value": float(val),
                    "x": float(x),
                    "y": float(y),
                }

        pts_count_match = len(observed_pts) == 3
        pts_content_match = True
        for bhid, exp in expected_pts.items():
            obs = observed_pts.get(bhid)
            if not obs:
                pts_content_match = False
                break
            if obs["kind"] != exp["kind"] or obs["quality"] != exp["quality"] or abs(obs["value"] - exp["value"]) > 1e-6:
                pts_content_match = False
                break
            if abs(obs["x"] - exp["x"]) > 1e-3 or abs(obs["y"] - exp["y"]) > 1e-3:
                pts_content_match = False
                break

        passed_check1 = wkid_match and pts_count_match and pts_content_match
        record_check(
            "point_coordinates_and_counts",
            passed_check1,
            {
                "spatial_reference_factoryCode": getattr(sr, "factoryCode", None),
                "spatial_reference_name": getattr(sr, "name", None),
                "expected_count": 3,
                "observed_count": len(observed_pts),
                "observed_points": observed_pts,
            },
        )
    except Exception as exc:
        record_check("point_coordinates_and_counts", False, {}, error=str(exc))

    # -------------------------------------------------------------------------
    # Check 2: Domain codes and field binding
    # -------------------------------------------------------------------------
    try:
        domains = arcpy_module.da.ListDomains(str(data_gdb))
        quality_domain = next((d for d in domains if d.name == "Quality"), None)
        domain_exists = quality_domain is not None
        domain_type_ok = getattr(quality_domain, "domainType", "") == "CodedValue"
        coded_values = getattr(quality_domain, "codedValues", {}) if quality_domain else {}
        expected_coded_values = {1: "Good", 2: "Review"}
        coded_values_ok = coded_values == expected_coded_values

        # Field binding check on boreholes.quality
        desc_fields = getattr(arcpy_module.Describe(boreholes_fc), "fields", [])
        quality_field = next((f for f in desc_fields if f.name.lower() == "quality"), None)
        bound_domain = getattr(quality_field, "domain", None) if quality_field else None
        field_binding_ok = bound_domain == "Quality"

        passed_check2 = domain_exists and domain_type_ok and coded_values_ok and field_binding_ok
        record_check(
            "domain_codes_and_field_binding",
            passed_check2,
            {
                "domain_name": "Quality",
                "domain_type": getattr(quality_domain, "domainType", None),
                "coded_values": coded_values,
                "expected_coded_values": expected_coded_values,
                "bound_domain_on_field": bound_domain,
            },
        )
    except Exception as exc:
        record_check("domain_codes_and_field_binding", False, {}, error=str(exc))

    # -------------------------------------------------------------------------
    # Check 3: Subtype names and default
    # -------------------------------------------------------------------------
    try:
        subtypes = arcpy_module.da.ListSubtypes(boreholes_fc)
        # Expected: {1: {'Name': 'Borehole', ...}, 2: {'Name': 'Well', ...}}
        subtypes_present = (1 in subtypes) and (2 in subtypes)
        name1_ok = subtypes.get(1, {}).get("Name") == "Borehole"
        name2_ok = subtypes.get(2, {}).get("Name") == "Well"

        desc_fc = arcpy_module.Describe(boreholes_fc)
        default_subtype_code = next((code for code, entry in subtypes.items() if entry.get("Default")), None)
        subtype_field = subtypes.get(1, {}).get("SubtypeField")
        default_ok = (default_subtype_code == 1) or (subtypes.get(1, {}).get("Default") is True)
        field_ok = (subtype_field.lower() == "kind") if subtype_field else False

        passed_check3 = subtypes_present and name1_ok and name2_ok and default_ok and field_ok
        record_check(
            "subtype_names_and_default",
            passed_check3,
            {
                "subtype_field": subtype_field,
                "default_subtype_code": default_subtype_code,
                "subtypes_found": {k: v.get("Name") for k, v in subtypes.items()},
            },
        )
    except Exception as exc:
        record_check("subtype_names_and_default", False, {}, error=str(exc))

    # -------------------------------------------------------------------------
    # Check 4: Six relationship foreign keys and cardinality (ONE_TO_MANY)
    # -------------------------------------------------------------------------
    try:
        # Check intervals table rows (6 rows, 2 per BH_ID)
        interval_rows: List[Dict[str, Any]] = []
        with arcpy_module.da.SearchCursor(intervals_table, ["BH_ID", "from_depth", "to_depth", "lithology"]) as cur:
            for r in cur:
                interval_rows.append({"BH_ID": r[0], "from": float(r[1]), "to": float(r[2]), "lithology": r[3]})

        total_intervals_count = len(interval_rows)
        counts_by_bh: Dict[str, int] = {}
        for r in interval_rows:
            counts_by_bh[r["BH_ID"]] = counts_by_bh.get(r["BH_ID"], 0) + 1

        expected_bh_counts = {"BH1": 2, "BH2": 2, "BH3": 2}
        intervals_ok = (total_intervals_count == 6) and (counts_by_bh == expected_bh_counts)

        # Check relationship class metadata
        desc_rc = arcpy_module.Describe(rel_class)
        cardinality = getattr(desc_rc, "cardinality", "")
        cardinality_ok = cardinality.lower() in ("onetomany", "one_to_many")
        key_pairs = list(desc_rc.originClassKeys) + list(desc_rc.destinationClassKeys)
        origin_pk = next((item[0] for item in key_pairs if len(item) >= 2 and item[1] == "OriginPrimary"), "")
        origin_fk = next((item[0] for item in key_pairs if len(item) >= 2 and item[1] == "OriginForeign"), "")
        keys_ok = (origin_pk == "BH_ID") and (origin_fk == "BH_ID")

        passed_check4 = intervals_ok and cardinality_ok and keys_ok
        record_check(
            "relationship_keys_and_cardinality",
            passed_check4,
            {
                "total_interval_rows": total_intervals_count,
                "counts_per_bh_id": counts_by_bh,
                "cardinality": cardinality,
                "origin_primary_key": origin_pk,
                "origin_foreign_key": origin_fk,
                "data_type": getattr(desc_rc, "dataType", None),
            },
        )
    except Exception as exc:
        record_check("relationship_keys_and_cardinality", False, {}, error=str(exc))

    # -------------------------------------------------------------------------
    # Check 5: Joined key-grade pairs (BH1:5, BH2:8, BH3 absent)
    # -------------------------------------------------------------------------
    try:
        # Inspect field names in joined feature class
        fields = [f.name for f in arcpy_module.Describe(joined_fc).fields]
        # Resolve field matching BH_ID and grade across qualified/unqualified names
        bhid_field = next((f for f in fields if f.lower() == "bh_id" or f.lower().endswith("_bh_id")), "BH_ID")
        grade_field = next((f for f in fields if f.lower() == "grade" or f.lower().endswith("_grade")), "grade")

        joined_records: Dict[str, float] = {}
        with arcpy_module.da.SearchCursor(joined_fc, [bhid_field, grade_field]) as cur:
            for r in cur:
                joined_records[str(r[0])] = float(r[1])

        expected_pairs = {"BH1": 5.0, "BH2": 8.0}
        joined_count_ok = len(joined_records) == 2
        joined_pairs_ok = (joined_records == expected_pairs) and ("BH3" not in joined_records)

        passed_check5 = joined_count_ok and joined_pairs_ok
        record_check(
            "joined_key_grade_pairs",
            passed_check5,
            {
                "fields_detected": {"bhid_field": bhid_field, "grade_field": grade_field},
                "observed_pairs": joined_records,
                "expected_pairs": expected_pairs,
                "bh3_excluded": "BH3" not in joined_records,
            },
        )
    except Exception as exc:
        record_check("joined_key_grade_pairs", False, {}, error=str(exc))

    # -------------------------------------------------------------------------
    # Check 6: One selected BH1 from spatial selection
    # -------------------------------------------------------------------------
    try:
        selected_rows: List[Dict[str, Any]] = []
        with arcpy_module.da.SearchCursor(selected_fc, ["BH_ID", "SHAPE@X", "SHAPE@Y"]) as cur:
            for r in cur:
                selected_rows.append({"BH_ID": r[0], "x": float(r[1]), "y": float(r[2])})

        selected_count_ok = len(selected_rows) == 1
        is_bh1 = selected_rows[0]["BH_ID"] == "BH1" if selected_rows else False
        coords_ok = (
            abs(selected_rows[0]["x"] - 500000.0) < 1e-3 and abs(selected_rows[0]["y"] - 6000000.0) < 1e-3
            if selected_rows
            else False
        )

        passed_check6 = selected_count_ok and is_bh1 and coords_ok
        record_check(
            "spatial_selection_one_bh1",
            passed_check6,
            {
                "selected_count": len(selected_rows),
                "selected_rows": selected_rows,
                "expected_bhid": "BH1",
            },
        )
    except Exception as exc:
        record_check("spatial_selection_one_bh1", False, {}, error=str(exc))

    # -------------------------------------------------------------------------
    # Check 7: Source points preservation (must still be 3 points)
    # -------------------------------------------------------------------------
    try:
        source_ids: List[str] = []
        with arcpy_module.da.SearchCursor(boreholes_fc, ["BH_ID"]) as cur:
            for r in cur:
                source_ids.append(r[0])

        source_count = len(source_ids)
        source_preserved = (source_count == 3) and set(source_ids) == {"BH1", "BH2", "BH3"}

        record_check(
            "source_points_preserved_count",
            source_preserved,
            {
                "source_count": source_count,
                "source_ids": source_ids,
                "expected_ids": ["BH1", "BH2", "BH3"],
            },
        )
    except Exception as exc:
        record_check("source_points_preserved_count", False, {}, error=str(exc))

    # Summarize verification
    all_passed = all(c["passed"] for c in checks)
    report = {
        "status": "passed" if all_passed else "failed",
        "total_checks": len(checks),
        "passed_checks": sum(1 for c in checks if c["passed"]),
        "failed_checks": sum(1 for c in checks if not c["passed"]),
        "report_path": str(report_path),
        "checks": checks,
    }

    with report_path.open("x", encoding="utf-8") as handle:
        json.dump(report, handle, indent=2, ensure_ascii=False)
    if not all_passed:
        raise AssertionError("Data management verification failed; see " + str(report_path))
    return report


RESULT = None
try:
    RESULT = verify_outputs(TASK, arcpy)
except Exception as _e:
    if RESULT is None:
        RESULT = {
            "status": "failed",
            "error": str(_e),
            "traceback": traceback.format_exc(),
        }
    raise
