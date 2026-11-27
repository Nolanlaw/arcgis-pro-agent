"""Saved APRX inventory and guarded property edits on a new project copy."""

import hashlib
import json
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit


def _crs(reference):
    if not reference:
        return None
    return {"wkid": reference.factoryCode, "wkt": reference.exportToString()}


def _renderer_summary(definition):
    renderer = definition.get("renderer") or definition.get("colorizer")
    if not renderer:
        return None, None
    encoded = json.dumps(renderer, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    # Count symbol layers across the renderer, as a proxy for draw complexity.
    def symbol_count(value):
        if isinstance(value, list):
            return sum(map(symbol_count, value))
        if isinstance(value, dict):
            return len(value.get("symbolLayers", [])) + sum(map(symbol_count, value.values()))
        return 0
    return {"type": renderer.get("type", "unknown"), "sha256": hashlib.sha256(encoded.encode()).hexdigest()}, max(1, symbol_count(renderer))


def _source(layer):
    value = layer.dataSource
    if value.lower().startswith(("http://", "https://")):
        parts = urlsplit(value)
        return urlunsplit((parts.scheme, parts.hostname or "", parts.path, "", ""))
    return value if Path(value).is_absolute() else None


def _snapshot(arcpy, project, source, scratch, acl, include_costs):
    maps, layouts = [], []
    for index, map_obj in enumerate(project.listMaps()):
        layers = map_obj.listLayers()
        map_crs = _crs(map_obj.spatialReference)
        # MAPX is the public, supported representation of full map CIM.
        mapx = Path(scratch) / f"map-{index}.mapx"
        map_obj.exportToMAPX(str(mapx))
        raw = json.loads(mapx.read_text(encoding="utf-8-sig"))
        definitions = {definition.get("uRI"): definition for definition in raw.get("layerDefinitions", [])}
        mapx.unlink()
        ids = {layer.longName: layer.URI for layer in layers if layer.isGroupLayer}
        recorded = []
        for order, layer in enumerate(layers):
            item = {"id": layer.URI, "name": layer.name, "order": order, "visible": layer.visible}
            group = layer.longName.rpartition("\\")[0]
            if group in ids:
                item["groupId"] = ids[group]
            for prop, flag in (("definitionQuery", "DEFINITIONQUERY"), ("transparency", "TRANSPARENCY")):
                if layer.supports(flag):
                    item[prop] = getattr(layer, prop)
            local = None
            if not layer.isBroken and layer.supports("DATASOURCE"):
                location = _source(layer)
                if location:
                    item["sourcePath"] = location
                    if not layer.isWebLayer and Path(location).is_absolute():
                        try:
                            admitted = acl.check(location)
                            if not any(part.lower().endswith((".sde", ".ags")) for part in admitted.parts):
                                local = str(admitted)
                        except ValueError:
                            pass
            if local:
                metadata = arcpy.Describe(local)
                reference = _crs(getattr(metadata, "spatialReference", None))
                if reference:
                    item["spatialReference"] = reference
            renderer, complexity = _renderer_summary(definitions.get(layer.URI, {}))
            if renderer:
                item["symbolSummary"] = renderer
            if include_costs and local and layer.isFeatureLayer:
                count = int(arcpy.management.GetCount(layer)[0])
                drawing = {"featureCount": count}
                if complexity is not None:
                    drawing["symbolComplexity"] = complexity
                if hasattr(metadata, "hasSpatialIndex"):
                    drawing["hasSpatialIndex"] = bool(metadata.hasSpatialIndex)
                if reference and map_crs and reference["wkid"] and map_crs["wkid"]:
                    drawing["onTheFlyProjection"] = reference["wkid"] != map_crs["wkid"]
                item["drawing"] = drawing
            recorded.append(item)
        maps.append({"id": map_obj.URI, "name": map_obj.name, "spatialReference": map_crs, "layers": recorded})
    for layout in project.listLayouts():
        elements = []
        collisions = {}
        for order, elem in enumerate(layout.listElements()):
            identity = f"{elem.type}:{elem.longName}"
            seen = collisions.get(identity, 0)
            collisions[identity] = seen + 1
            if seen:
                identity += f"#{seen + 1}"
            props = {key: getattr(elem, key) for key in ("elementPositionX", "elementPositionY",
                "elementWidth", "elementHeight", "elementRotation", "text", "textSize", "fontFamilyName") if hasattr(elem, key)}
            elements.append({"id": identity, "name": elem.name, "order": order, "type": elem.type,
                             "visible": elem.visible, "properties": props})
        layouts.append({"id": layout.URI, "name": layout.name, "elements": elements,
                        "properties": {key: getattr(layout, key) for key in ("pageWidth", "pageHeight", "pageUnits", "colorModel")}})
    return {"projectPath": str(source), "maps": maps, "layouts": layouts}


def _project(arcpy, value, acl):
    source = acl.check(value)
    if source.suffix.lower() != ".aprx" or not source.is_file():
        raise ValueError("Supply an existing saved APRX")
    return source, arcpy.mp.ArcGISProject(str(source))


def project_snapshot(arcpy, request, acl, scratch):
    source, project = _project(arcpy, request["inputPath"], acl)
    snapshot = _snapshot(arcpy, project, source, scratch, acl, request.get("includeDrawingCosts", False))
    if "exportSettings" in request:
        snapshot["exportSettings"] = request["exportSettings"]
    return {"snapshot": snapshot, "projectContext": "saved_aprx"}


def _assert_same(expected, live):
    # Cached feature counts are observations, not declared properties.
    expected = {**expected, "maps": [{**m, "layers": [
        {key: value for key, value in layer.items() if key != "drawing"} for layer in m["layers"]]}
        for m in expected["maps"]]}
    if "projectPath" not in expected:
        expected["projectPath"] = live["projectPath"]
    if expected != live:
        raise ValueError("STALE_PROJECT_PLAN: saved APRX differs from the reviewed snapshot")


def _property_edits(project, changes):
    maps = {m.URI: m for m in project.listMaps()}
    layouts = {layout.URI: layout for layout in project.listLayouts()}
    edits = []
    for change in changes:
        path = change["path"]
        field = path[-1]
        target = None
        if change["action"] == "modify":
            if len(path) == 5 and path[0] == "maps" and path[2] == "layers" and field in (
                    "visible", "transparency", "definitionQuery", "name"):
                target = next((layer for layer in maps[path[1]].listLayers() if layer.URI == path[3]), None)
            elif len(path) == 3 and path[0] in ("maps", "layouts") and field == "name":
                target = (maps if path[0] == "maps" else layouts).get(path[1])
        if target is None or getattr(target, field) != change["before"]:
            raise ValueError("Native APRX apply requires a supported matching property edit: " + "/".join(path))
        edits.append((target, field, change["after"]))
    return edits


def project_apply(arcpy, request, acl, scratch):
    source, original = _project(arcpy, request["inputPath"], acl)
    expected = request["current"]
    observed = _snapshot(arcpy, original, source, scratch, acl, False)
    if "exportSettings" in expected:
        observed["exportSettings"] = expected["exportSettings"]
    _assert_same(expected, observed)
    changes = request["plan"]["changes"]
    _property_edits(original, changes)
    output = acl.check(request["outputPath"], write=True)
    if output.suffix.lower() != ".aprx" or output.exists():
        raise ValueError("Apply requires a new APRX destination")
    output.parent.mkdir(parents=True, exist_ok=True)
    original.saveACopy(str(output))
    del original
    copy = arcpy.mp.ArcGISProject(str(output))
    for target, field, value in _property_edits(copy, changes):
        setattr(target, field, value)
    copy.save()
    del copy
    reopened = arcpy.mp.ArcGISProject(str(output))
    after = _snapshot(arcpy, reopened, output, scratch, acl, False)
    if "exportSettings" in expected:
        after["exportSettings"] = expected["exportSettings"]
    for change in changes:
        path = change["path"]
        container = next(item for item in after[path[0]] if item["id"] == path[1])
        item = next(layer for layer in container["layers"] if layer["id"] == path[3]) if len(path) == 5 else container
        if item[path[-1]] != change["after"]:
            raise ValueError("Project property did not survive APRX readback: " + "/".join(path))
    return {"snapshot": after, "outputs": [str(output)], "verification_status": "passed",
            "persistence_status": "reopened_staged_aprx"}
