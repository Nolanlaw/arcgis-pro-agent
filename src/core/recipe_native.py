"""Native execution of the reviewed flagship recipes. Source projects are read-only."""

import hashlib
import json
import math
from pathlib import Path
import re
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, build_opener


def _json(path, data):
    with path.open("x", encoding="utf-8") as output:
        json.dump(data, output, ensure_ascii=False, indent=2, allow_nan=False)


def _sha(path):
    with Path(path).open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def _one(items, name, kind):
    found = [item for item in items if item.name == name]
    if len(found) != 1:
        raise ValueError(f"Provide one named {kind}: {name}")
    return found[0]


def _layout_frame(layout, spec):
    return _one(layout.listElements("MAPFRAME_ELEMENT"), spec["mapFrameName"], "map frame")


def _layout_texts(layout, spec):
    texts = layout.listElements("TEXT_ELEMENT")
    title = _one(texts, spec["titleElement"], "title element")
    coordinate = _one(texts, spec["coordinateElement"], "coordinate statement element")
    if title.name == coordinate.name:
        raise ValueError("Title and coordinate statement must be distinct text elements")
    return title, coordinate


def _preflight(arcpy, spec, acl):
    if arcpy.ProductInfo() not in ("ArcView", "ArcEditor", "ArcInfo"):
        raise ValueError("ArcGIS Pro Basic or higher must be initialized")
    template_path = acl.check(spec["projectPath"])
    project = arcpy.mp.ArcGISProject(str(template_path))
    layout = _one(project.listLayouts(), spec["layoutName"], "layout")
    _layout_frame(layout, spec)
    _layout_texts(layout, spec)
    return template_path


def _extent(arcpy, frame, layers):
    extents = [frame.getLayerExtent(layer, False, True) for layer in layers]
    xmin, ymin = min(e.XMin for e in extents), min(e.YMin for e in extents)
    xmax, ymax = max(e.XMax for e in extents), max(e.YMax for e in extents)
    if not all(map(math.isfinite, (xmin, ymin, xmax, ymax))):
        raise ValueError("Cannot export a page with an undefined feature extent")
    padding = max(xmax - xmin, ymax - ymin, 1) * 0.04
    return arcpy.Extent(xmin - padding, ymin - padding, xmax + padding, ymax + padding)


def _export_atlas(arcpy, template, out, spec, pages, acl):
    output = out / "atlas.aprx"
    original = arcpy.mp.ArcGISProject(str(template))
    original.saveACopy(str(output))
    del original
    project = arcpy.mp.ArcGISProject(str(output))
    base = _one(project.listLayouts(), spec["layoutName"], "layout")
    book = arcpy.mp.PDFDocumentCreate(str(out / "atlas.pdf"))
    rendered = []
    for page in pages:
        layout = project.copyItem(base, f"Result {page['id']}")
        map_obj = project.createMap(f"Result map {page['id']}", "MAP")
        for layer in map_obj.listLayers():
            map_obj.removeLayer(layer)
        map_obj.spatialReference = arcpy.SpatialReference(page["displayWkid"])
        frame = _layout_frame(layout, spec)
        frame.map = map_obj
        layers = []
        for index, dataset in enumerate(page["datasets"]):
            layer = map_obj.addDataFromPath(str(dataset))
            if index == 0 and spec.get("symbologyPath"):
                symbology = acl.check(spec["symbologyPath"])
                arcpy.management.ApplySymbologyFromLayer(layer, str(symbology))
            layers.append(layer)
        frame.camera.setExtent(_extent(arcpy, frame, layers))
        for legend in layout.listElements("LEGEND_ELEMENT"):
            legend.mapFrame = frame
        title, coordinate = _layout_texts(layout, spec)
        title.text, coordinate.text = page["title"], page["coordinateStatement"]
        pdf = out / f"page-{page['id']}.pdf"
        layout.exportToPDF(str(pdf), resolution=spec["dpi"], embed_fonts=True, georef_info=page["georeferenced"])
        book.appendPages(str(pdf))
        rendered.append({**page, "layout": layout.name, "map": map_obj.name, "pdf": str(pdf)})
    book.saveAndClose()
    project.save()
    _json(out / "atlas.json", {"pages": rendered, "dpi": spec["dpi"], "fontsEmbeddedRequested": True})
    return rendered


