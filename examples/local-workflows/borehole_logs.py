"""Synthetic borehole logging, interval segmentation and compositing workflow.
Run via worker.script with a NEW TASK.outputPath. No original business data are inputs.
Fulfils B010: multi-attribute boundaries, length-weighted composites, missing values and screen intervals.
"""
import json
import math
import sys
from pathlib import Path

# Reuse drillhole trajectory/interpolation contract from src
src_dir = str(Path(__file__).resolve().parents[2] / "src")
if src_dir not in sys.path:
    sys.path.insert(0, src_dir)

from drillhole_reuse.trajectory import desurvey

out = Path(TASK["outputPath"]).resolve()
out.mkdir(parents=True, exist_ok=False)

arcpy.env.overwriteOutput = False
arcpy.env.parallelProcessingFactor = "1"

gdb_name = "borehole_logs.gdb"
gdb = str(out / gdb_name)
arcpy.management.CreateFileGDB(str(out), gdb_name)
sr = arcpy.SpatialReference(26909)


def create_fc(name, geometry_type="POLYLINE"):
    p = str(Path(gdb) / name)
    arcpy.management.CreateFeatureclass(
        gdb, name, geometry_type, has_z="ENABLED", has_m="ENABLED", spatial_reference=sr
    )
    return p


def create_tbl(name):
    p = str(Path(gdb) / name)
    arcpy.management.CreateTable(gdb, name)
    return p


def add_fields(dataset, field_defs):
    for field_name, field_type in field_defs:
        length = 64 if field_type == "TEXT" else None
        arcpy.management.AddField(dataset, field_name, field_type, field_length=length)


# -------------------------------------------------------------------------
# 1. Synthetic Deviated Borehole Definition & Trajectory
# -------------------------------------------------------------------------
hole_id = "BH01"
collar = {"hole_id": hole_id, "x": 500000.0, "y": 4000000.0, "z": 200.0, "max_depth": 28.0}
stations = [
    {"depth": 0.0, "dip": -90.0, "azimuth": 0.0},
    {"depth": 14.0, "dip": -75.0, "azimuth": 45.0},
    {"depth": 28.0, "dip": -60.0, "azimuth": 45.0},
]
collar_model = {**collar, "hole_path": "CURVED"}

# Collars feature class (POINT Z, M)
collars_fc = create_fc("collars", "POINT")
add_fields(
    collars_fc,
    [
        ("hole_id", "TEXT"),
        ("x", "DOUBLE"),
        ("y", "DOUBLE"),
        ("z", "DOUBLE"),
        ("max_depth", "DOUBLE"),
    ],
)
with arcpy.da.InsertCursor(collars_fc, ["SHAPE@", "hole_id", "x", "y", "z", "max_depth"]) as cur:
    cur.insertRow(
        [
            arcpy.PointGeometry(
                arcpy.Point(collar["x"], collar["y"], collar["z"], 0.0), sr, True, True
            ),
            collar["hole_id"],
            collar["x"],
            collar["y"],
            collar["z"],
            collar["max_depth"],
        ]
    )

# Trace feature class (POLYLINE Z, M)
trace_steps = sorted(
    {
        0.0,
        collar["max_depth"],
        *(i * 1.0 for i in range(int(collar["max_depth"]) + 1)),
        *(s["depth"] for s in stations),
    }
)
trace_pts = [
    arcpy.Point(*desurvey(collar_model, stations, d)[:3], d) for d in trace_steps
]
traces_fc = create_fc("traces", "POLYLINE")
add_fields(
    traces_fc,
    [("hole_id", "TEXT"), ("max_depth", "DOUBLE"), ("plan_length_2d", "DOUBLE"), ("sampled_length_3d", "DOUBLE")],
)
with arcpy.da.InsertCursor(traces_fc, ["SHAPE@", "hole_id", "max_depth", "plan_length_2d", "sampled_length_3d"]) as cur:
    geom = arcpy.Polyline(arcpy.Array(trace_pts), sr, True, True)
    cur.insertRow([geom, hole_id, collar["max_depth"], geom.length, geom.length3D])


def make_interval_geometry(start_m, end_m, intermediate_step=1.0):
    """Build a 3D Z/M polyline along the deviated trajectory between start_m and end_m."""
    depths = sorted(
        {
            start_m,
            end_m,
            *(
                d
                for d in trace_steps
                if start_m < d < end_m
            ),
            *(
                start_m + i * intermediate_step
                for i in range(int((end_m - start_m) / intermediate_step) + 1)
                if start_m < start_m + i * intermediate_step < end_m
            ),
        }
    )
    pts = [arcpy.Point(*desurvey(collar_model, stations, d)[:3], d) for d in depths]
    return arcpy.Polyline(arcpy.Array(pts), sr, True, True)


