"""Independent physical artifact readback for the three promoted recipes."""

import json
import math
from pathlib import Path


def _read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def _pdf_pages(arcpy, path):
    document = arcpy.mp.PDFDocumentOpen(str(path))
    return document.pageCount


def _verify_atlas(arcpy, out, plan):
    spec = plan["parameters"]
    pages = _read(out / "atlas.json")["pages"]
    expected = {page["id"]: page["title"] for page in spec["pages"]} if "pages" in spec else {
        "thematic" if plan["recipeId"] == "stac-imagery-thematic" else "query": spec["title"]}
    if len(pages) != len(expected) or {row["id"] for row in pages} != set(expected):
        raise ValueError("Atlas manifest is missing declared pages")
    if _pdf_pages(arcpy, out / "atlas.pdf") != len(expected):
        raise ValueError("PDF atlas page count does not match the recipe parameters")
    project = arcpy.mp.ArcGISProject(str(out / "atlas.aprx"))
    for row in pages:
        matches = [layout for layout in project.listLayouts() if layout.name == row["layout"]]
        if len(matches) != 1:
            raise ValueError("Missing or ambiguous native atlas layout")
        layout = matches[0]
        frames = [frame for frame in layout.listElements("MAPFRAME_ELEMENT") if frame.name == spec["mapFrameName"]]
        texts = {elem.name: elem.text for elem in layout.listElements("TEXT_ELEMENT")}
        if len(frames) != 1 or texts.get(spec["titleElement"]) != expected[row["id"]] or (
                texts.get(spec["coordinateElement"]) != row["coordinateStatement"]):
            raise ValueError("Persisted layout labels or map frame do not match the recipe")
        layers = frames[0].map.listLayers()
        sources = {Path(layer.dataSource).resolve() for layer in layers
                   if layer.supports("DATASOURCE") and not layer.isBroken}
        if sources != {Path(path).resolve() for path in row["datasets"]} or _pdf_pages(arcpy, row["pdf"]) != 1:
            raise ValueError("Reopened map references or single-page PDF differ from the declaration")
    return pages


def _drillholes(arcpy, out, pages, spec):
    geometry = _read(out / "trace" / "geometry.json")
    trace = geometry["datasets"]["traces"]
    expected = spec["intake"]["wkid"]
    description = arcpy.Describe(trace)
    if description.spatialReference.factoryCode != expected or not description.hasZ or not description.hasM:
        raise ValueError("Independent drillhole CRS/Z/M readback mismatch")
    counts = {}
    expected_pages = {page["id"]: page for page in spec["pages"]}
    for row in pages:
        projected = _read(Path(row["section"]))
        expected_page = expected_pages[row["id"]]
        if (projected["start"] != expected_page["start"] or projected["end"] != expected_page["end"] or
                projected["halfWidthMetres"] != expected_page["halfWidth"]):
            raise ValueError("Section projection does not match its requested corridor")
        actual = {key: int(arcpy.management.GetCount(value)[0]) for key, value in projected["datasets"].items()}
        if actual != projected["counts"] or not actual["world_segments"] or (
                actual["world_segments"] != actual["section_lines"] + actual["section_points"]):
            raise ValueError("Independent section geometry counts failed")
        counts[row["id"]] = actual
    return {"wkid": expected, "hasZ": True, "hasM": True, "sections": counts}


def _stac(arcpy, out, spec):
    raster = arcpy.Raster(str(out / "thematic.tif"))
    stats = _read(out / "raster-statistics.json")
    bands = stats["bands"]
    if (raster.spatialReference.factoryCode != spec["expectedWkid"] or raster.width != stats["width"] or
            raster.height != stats["height"] or raster.bandCount != len(bands) or any(
                band["validCount"] + band["noDataCount"] != raster.width * raster.height for band in bands)):
        raise ValueError("Independent STAC raster grid/statistics checks failed")
    if not any(band["validCount"] > 0 for band in bands):
        raise ValueError("STAC thematic raster has no valid cells")
    return {"wkid": raster.spatialReference.factoryCode, "cellsPerBand": raster.width * raster.height,
            "bands": raster.bandCount}


def _query(arcpy, out, spec):
    from core.recipe_native import _feature_contract

    metadata = _read(out / "query.json")
    target = str(out / "query.gdb" / "features")
    actual = _feature_contract(arcpy, target, spec["source"]["idFields"])
    if actual != metadata["frozen"] or actual["wkid"] != spec["source"]["wkid"] or int(
            arcpy.management.GetCount(target)[0]) != actual["count"]:
        raise ValueError("Independent query row keys, geometry or field readback mismatch")
    return actual


def verify_recipe(arcpy, out, plan):
    for artifact in plan["outputs"]:
        path = out / artifact["path"]
        if artifact["type"] in ("feature_class", "raster"):
            if not arcpy.Exists(str(path)):
                raise ValueError("Expected GIS artifact is absent: " + artifact["path"])
        elif not path.is_file() or not path.stat().st_size:
            raise ValueError("Expected nonempty artifact is absent: " + artifact["path"])
    pages = _verify_atlas(arcpy, out, plan)
    spec = plan["parameters"]
    verifier = plan["verifier"]
    if verifier == "verify_drillhole_atlas":
        readback = _drillholes(arcpy, out, pages, spec)
    elif verifier == "verify_stac_imagery":
        readback = _stac(arcpy, out, spec)
    elif verifier == "verify_postgis_cartography":
        readback = _query(arcpy, out, spec)
    else:
        raise ValueError("Missing registered independent verifier")
    return {"verifier": verifier, "source": "reopened_native_artifacts", "pdfPages": len(pages), "data": readback}