def _drillhole_atlas(arcpy, spec, root, out):
    from drillholes import generate_geometry, intake_package
    from sections import build_section

    intake = intake_package(root, {**spec["intake"], "outputPath": str(out / "intake")})
    if intake.get("verification_status") == "failed":
        raise ValueError("Drillhole intake contains unresolved data failures")
    trace = out / "trace"
    generate_geometry(arcpy, root, {**spec["trace"], "receiptPath": str(out / "intake" / "intake_receipt.json"),
                                    "outputPath": str(trace)})
    pages = []
    for page in spec["pages"]:
        section = out / f"section-{page['id']}"
        evidence = build_section(arcpy, root, {**page, "geometryPath": str(trace / "geometry.json"),
                                                "outputPath": str(section)})["section"]
        sources = evidence["datasets"]
        counts = evidence["counts"]
        paths = [sources[name] for name in ("section_lines", "section_points") if counts[name] > 0]
        if not paths:
            raise ValueError(f"Section {page['id']} does not intersect staged drillhole geometry")
        coordinate = evidence["coordinateMetadata"]
        statement = f"Station / elevation (m) | Source EPSG:{coordinate['wkid']} | {coordinate['vertical_datum']} | VE 1"
        pages.append({"id": page["id"], "title": page["title"], "coordinateStatement": statement, "displayWkid": 3857,
                      "georeferenced": False, "datasets": paths, "section": str(section / "section.json")})
    return pages


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _download_asset(href, destination, limit):
    url = urlsplit(href)
    if url.scheme != "https" or not url.hostname or url.username or url.password or url.query or url.fragment:
        raise ValueError("Remote STAC assets require a public HTTPS URL without authentication or parameters")
    with build_opener(_NoRedirect).open(href, timeout=30) as response, destination.open("xb") as output:
        total = 0
        while chunk := response.read(1024 * 1024):
            total += len(chunk)
            if total > limit:
                raise ValueError("STAC asset exceeded its declared byte limit")
            output.write(chunk)


def _stac_atlas(arcpy, spec, root, out, acl):
    from tool_workflows import raster_statistics
    item_path = acl.check(spec["stacItemPath"])
    item = json.loads(item_path.read_text(encoding="utf-8"))
    selected = item.get("assets", {}).get(spec["assetKey"])
    if item.get("type") != "Feature" or not item.get("stac_version") or not item.get("id") or not selected or not selected.get("href"):
        raise ValueError("The STAC Item does not declare the selected asset")
    if spec["asset"]["mode"] == "frozen_local":
        asset = acl.check(spec["asset"]["path"])
    else:
        asset = out / "stac-asset.tif"
        try:
            _download_asset(selected["href"], asset, spec["asset"]["maxBytes"])
        except OSError as exc:
            raise ValueError("The public STAC asset could not be downloaded") from exc
    rft = acl.check(spec["rftPath"])
    target = out / "thematic.tif"
    wkid = spec["expectedWkid"]
    if arcpy.Describe(str(asset)).spatialReference.factoryCode != wkid:
        raise ValueError("STAC asset CRS differs from the recipe contract")
    assets = _sha(asset), _sha(rft)
    arcpy.ia.Apply(arcpy.Raster(str(asset)), str(rft)).save(str(target))
    if arcpy.Describe(str(target)).spatialReference.factoryCode != wkid:
        raise ValueError("The RFT output CRS differs from the recipe contract")
    raster_statistics(arcpy, root, {"inputPath": str(target), "outputPath": str(out / "raster-statistics.json")})
    _json(out / "stac-provenance.json", {"itemId": item["id"], "collection": item.get("collection"),
        "itemSha256": _sha(item_path), "assetKey": spec["assetKey"], "assetSha256": assets[0], "rftSha256": assets[1],
        "sourceMode": spec["asset"]["mode"], "wkid": wkid})
    return [{"id": "thematic", "title": spec["title"], "coordinateStatement": f"STAC item {item['id']} | EPSG:{wkid}",
             "displayWkid": wkid, "georeferenced": True, "datasets": [str(target)]}]


