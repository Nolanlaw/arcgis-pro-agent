import json
import os
import shutil
import sys
from pathlib import Path


def main() -> int:
    if len(sys.argv) < 3:
        print("Usage: prepare_hundred_layer_aprx.py <blank_aprx> <output_dir>", file=sys.stderr)
        return 2
    blank_aprx = Path(sys.argv[1]).resolve()
    out_dir = Path(sys.argv[2]).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    gdb_path = out_dir / "hundred_layers.gdb"
    aprx_path = out_dir / "hundred_layers.aprx"

    import arcpy

    arcpy.env.overwriteOutput = True
    if gdb_path.exists():
        shutil.rmtree(gdb_path)
    if aprx_path.exists():
        aprx_path.unlink()

    arcpy.management.CreateFileGDB(str(out_dir), gdb_path.name)
    sr = arcpy.SpatialReference(32650)  # WGS 1984 UTM Zone 50N

    # Primary rich feature class: Parcels (120 polygons with attributes for predicate/spatial/batch/GP tests)
    parcels_fc = str(gdb_path / "Parcels")
    arcpy.management.CreateFeatureclass(str(gdb_path), "Parcels", "POLYGON", spatial_reference=sr)
    arcpy.management.AddField(parcels_fc, "ZONE_CODE", "TEXT", field_length=32)
    arcpy.management.AddField(parcels_fc, "SCORE", "DOUBLE")
    arcpy.management.AddField(parcels_fc, "STATUS", "TEXT", field_length=32)
    arcpy.management.AddField(parcels_fc, "BATCH_TAG", "TEXT", field_length=64)

    zones = ["CORE", "BUFFER", "MINING", "RESERVE"]
    statuses = ["OPEN", "REVIEW", "APPROVED"]
    with arcpy.da.InsertCursor(parcels_fc, ["SHAPE@", "ZONE_CODE", "SCORE", "STATUS", "BATCH_TAG"]) as cur:
        for idx in range(120):
            col = idx % 12
            row = idx // 12
            x0 = 500000.0 + col * 100.0
            y0 = 3500000.0 + row * 100.0
            ring = arcpy.Array([
                arcpy.Point(x0, y0),
                arcpy.Point(x0 + 80.0, y0),
                arcpy.Point(x0 + 80.0, y0 + 80.0),
                arcpy.Point(x0, y0 + 80.0),
                arcpy.Point(x0, y0),
            ])
            poly = arcpy.Polygon(ring, sr)
            cur.insertRow([poly, zones[idx % len(zones)], float((idx + 1) * 2.5), statuses[idx % len(statuses)], "init"])

    # Create 9 additional small feature classes and reference them as 99 layers (total 100 layers in Map)
    bg_fcs = []
    for k in range(1, 10):
        name = f"ContextGroup_{k:02d}"
        fc = str(gdb_path / name)
        arcpy.management.CreateFeatureclass(str(gdb_path), name, "POLYGON", spatial_reference=sr)
        arcpy.management.AddField(fc, "LABEL", "TEXT", field_length=32)
        with arcpy.da.InsertCursor(fc, ["SHAPE@", "LABEL"]) as cur:
            x0 = 500000.0 + (k - 1) * 120.0
            y0 = 3501200.0
            ring = arcpy.Array([
                arcpy.Point(x0, y0),
                arcpy.Point(x0 + 90.0, y0),
                arcpy.Point(x0 + 90.0, y0 + 90.0),
                arcpy.Point(x0, y0 + 90.0),
                arcpy.Point(x0, y0),
            ])
            cur.insertRow([arcpy.Polygon(ring, sr), f"BG_{k:02d}"])
        bg_fcs.append(fc)

    web = {
        "mapOptions": {
            "extent": {
                "xmin": 499900,
                "ymin": 3499900,
                "xmax": 501300,
                "ymax": 3501400,
                "spatialReference": {"wkid": 32650},
            },
            "spatialReference": {"wkid": 32650},
        },
        "operationalLayers": [],
        "baseMap": {"baseMapLayers": []},
        "exportOptions": {"outputSize": [1200, 900], "dpi": 96},
    }
    aprx = arcpy.mp.ConvertWebMapToArcGISProject(json.dumps(web)).ArcGISProject
    m = aprx.listMaps()[0]
    m.name = "LiveProE2EMap"

    # Ensure clean map with 100 real FileGDB feature layers
    for existing in list(m.listLayers()):
        m.removeLayer(existing)

    parcels_lyr = m.addDataFromPath(parcels_fc)
    parcels_lyr.name = "Parcels"

    for i in range(2, 101):
        src_fc = bg_fcs[(i - 2) % len(bg_fcs)]
        lyr = m.addDataFromPath(src_fc)
        lyr.name = f"Layer_{i:03d}"

    aprx.saveACopy(str(aprx_path))
    layer_count = len(m.listLayers())
    del aprx

    print(json.dumps({
        "aprxPath": str(aprx_path),
        "gdbPath": str(gdb_path),
        "parcelsFc": parcels_fc,
        "layerCount": layer_count,
        "parcelsCount": 120,
        "wkid": 32650,
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