# -------------------------------------------------------------------------
# 2. Source Synthetic Observations: Assays, Lithology, Screens, Water Level
# -------------------------------------------------------------------------
raw_assay_data = [
    {"from_m": 0.0, "to_m": 4.0, "sample_id": "SMP-01", "au_ppm": 2.0},
    {"from_m": 4.0, "to_m": 10.0, "sample_id": "SMP-02", "au_ppm": 8.0},
    # Gap [10.0, 13.0) un-sampled / missing from assays
    {"from_m": 13.0, "to_m": 18.0, "sample_id": "SMP-03", "au_ppm": 5.0},
    {"from_m": 18.0, "to_m": 23.0, "sample_id": "SMP-04", "au_ppm": None},  # explicit missing
    {"from_m": 23.0, "to_m": 28.0, "sample_id": "SMP-05", "au_ppm": 4.0},
]

raw_lith_data = [
    {"from_m": 0.0, "to_m": 6.0, "lithology": "Overburden", "description": "Alluvium and unconsolidated soil"},
    {"from_m": 6.0, "to_m": 14.0, "lithology": "Sandstone", "description": "Quartzose fine-to-medium sandstone"},
    {"from_m": 14.0, "to_m": 22.0, "lithology": "Shale", "description": "Laminated carbonaceous shale"},
    {"from_m": 22.0, "to_m": 28.0, "lithology": "Basalt", "description": "Dense vesicular basalt"},
]

raw_screen_data = [
    {
        "screen_id": "SCR-01",
        "from_m": 12.0,
        "to_m": 16.0,
        "screen_type": "Continuous Slot",
        "slot_size_mm": 0.5,
        "diameter_mm": 100.0,
    },
    {
        "screen_id": "SCR-02",
        "from_m": 24.0,
        "to_m": 27.0,
        "screen_type": "Bridge Slot",
        "slot_size_mm": 1.0,
        "diameter_mm": 100.0,
    },
]

raw_water_data = [
    {"event_type": "Water Strike", "measured_depth_m": 8.5, "remarks": "First water ingress encountered"},
    {"event_type": "Static Water Level", "measured_depth_m": 7.2, "remarks": "Equilibrated static water table"},
]

# Assays Table and Feature Class
raw_assays_tbl = create_tbl("raw_assays")
add_fields(
    raw_assays_tbl,
    [
        ("hole_id", "TEXT"),
        ("from_m", "DOUBLE"),
        ("to_m", "DOUBLE"),
        ("length_m", "DOUBLE"),
        ("sample_id", "TEXT"),
        ("au_ppm", "DOUBLE"),
    ],
)
with arcpy.da.InsertCursor(
    raw_assays_tbl, ["hole_id", "from_m", "to_m", "length_m", "sample_id", "au_ppm"]
) as cur:
    for a in raw_assay_data:
        cur.insertRow(
            [hole_id, a["from_m"], a["to_m"], a["to_m"] - a["from_m"], a["sample_id"], a["au_ppm"]]
        )

assay_fc = create_fc("assay_intervals", "POLYLINE")
add_fields(
    assay_fc,
    [
        ("hole_id", "TEXT"),
        ("from_m", "DOUBLE"),
        ("to_m", "DOUBLE"),
        ("length_m", "DOUBLE"),
        ("sample_id", "TEXT"),
        ("au_ppm", "DOUBLE"),
        ("from_tvd", "DOUBLE"),
        ("to_tvd", "DOUBLE"),
    ],
)
with arcpy.da.InsertCursor(
    assay_fc,
    [
        "SHAPE@",
        "hole_id",
        "from_m",
        "to_m",
        "length_m",
        "sample_id",
        "au_ppm",
        "from_tvd",
        "to_tvd",
    ],
) as cur:
    for a in raw_assay_data:
        geom = make_interval_geometry(a["from_m"], a["to_m"])
        p_f = desurvey(collar_model, stations, a["from_m"])
        p_t = desurvey(collar_model, stations, a["to_m"])
        cur.insertRow(
            [
                geom,
                hole_id,
                a["from_m"],
                a["to_m"],
                a["to_m"] - a["from_m"],
                a["sample_id"],
                a["au_ppm"],
                collar["z"] - p_f[2],
                collar["z"] - p_t[2],
            ]
        )

