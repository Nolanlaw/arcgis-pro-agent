"""Data management recipe: geodatabase schema, domains, subtypes, relationships, joins, and selections.

Executes under worker.script in ArcGIS Pro / ArcPy with init_globals={"TASK": request, "arcpy": arcpy}.
Accepts globals when run via runpy.run_path or direct module import.
"""
from __future__ import annotations

import json
from pathlib import Path
import sys
import traceback
from typing import Any, Dict, List

# Interoperability: resolve TASK and arcpy from globals or fallbacks
if "arcpy" not in globals():
    try:
        import arcpy  # type: ignore
    except ImportError as e:
        arcpy = None

if "TASK" not in globals():
    # Fallback to sys.argv[1] as JSON string or config file if executed outside worker.script
    if len(sys.argv) > 1:
        try:
            arg = sys.argv[1]
            TASK = json.loads(arg) if arg.startswith("{") else json.loads(Path(arg).read_text(encoding="utf-8"))
        except Exception:
            TASK = {}
    else:
        TASK = {}


def run_recipe(task: Dict[str, Any], arcpy_module: Any) -> Dict[str, Any]:
    """Execute complete data management workflow and return execution summary."""
    if arcpy_module is None:
        raise RuntimeError("arcpy module is required but could not be imported")

    # 1. Output directory setup
    output_path_str = task.get("outputPath") or task.get("output_path")
    if not output_path_str:
        raise ValueError("TASK['outputPath'] must be provided and non-empty")

    output_dir = Path(output_path_str).resolve()
    output_dir.mkdir(parents=True, exist_ok=False)
    report_json_path = output_dir / "report.json"

    # Execution tracking facts
    facts: Dict[str, Any] = {
        "status": "in_progress",
        "output_dir": str(output_dir),
        "steps_completed": [],
        "artifacts": {},
    }

    try:
        arcpy_module.env.overwriteOutput = False

        # 2. Coordinate System: EPSG 26909 (NAD83 / UTM Zone 9N, metres)
        spatial_ref = arcpy_module.SpatialReference(26909)
        facts["spatial_reference"] = {
            "wkid": 26909,
            "name": spatial_ref.name,
            "linear_unit": spatial_ref.linearUnitName,
        }

        # 3. Create primary File Geodatabase
        gdb_name = "data.gdb"
        arcpy_module.management.CreateFileGDB(out_folder_path=str(output_dir), out_name=gdb_name)
        gdb_path = str(output_dir / gdb_name)
        facts["artifacts"]["gdb"] = gdb_path
        facts["steps_completed"].append("create_file_gdb")

        # 4. Create coded value domain: Quality (SHORT, 1: Good, 2: Review)
        domain_name = "Quality"
        arcpy_module.management.CreateDomain(
            in_workspace=gdb_path,
            domain_name=domain_name,
            domain_description="Borehole data quality indicator",
            field_type="SHORT",
            domain_type="CODED",
        )
        arcpy_module.management.AddCodedValueToDomain(
            in_workspace=gdb_path,
            domain_name=domain_name,
            code=1,
            code_description="Good",
        )
        arcpy_module.management.AddCodedValueToDomain(
            in_workspace=gdb_path,
            domain_name=domain_name,
            code=2,
            code_description="Review",
        )
        facts["steps_completed"].append("create_coded_domain")

        # 5. Create synthetic Borehole Point feature class
        fc_name = "boreholes"
        fc_path = str(Path(gdb_path) / fc_name)
        arcpy_module.management.CreateFeatureclass(
            out_path=gdb_path,
            out_name=fc_name,
            geometry_type="POINT",
            spatial_reference=spatial_ref,
        )
        arcpy_module.management.AddField(in_table=fc_path, field_name="BH_ID", field_type="TEXT", field_length=20)
        arcpy_module.management.AddField(in_table=fc_path, field_name="kind", field_type="SHORT")
        arcpy_module.management.AddField(in_table=fc_path, field_name="quality", field_type="SHORT")
        arcpy_module.management.AddField(in_table=fc_path, field_name="value", field_type="DOUBLE")

        # Bind domain to field 'quality'
        arcpy_module.management.AssignDomainToField(
            in_table=fc_path,
            field_name="quality",
            domain_name=domain_name,
        )

        # Configure subtypes on 'kind' (1: Borehole, 2: Well), default code 1
        arcpy_module.management.SetSubtypeField(in_table=fc_path, field="kind")
        arcpy_module.management.AddSubtype(in_table=fc_path, subtype_code=1, subtype_description="Borehole")
        arcpy_module.management.AddSubtype(in_table=fc_path, subtype_code=2, subtype_description="Well")
        arcpy_module.management.SetDefaultSubtype(in_table=fc_path, subtype_code=1)
        facts["steps_completed"].append("configure_schema_domains_subtypes")

        # Insert 3 synthetic borehole points:
        # BH1 (500000, 6000000): kind=1 (Borehole), quality=1 (Good), value=10.0
        # BH2 (500100, 6000000): kind=1 (Borehole), quality=1 (Good), value=20.0
        # BH3 (500200, 6000000): kind=2 (Well), quality=2 (Review), value=30.0
        points_data = [
            ((500000.0, 6000000.0), "BH1", 1, 1, 10.0),
            ((500100.0, 6000000.0), "BH2", 1, 1, 20.0),
            ((500200.0, 6000000.0), "BH3", 2, 2, 30.0),
        ]
        with arcpy_module.da.InsertCursor(fc_path, ["SHAPE@XY", "BH_ID", "kind", "quality", "value"]) as cur:
            for row in points_data:
                cur.insertRow(row)
        facts["artifacts"]["boreholes"] = fc_path
        facts["steps_completed"].append("insert_boreholes")

        # 6. Create 6 related interval rows (2 per BH_ID) in a standalone table
        intervals_name = "intervals"
        intervals_path = str(Path(gdb_path) / intervals_name)
        arcpy_module.management.CreateTable(out_path=gdb_path, out_name=intervals_name)
        arcpy_module.management.AddField(in_table=intervals_path, field_name="BH_ID", field_type="TEXT", field_length=20)
        arcpy_module.management.AddField(in_table=intervals_path, field_name="from_depth", field_type="DOUBLE")
        arcpy_module.management.AddField(in_table=intervals_path, field_name="to_depth", field_type="DOUBLE")
        arcpy_module.management.AddField(in_table=intervals_path, field_name="lithology", field_type="TEXT", field_length=50)

        intervals_data = [
            ("BH1", 0.0, 15.0, "Sandstone"),
            ("BH1", 15.0, 30.0, "Shale"),
            ("BH2", 0.0, 12.0, "Gravel"),
            ("BH2", 12.0, 25.0, "Siltstone"),
            ("BH3", 0.0, 20.0, "Clay"),
            ("BH3", 20.0, 45.0, "Basalt"),
        ]
        with arcpy_module.da.InsertCursor(intervals_path, ["BH_ID", "from_depth", "to_depth", "lithology"]) as cur:
            for row in intervals_data:
                cur.insertRow(row)
        facts["artifacts"]["intervals"] = intervals_path
        facts["steps_completed"].append("insert_intervals")

        # Add attribute index on BH_ID for origin and destination
        arcpy_module.management.AddIndex(in_table=fc_path, fields="BH_ID", index_name="idx_boreholes_bhid")
        arcpy_module.management.AddIndex(in_table=intervals_path, fields="BH_ID", index_name="idx_intervals_bhid")
        facts["steps_completed"].append("add_id_indexes")

        # Create simple ONE_TO_MANY relationship class
        rel_name = "bh_to_intervals"
        rel_path = str(Path(gdb_path) / rel_name)
        arcpy_module.management.CreateRelationshipClass(
            origin_table=fc_path,
            destination_table=intervals_path,
            out_relationship_class=rel_path,
            relationship_type="SIMPLE",
            forward_label="Intervals",
            backward_label="Borehole",
            message_direction="FORWARD",
            cardinality="ONE_TO_MANY",
            attributed="NONE",
            origin_primary_key="BH_ID",
            origin_foreign_key="BH_ID",
        )
        facts["artifacts"]["relationship_class"] = rel_path
        facts["steps_completed"].append("create_relationship_class")

        # 7. Create separate two-row lookup table (BH1 grade5 / BH2 grade8)
        lookup_name = "grades_lookup"
        lookup_path = str(Path(gdb_path) / lookup_name)
        arcpy_module.management.CreateTable(out_path=gdb_path, out_name=lookup_name)
        arcpy_module.management.AddField(in_table=lookup_path, field_name="BH_ID", field_type="TEXT", field_length=20)
        arcpy_module.management.AddField(in_table=lookup_path, field_name="grade", field_type="DOUBLE")
        with arcpy_module.da.InsertCursor(lookup_path, ["BH_ID", "grade"]) as cur:
            cur.insertRow(["BH1", 5.0])
            cur.insertRow(["BH2", 8.0])
        facts["artifacts"]["grades_lookup"] = lookup_path
        facts["steps_completed"].append("create_lookup_table")

        # 8. Filter layer with explicit definition query kind = 1, AddJoin KEEP_COMMON, CopyFeatures to joined.gdb
        joined_gdb_name = "joined.gdb"
        arcpy_module.management.CreateFileGDB(out_folder_path=str(output_dir), out_name=joined_gdb_name)
        joined_gdb_path = str(output_dir / joined_gdb_name)
        facts["artifacts"]["joined_gdb"] = joined_gdb_path

        layer_name = "boreholes_kind1_lyr"
        arcpy_module.management.MakeFeatureLayer(
            in_features=fc_path,
            out_layer=layer_name,
            where_clause="kind = 1",
        )

        arcpy_module.management.AddJoin(
            in_layer_or_view=layer_name,
            in_field="BH_ID",
            join_table=lookup_path,
            join_field="BH_ID",
            join_type="KEEP_COMMON",
        )

        joined_fc_name = "joined_boreholes"
        joined_fc_path = str(Path(joined_gdb_path) / joined_fc_name)
        arcpy_module.management.CopyFeatures(
            in_features=layer_name,
            out_feature_class=joined_fc_path,
        )
        facts["artifacts"]["joined_boreholes"] = joined_fc_path

        # RemoveJoin to restore layer definition query cleanly
        arcpy_module.management.RemoveJoin(in_layer_or_view=layer_name)
        facts["steps_completed"].append("definition_query_join_and_copy")

        # 9. Small owned polygon around BH1 (500000, 6000000), SelectLayerByLocation, CopyFeatures to one point
        poly_name = "aoi_polygon"
        poly_path = str(Path(gdb_path) / poly_name)
        arcpy_module.management.CreateFeatureclass(
            out_path=gdb_path,
            out_name=poly_name,
            geometry_type="POLYGON",
            spatial_reference=spatial_ref,
        )
        arcpy_module.management.AddField(in_table=poly_path, field_name="name", field_type="TEXT", field_length=50)

        # Polygon 20m x 20m bounding BH1 only (BH2 is 100m away, BH3 is 200m away)
        ring = arcpy_module.Array([
            arcpy_module.Point(499990.0, 5999990.0),
            arcpy_module.Point(500010.0, 5999990.0),
            arcpy_module.Point(500010.0, 6000010.0),
            arcpy_module.Point(499990.0, 6000010.0),
            arcpy_module.Point(499990.0, 5999990.0),
        ])
        poly_geom = arcpy_module.Polygon(ring, spatial_ref)
        with arcpy_module.da.InsertCursor(poly_path, ["SHAPE@", "name"]) as cur:
            cur.insertRow([poly_geom, "BH1_AOI"])
        facts["artifacts"]["aoi_polygon"] = poly_path

        # SelectLayerByLocation on the filtered layer (currently kind=1)
        arcpy_module.management.SelectLayerByLocation(
            in_layer=layer_name,
            overlap_type="INTERSECT",
            select_features=poly_path,
            selection_type="NEW_SELECTION",
        )

        selected_fc_name = "selected_bh1"
        selected_fc_path = str(Path(gdb_path) / selected_fc_name)
        arcpy_module.management.CopyFeatures(
            in_features=layer_name,
            out_feature_class=selected_fc_path,
        )
        facts["artifacts"]["selected_bh1"] = selected_fc_path

        # Clear selection and cleanup temporary layer
        arcpy_module.management.SelectLayerByAttribute(in_layer_or_view=layer_name, selection_type="CLEAR_SELECTION")
        arcpy_module.management.Delete(in_data=layer_name)
        facts["steps_completed"].append("spatial_selection_and_copy")

        # 10. Independently verify source points count remains exactly 3
        source_count = int(arcpy_module.management.GetCount(fc_path)[0])
        facts["source_points_count"] = source_count
        if source_count != 3:
            raise RuntimeError(f"Expected 3 source points preserved, found {source_count}")
        facts["steps_completed"].append("preserve_source_points")

        facts["status"] = "succeeded"
        return facts

    except Exception as exc:
        facts["status"] = "failed"
        facts["error"] = str(exc)
        facts["traceback"] = traceback.format_exc()
        raise
    finally:
        # Guarantee persistence of partial or full execution facts
        try:
            report_json_path.write_text(json.dumps(facts, indent=2, ensure_ascii=False), encoding="utf-8")
        except Exception:
            pass


# Execute if TASK is configured
RESULT = None
OUTPUTS: List[str] = []

try:
    RESULT = run_recipe(TASK, arcpy)
    if isinstance(RESULT, dict) and "artifacts" in RESULT:
        OUTPUTS = list(RESULT["artifacts"].values())
except Exception as _e:
    if RESULT is None:
        RESULT = {
            "status": "failed",
            "error": str(_e),
            "traceback": traceback.format_exc(),
        }
    raise