def _identifier(value):
    if not re.fullmatch(r"[a-z_][a-z0-9_]{0,62}", value):
        raise ValueError("Use unambiguous PostgreSQL identifiers")
    return '"' + value + '"'


def _literal(value):
    if type(value) is bool:
        return "TRUE" if value else "FALSE"
    if type(value) in (int, float) and math.isfinite(value):
        return str(value)
    if not isinstance(value, str) or "\x00" in value:
        raise ValueError("Unsupported PostgreSQL filter literal")
    return "E'" + value.replace("\\", "\\\\").replace("'", "''") + "'"


def _select(source):
    columns = ", ".join(map(_identifier, source["columns"]))
    relation = _identifier(source["schema"]) + "." + _identifier(source["relation"])
    terms = [_identifier(item["column"]) + (" IS NULL" if item["value"] is None else " = " + _literal(item["value"]))
             for item in source["filters"]]
    return f"SELECT {columns} FROM {relation}" + (" WHERE " + " AND ".join(terms) if terms else "")


def _feature_contract(arcpy, path, id_fields):
    desc = arcpy.Describe(path)
    fields = {field.name: field.type for field in desc.fields if field.type not in ("OID", "Geometry")}
    if not set(id_fields).issubset(fields):
        raise ValueError("Provide durable user ID fields retained in the frozen output")
    keys = set()
    with arcpy.da.SearchCursor(path, id_fields) as cursor:
        for key in cursor:
            if None in key:
                raise ValueError("Frozen query contains a null stable ID")
            value = json.dumps(key, ensure_ascii=False, default=str, separators=(",", ":"))
            if value in keys:
                raise ValueError("Frozen query contains a duplicate stable ID")
            keys.add(value)
    return {"count": len(keys), "idSha256": hashlib.sha256("\n".join(sorted(keys)).encode()).hexdigest(),
            "fields": fields, "wkid": desc.spatialReference.factoryCode,
            "shapeType": desc.shapeType, "hasZ": bool(desc.hasZ), "hasM": bool(desc.hasM)}