# Lithology Table and Feature Class
raw_lith_tbl = create_tbl("raw_lithology")
add_fields(
    raw_lith_tbl,
    [
        ("hole_id", "TEXT"),
        ("from_m", "DOUBLE"),
        ("to_m", "DOUBLE"),
        ("length_m", "DOUBLE"),
        ("lithology", "TEXT"),
        ("description", "TEXT"),
    ],
)
with arcpy.da.InsertCursor(
    raw_lith_tbl, ["hole_id", "from_m", "to_m", "length_m", "lithology", "description"]
) as cur:
    for l in raw_lith_data:
        cur.insertRow(
            [hole_id, l["from_m"], l["to_m"], l["to_m"] - l["from_m"], l["lithology"], l["description"]]
        )

lith_fc = create_fc("lithology_intervals", "POLYLINE")
add_fields(
    lith_fc,
    [
        ("hole_id", "TEXT"),
        ("from_m", "DOUBLE"),
        ("to_m", "DOUBLE"),
        ("length_m", "DOUBLE"),
        ("lithology", "TEXT"),
        ("from_tvd", "DOUBLE"),
        ("to_tvd", "DOUBLE"),
    ],
)
with arcpy.da.InsertCursor(
    lith_fc,
    [
        "SHAPE@",
        "hole_id",
        "from_m",
        "to_m",
        "length_m",
        "lithology",
        "from_tvd",
        "to_tvd",
    ],
) as cur:
    for l in raw_lith_data:
        geom = make_interval_geometry(l["from_m"], l["to_m"])
        p_f = desurvey(collar_model, stations, l["from_m"])
        p_t = desurvey(collar_model, stations, l["to_m"])
        cur.insertRow(
            [
                geom,
                hole_id,
                l["from_m"],
                l["to_m"],
                l["to_m"] - l["from_m"],
                l["lithology"],
                collar["z"] - p_f[2],
                collar["z"] - p_t[2],
            ]
        )

# Screens Table and Feature Class
raw_screens_tbl = create_tbl("raw_screens")
add_fields(
    raw_screens_tbl,
    [
        ("hole_id", "TEXT"),
        ("screen_id", "TEXT"),
        ("from_m", "DOUBLE"),
        ("to_m", "DOUBLE"),
        ("length_m", "DOUBLE"),
        ("screen_type", "TEXT"),
        ("slot_size_mm", "DOUBLE"),
        ("diameter_mm", "DOUBLE"),
    ],
)
with arcpy.da.InsertCursor(
    raw_screens_tbl,
    [
        "hole_id",
        "screen_id",
        "from_m",
        "to_m",
        "length_m",
        "screen_type",
        "slot_size_mm",
        "diameter_mm",
    ],
) as cur:
    for s in raw_screen_data:
        cur.insertRow(
            [
                hole_id,
                s["screen_id"],
                s["from_m"],
                s["to_m"],
                s["to_m"] - s["from_m"],
                s["screen_type"],
                s["slot_size_mm"],
                s["diameter_mm"],
            ]
        )

screen_fc = create_fc("screen_intervals", "POLYLINE")
add_fields(
    screen_fc,
    [
        ("hole_id", "TEXT"),
        ("screen_id", "TEXT"),
        ("from_m", "DOUBLE"),
        ("to_m", "DOUBLE"),
        ("length_m", "DOUBLE"),
        ("screen_type", "TEXT"),
        ("slot_size_mm", "DOUBLE"),
        ("from_tvd", "DOUBLE"),
        ("to_tvd", "DOUBLE"),
    ],
)
with arcpy.da.InsertCursor(
    screen_fc,
    [
        "SHAPE@",
        "hole_id",
        "screen_id",
        "from_m",
        "to_m",
        "length_m",
        "screen_type",
        "slot_size_mm",
        "from_tvd",
        "to_tvd",
    ],
) as cur:
    for s in raw_screen_data:
        geom = make_interval_geometry(s["from_m"], s["to_m"])
        p_f = desurvey(collar_model, stations, s["from_m"])
        p_t = desurvey(collar_model, stations, s["to_m"])
        cur.insertRow(
            [
                geom,
                hole_id,
                s["screen_id"],
                s["from_m"],
                s["to_m"],
                s["to_m"] - s["from_m"],
                s["screen_type"],
                s["slot_size_mm"],
                collar["z"] - p_f[2],
                collar["z"] - p_t[2],
            ]
        )

# Water Levels Table
water_tbl = create_tbl("water_levels")
add_fields(
    water_tbl,
    [
        ("hole_id", "TEXT"),
        ("event_type", "TEXT"),
        ("measured_depth_m", "DOUBLE"),
        ("tvd_m", "DOUBLE"),
        ("elevation_z", "DOUBLE"),
        ("remarks", "TEXT"),
    ],
)
with arcpy.da.InsertCursor(
    water_tbl,
    [
        "hole_id",
        "event_type",
        "measured_depth_m",
        "tvd_m",
        "elevation_z",
        "remarks",
    ],
) as cur:
    for w in raw_water_data:
        pos = desurvey(collar_model, stations, w["measured_depth_m"])
        cur.insertRow(
            [
                hole_id,
                w["event_type"],
                w["measured_depth_m"],
                collar["z"] - pos[2],
                pos[2],
                w["remarks"],
            ]
        )

# Continuous Downhole Geophysical Log Samples (1m step)
continuous_tbl = create_tbl("continuous_log_records")
continuous_fc = create_fc("continuous_logs", "POINT")
log_fields = [
    ("hole_id", "TEXT"),
    ("depth_m", "DOUBLE"),
    ("tvd_m", "DOUBLE"),
    ("gamma_api", "DOUBLE"),
    ("resistivity_ohm_m", "DOUBLE"),
    ("caliper_mm", "DOUBLE"),
    ("sensor_status", "TEXT"),
]
add_fields(continuous_tbl, log_fields)
add_fields(continuous_fc, log_fields)

continuous_samples = []
for d in range(1, int(collar["max_depth"])):
    depth_val = float(d)
    pos = desurvey(collar_model, stations, depth_val)
    tvd_val = collar["z"] - pos[2]
    # At depth 18.0: explicit sensor dropout / missing measurement
    if math.isclose(depth_val, 18.0, abs_tol=1e-5):
        sample = {
            "depth_m": depth_val,
            "tvd_m": tvd_val,
            "gamma_api": None,
            "resistivity_ohm_m": None,
            "caliper_mm": None,
            "sensor_status": "DROPOUT_MISSING",
            "pos": pos,
        }
    else:
        # Realistic lithology-dependent log values
        if depth_val < 6.0:
            gamma, res = 45.0 + 2.0 * math.sin(depth_val), 25.0
        elif depth_val < 14.0:
            gamma, res = 22.0 + 1.5 * math.sin(depth_val), 120.0
        elif depth_val < 22.0:
            gamma, res = 105.0 + 3.0 * math.cos(depth_val), 15.0
        else:
            gamma, res = 18.0 + 1.0 * math.sin(depth_val), 340.0
        sample = {
            "depth_m": depth_val,
            "tvd_m": tvd_val,
            "gamma_api": round(gamma, 2),
            "resistivity_ohm_m": round(res, 2),
            "caliper_mm": 114.3,
            "sensor_status": "VALID",
            "pos": pos,
        }
    continuous_samples.append(sample)

with arcpy.da.InsertCursor(
    continuous_tbl,
    [
        "hole_id",
        "depth_m",
        "tvd_m",
        "gamma_api",
        "resistivity_ohm_m",
        "caliper_mm",
        "sensor_status",
    ],
) as cur:
    for s in continuous_samples:
        cur.insertRow(
            [
                hole_id,
                s["depth_m"],
                s["tvd_m"],
                s["gamma_api"],
                s["resistivity_ohm_m"],
                s["caliper_mm"],
                s["sensor_status"],
            ]
        )

with arcpy.da.InsertCursor(
    continuous_fc,
    [
        "SHAPE@",
        "hole_id",
        "depth_m",
        "tvd_m",
        "gamma_api",
        "resistivity_ohm_m",
        "caliper_mm",
        "sensor_status",
    ],
) as cur:
    for s in continuous_samples:
        pt_geom = arcpy.PointGeometry(
            arcpy.Point(s["pos"][0], s["pos"][1], s["pos"][2], s["depth_m"]), sr, True, True
        )
        cur.insertRow(
            [
                pt_geom,
                hole_id,
                s["depth_m"],
                s["tvd_m"],
                s["gamma_api"],
                s["resistivity_ohm_m"],
                s["caliper_mm"],
                s["sensor_status"],
            ]
        )