def _readonly_query_atlas(arcpy, spec, out, acl):
    source = spec["source"]
    sql = None
    if source["mode"] == "postgis":
        if source.get("readOnlyConnection") is not True:
            raise ValueError("A provisioned read-only PostGIS identity is required")
        connection = acl.check(source["connectionPath"])
        if connection.suffix.lower() != ".sde" or not connection.is_file():
            raise ValueError("Stage a provisioned .sde connection")
        sql = _select(source)
        layer = arcpy.management.MakeQueryLayer(str(connection), "readonly_recipe_query", sql,
            oid_fields=source["idFields"]).getOutput(0)
        source_data = layer
    else:
        local_source = acl.check(source["path"])
        if any(part.lower().endswith((".sde", ".ags")) for part in local_source.parts):
            raise ValueError("Use the PostGIS connection contract for a database-backed layer")
        source_data = str(local_source)
    geometry = arcpy.Describe(source_data)
    if geometry.spatialReference.factoryCode != source["wkid"]:
        raise ValueError("Read-only input CRS differs from the declared native query geometry")
    if sql and (geometry.shapeType.upper() != source["shapeType"] or bool(geometry.hasZ) != source["hasZ"]):
        raise ValueError("PostGIS query geometry does not match its declared shape or Z")
    observed = _feature_contract(arcpy, source_data, source["idFields"])
    arcpy.management.CreateFileGDB(str(out), "query.gdb")
    frozen = str(out / "query.gdb" / "features")
    arcpy.management.CopyFeatures(source_data, frozen)
    contract = _feature_contract(arcpy, frozen, source["idFields"])
    if contract != observed:
        raise ValueError("The query source changed during materialization or the frozen feature schema lost fidelity")
    if not contract["count"] or (source.get("expectedCount") is not None and contract["count"] != source["expectedCount"]):
        raise ValueError("Frozen query row count does not match the admitted count")
    _json(out / "query.json", {"sourceMode": source["mode"], "sourceDescription": source.get("sourceDescription"),
        "query": sql, "idFields": source["idFields"], "frozen": contract,
        "semantics": {"definitionQuery": "materialized_in_frozen_rows", "selection": "all_frozen_rows",
            "sourceDatasetWrites": False, "joins": "as_declared_by_readonly_relation",
            "attachmentsDomainsAndRelationships": "not_transferred", "databaseSnapshot": "local_materialization"}})
    wkid = source["wkid"]
    return [{"id": "query", "title": spec["title"], "coordinateStatement": f"Frozen source | EPSG:{wkid}",
             "displayWkid": wkid, "georeferenced": True, "datasets": [frozen]}]


def run_recipe(arcpy, root, plan, acl):
    from core.recipe_verification import verify_recipe

    spec = plan["parameters"]
    template = _preflight(arcpy, spec, acl)
    out = acl.check(spec["outputPath"], write=True, workspace_only=True, directory=True)
    extensions = plan["licenses"]["extensions"]
    for extension in extensions:
        if arcpy.CheckExtension(extension) != "Available":
            raise ValueError(f"Recipe needs an available {extension} extension")
    out.mkdir(parents=True, exist_ok=False)
    acquired = []
    try:
        # Named User and Single Use licenses already expose available extensions.
        # ArcGIS Pro 3.7 removed Concurrent Use and its extension checkout lifecycle.
        if extensions and arcpy.GetInstallInfo().get("LicenseType") == "Concurrent Use":
            for extension in extensions:
                if arcpy.CheckOutExtension(extension) != "CheckedOut":
                    raise ValueError(f"Could not check out the {extension} extension")
                acquired.append(extension)
        with arcpy.EnvManager(overwriteOutput=False):
            if plan["recipeId"] == "drillhole-section-atlas":
                pages = _drillhole_atlas(arcpy, spec, root, out)
            elif plan["recipeId"] == "stac-imagery-thematic":
                pages = _stac_atlas(arcpy, spec, root, out, acl)
            elif plan["recipeId"] == "postgis-query-cartography":
                pages = _readonly_query_atlas(arcpy, spec, out, acl)
            else:
                raise ValueError("Unknown promoted recipe executor")
            _export_atlas(arcpy, template, out, spec, pages, acl)
        checks = verify_recipe(arcpy, out, plan)
        proof = out / "verification.json"
        _json(proof, checks)
    except Exception as exc:
        failure = out / "failure.json"
        _json(failure, {"recipeId": plan["recipeId"], "version": plan["version"], "state": "failed",
                        "error": str(exc), "cleanup": "inspect_new_run_directory"})
        return {"recipeId": plan["recipeId"], "outputs": [str(out), str(failure)], "error": str(exc),
                "verification_status": "failed", "execution_status": "failed"}
    finally:
        for extension in reversed(acquired):
            arcpy.CheckInExtension(extension)
    return {"recipeId": plan["recipeId"], "version": plan["version"], "verification": checks,
            "verification_status": "passed", "persistence_status": "independent_readback",
            "outputs": [str(out / artifact["path"]) for artifact in plan["outputs"]] + [str(proof)]}