# -------------------------------------------------------------------------
# 3. Multi-Attribute Interval Boundary Union & Atomic Segmentation
# -------------------------------------------------------------------------
static_water_level = 7.2
raw_cuts = {0.0, collar["max_depth"], static_water_level}
for a in raw_assay_data:
    raw_cuts.update([a["from_m"], a["to_m"]])
for l in raw_lith_data:
    raw_cuts.update([l["from_m"], l["to_m"]])
for s in raw_screen_data:
    raw_cuts.update([s["from_m"], s["to_m"]])

cuts = sorted(round(c, 4) for c in raw_cuts)

segmented_fc = create_fc("segmented_intervals", "POLYLINE")
add_fields(
    segmented_fc,
    [
        ("segment_id", "TEXT"),
        ("hole_id", "TEXT"),
        ("from_m", "DOUBLE"),
        ("to_m", "DOUBLE"),
        ("length_m", "DOUBLE"),
        ("from_tvd", "DOUBLE"),
        ("to_tvd", "DOUBLE"),
        ("from_z", "DOUBLE"),
        ("to_z", "DOUBLE"),
        ("lithology", "TEXT"),
        ("assay_sample_id", "TEXT"),
        ("assay_au_ppm", "DOUBLE"),
        ("is_screen", "SHORT"),
        ("screen_id", "TEXT"),
        ("below_water_table", "SHORT"),
        ("water_zone", "TEXT"),
    ],
)

segments_summary = []
with arcpy.da.InsertCursor(
    segmented_fc,
    [
        "SHAPE@",
        "segment_id",
        "hole_id",
        "from_m",
        "to_m",
        "length_m",
        "from_tvd",
        "to_tvd",
        "from_z",
        "to_z",
        "lithology",
        "assay_sample_id",
        "assay_au_ppm",
        "is_screen",
        "screen_id",
        "below_water_table",
        "water_zone",
    ],
) as cur:
    for idx in range(len(cuts) - 1):
        f_m, t_m = cuts[idx], cuts[idx + 1]
        seg_len = round(t_m - f_m, 4)
        seg_id = f"SEG_{idx + 1:02d}"
        m_mid = (f_m + t_m) / 2.0

        # Match lithology
        lith_match = next((l["lithology"] for l in raw_lith_data if l["from_m"] <= m_mid < l["to_m"]), None)

        # Match assay
        assay_match = next((a for a in raw_assay_data if a["from_m"] <= m_mid < a["to_m"]), None)
        sample_id = assay_match["sample_id"] if assay_match else None
        au_val = assay_match["au_ppm"] if assay_match else None

        # Match screen
        screen_match = next((s for s in raw_screen_data if s["from_m"] <= m_mid < s["to_m"]), None)
        is_scr = 1 if screen_match else 0
        scr_id = screen_match["screen_id"] if screen_match else None

        # Water table
        below_wt = 1 if m_mid >= static_water_level else 0
        w_zone = "SATURATED" if below_wt else "UNSATURATED"

        # Geometry & 3D / TVD
        geom = make_interval_geometry(f_m, t_m)
        p_f = desurvey(collar_model, stations, f_m)
        p_t = desurvey(collar_model, stations, t_m)
        f_tvd = collar["z"] - p_f[2]
        t_tvd = collar["z"] - p_t[2]

        cur.insertRow(
            [
                geom,
                seg_id,
                hole_id,
                f_m,
                t_m,
                seg_len,
                f_tvd,
                t_tvd,
                p_f[2],
                p_t[2],
                lith_match,
                sample_id,
                au_val,
                is_scr,
                scr_id,
                below_wt,
                w_zone,
            ]
        )
        segments_summary.append(
            {
                "segment_id": seg_id,
                "from_m": f_m,
                "to_m": t_m,
                "lithology": lith_match,
                "assay_grade": au_val,
                "is_screen": bool(is_scr),
                "below_water_table": bool(below_wt),
            }
        )

# -------------------------------------------------------------------------
# 4. Length-Weighted Compositing (5m Regular Bins with Gaps & Partial End)
# -------------------------------------------------------------------------
bin_size = 5.0
composite_bins = []
cur_m = 0.0
bin_idx = 0
max_d = collar["max_depth"]

composites_fc = create_fc("composites_5m", "POLYLINE")
add_fields(
    composites_fc,
    [
        ("hole_id", "TEXT"),
        ("bin_index", "LONG"),
        ("from_m", "DOUBLE"),
        ("to_m", "DOUBLE"),
        ("nominal_length", "DOUBLE"),
        ("actual_length", "DOUBLE"),
        ("valid_support", "DOUBLE"),
        ("gap_length", "DOUBLE"),
        ("missing_length", "DOUBLE"),
        ("nominal_coverage_ratio", "DOUBLE"),
        ("actual_coverage_ratio", "DOUBLE"),
        ("composite_grade", "DOUBLE"),
        ("is_full_coverage", "SHORT"),
        ("is_partial_end", "SHORT"),
        ("has_gap", "SHORT"),
        ("has_missing", "SHORT"),
        ("from_tvd", "DOUBLE"),
        ("to_tvd", "DOUBLE"),
    ],
)

with arcpy.da.InsertCursor(
    composites_fc,
    [
        "SHAPE@",
        "hole_id",
        "bin_index",
        "from_m",
        "to_m",
        "nominal_length",
        "actual_length",
        "valid_support",
        "gap_length",
        "missing_length",
        "nominal_coverage_ratio",
        "actual_coverage_ratio",
        "composite_grade",
        "is_full_coverage",
        "is_partial_end",
        "has_gap",
        "has_missing",
        "from_tvd",
        "to_tvd",
    ],
) as cur:
    while cur_m < max_d:
        nominal_end = cur_m + bin_size
        act_end = min(nominal_end, max_d)
        act_len = act_end - cur_m
        is_partial = 1 if act_end < nominal_end else 0

        valid_support = 0.0
        weighted_sum = 0.0
        missing_len = 0.0

        for a in raw_assay_data:
            ov_start = max(cur_m, a["from_m"])
            ov_end = min(act_end, a["to_m"])
            if ov_end > ov_start:
                ov = ov_end - ov_start
                if a["au_ppm"] is not None:
                    valid_support += ov
                    weighted_sum += ov * a["au_ppm"]
                else:
                    missing_len += ov

        gap_len = max(0.0, round(act_len - (valid_support + missing_len), 6))
        coverage = round(valid_support / bin_size, 4)
        comp_grade = round(weighted_sum / valid_support, 4) if valid_support > 0 else None

        actual_coverage = valid_support / act_len
        full_cov = 1 if math.isclose(valid_support, act_len, abs_tol=1e-6) else 0
        has_g = 1 if gap_len > 1e-6 else 0
        has_m = 1 if missing_len > 1e-6 else 0

        geom = make_interval_geometry(cur_m, act_end)
        p_f = desurvey(collar_model, stations, cur_m)
        p_t = desurvey(collar_model, stations, act_end)
        f_tvd = collar["z"] - p_f[2]
        t_tvd = collar["z"] - p_t[2]

        cur.insertRow(
            [
                geom,
                hole_id,
                bin_idx,
                cur_m,
                act_end,
                bin_size,
                act_len,
                valid_support,
                gap_len,
                missing_len,
                coverage,
                actual_coverage,
                comp_grade,
                full_cov,
                is_partial,
                has_g,
                has_m,
                f_tvd,
                t_tvd,
            ]
        )

        composite_bins.append(
            {
                "bin_index": bin_idx,
                "from_m": cur_m,
                "to_m": act_end,
                "valid_support": valid_support,
                "nominal_coverage_ratio": coverage,
                "actual_coverage_ratio": actual_coverage,
                "composite_grade": comp_grade,
                "is_full_coverage": bool(full_cov),
                "is_partial_end": bool(is_partial),
                "has_gap": bool(has_g),
                "has_missing": bool(has_m),
            }
        )
        cur_m += bin_size
        bin_idx += 1

# -------------------------------------------------------------------------
# 5. Recipe Output Summary
# -------------------------------------------------------------------------
RESULT = {
    "gdb": gdb,
    "hole_id": hole_id,
    "collar": collar,
    "featureClasses": [
        "collars",
        "traces",
        "assay_intervals",
        "lithology_intervals",
        "screen_intervals",
        "continuous_logs",
        "segmented_intervals",
        "composites_5m",
    ],
    "tables": [
        "raw_assays",
        "raw_lithology",
        "raw_screens",
        "water_levels",
        "continuous_log_records",
    ],
    "multiAttributeBoundaries": cuts,
    "segmentCount": len(segments_summary),
    "composites5m": composite_bins,
    "limits": [
        "Synthetic demonstration of multi-attribute borehole log segmentation and length-weighted compositing.",
        "Does not claim field-grade geological interpretation or production assay QA.",
    ],
}

(out / "recipe-result.json").write_text(
    json.dumps(RESULT, ensure_ascii=False, indent=2), encoding="utf-8"
)
OUTPUTS = [str(out)]
