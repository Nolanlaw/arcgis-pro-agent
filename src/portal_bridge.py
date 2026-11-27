"""Read-only Portal access and local web feature service preflight in stand-alone Pro Python."""

from importlib.metadata import PackageNotFoundError, version
import json
from pathlib import Path
import re
from urllib.parse import urlsplit, urlunsplit


def _portal_url(value, *, explicit=False):
    if not value:
        return None
    parts = urlsplit(value)
    if parts.scheme not in ("http", "https") or not parts.hostname or parts.username or parts.password:
        raise ValueError("Use a Portal base URL without credentials")
    if explicit and (parts.scheme != "https" or parts.query or parts.fragment):
        raise ValueError("Use an HTTPS Portal base URL without parameters")
    return urlunsplit((parts.scheme, parts.netloc, parts.path.rstrip("/"), "", ""))


def portal_whoami_status(arcpy):
    """Probe the local Pro Portal context; never request or return sign-in tokens."""
    try:
        api_version = version("arcgis")
    except PackageNotFoundError:
        api_version = None
    status = {"signedIn": False, "portalUrl": None, "arcgisVersion": api_version,
              "authentication": "external_pro", "projectContext": "standalone"}
    try:
        status["portalUrl"] = _portal_url(arcpy.GetActivePortalURL())
        if not status["portalUrl"]:
            return {**status, "reason": "no_active_portal"}
        description = arcpy.GetPortalDescription()
        if not description:
            return {**status, "reason": "portal_unavailable"}
        signed_in = bool(description.get("user"))
        return {**status, "signedIn": signed_in, "reason": None if signed_in else "not_signed_in"}
    except Exception:
        return {**status, "reason": "portal_unavailable"}


def _search_term(value):
    if not isinstance(value, str) or not value.strip() or any(ord(c) < 32 for c in value):
        raise ValueError("Search terms must be nonempty text")
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def portal_search_readonly(request, *, gis_factory=None):
    """Search using the Pro sign-in or a separately requested anonymous Portal."""
    auth = request.get("authentication", "pro")
    if auth not in ("pro", "anonymous") or (auth == "anonymous") != bool(request.get("portalUrl")):
        raise ValueError("Choose Pro authentication or an explicit anonymous HTTPS Portal")
    url = _portal_url(request.get("portalUrl"), explicit=True)
    clauses = []
    for field in ("text", "itemType", "owner"):
        if field in request:
            term = _search_term(request[field])
            clauses.append(term if field == "text" else ("type:" if field == "itemType" else "owner:") + term)
    if not clauses:
        raise ValueError("Supply at least one search term")
    limit = request.get("limit", 20)
    sort = request.get("sort", "title")
    if type(limit) is not int or not 1 <= limit <= 100 or sort not in ("title", "created", "modified"):
        raise ValueError("Invalid Portal search limit or sort field")
    result = {"authentication": "external_pro" if auth == "pro" else "explicit_anonymous",
              "projectContext": "standalone", "portalUrl": url, "items": []}
    try:
        if gis_factory is None:
            from arcgis.gis import GIS
            gis_factory = GIS
        gis = gis_factory("pro" if auth == "pro" else url, set_active=False)
        rows = gis.content.search(" AND ".join(clauses), max_items=limit,
                                  sort_field=sort, sort_order="asc", outside_org=False)
        result["portalUrl"] = _portal_url(gis.url) or url
        result["items"] = [{field: getattr(item, field, None)
                            for field in ("id", "title", "type", "owner", "modified")}
                           for item in rows[:limit]]
    except Exception:
        return {**result, "status": "unavailable", "reason": "portal_search_unavailable"}
    return {**result, "status": "ok"}


def portal_stage_service_draft(arcpy, request, acl, scratch):
    """Copy-data FeatureSharingDraft and analyzer output. All outputs are new local files."""
    project_path = acl.check(request["projectPath"])
    if project_path.suffix.lower() != ".aprx" or not project_path.is_file():
        raise ValueError("Stage a saved APRX for FeatureSharingDraft")
    service = request["serviceName"]
    target = request.get("offlineTarget", "ENTERPRISE_11")
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,119}", service) or target not in (
            "ENTERPRISE_10x", "ENTERPRISE_11", "ONLINE"):
        raise ValueError("Invalid service name or offline target")
    project = arcpy.mp.ArcGISProject(str(project_path))
    maps = [item for item in project.listMaps() if item.name == request["mapName"]]
    if len(maps) != 1:
        raise ValueError("Choose a unique map in the saved APRX")
    names = request["layerNames"]
    if not names or len(set(names)) != len(names):
        raise ValueError("Select distinct local feature layers")
    layers = []
    sources = []
    for name in names:
        matches = [layer for layer in maps[0].listLayers() if layer.longName == name]
        if len(matches) != 1:
            raise ValueError(f"Missing or ambiguous layer: {name}")
        layer = matches[0]
        if not layer.isFeatureLayer or layer.isWebLayer or layer.isBroken or not layer.supports("DATASOURCE"):
            raise ValueError(f"Stage a readable local feature layer: {name}")
        source = acl.check(layer.dataSource)
        if not source.is_absolute() or any(part.lower().endswith((".sde", ".ags")) for part in source.parts):
            raise ValueError(f"Copy the enterprise or server layer to local storage first: {name}")
        layers.append(layer)
        sources.append(str(source))
    output = acl.check(request["outputPath"], write=True, directory=True)
    if not output.is_absolute() or output.exists():
        raise ValueError("Provide a new local staging directory")
    output.mkdir(parents=True, exist_ok=False)
    draft_path = output / f"{service}.sddraft"
    stage_path = output / f"{service}.sd"
    report_path = output / "analysis.json"
    code = 102 if target == "ONLINE" else 5
    report = {"status": "failed", "offline": True, "offlineTarget": target,
              "stagingVersion": code, "published": False, "serviceName": service,
              "projectPath": str(project_path), "mapName": request["mapName"],
              "layerNames": names, "sources": sources, "messages": [], "errors": [], "warnings": []}
    try:
        draft = maps[0].getWebLayerSharingDraft("HOSTING_SERVER", "FEATURE", service, layers)
        draft.offline = True
        draft.offlineTarget = target
        draft.overwriteExistingService = False
        draft.summary = request.get("summary", "")
        draft.tags = ",".join(request.get("tags", []))
        draft.exportToSDDraft(str(draft_path))
        # StageService can consume its draft. Keep the original for the audit.
        copy = Path(scratch) / draft_path.name
        copy.write_bytes(draft_path.read_bytes())
        with arcpy.EnvManager(overwriteOutput=False):
            staged = arcpy.server.StageService(str(copy), str(stage_path), code)
        report.update(status="staged", messages=staged.getMessages(0).splitlines(),
                      warnings=staged.getMessages(1).splitlines(), errors=staged.getMessages(2).splitlines())
        if report["errors"] or not stage_path.is_file() or stage_path.stat().st_size == 0:
            report["status"] = "failed"
    except Exception as exc:
        report.update(messages=arcpy.GetMessages(0).splitlines(), warnings=arcpy.GetMessages(1).splitlines(),
                      errors=arcpy.GetMessages(2).splitlines() or [str(exc)])
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"staging": report, "outputs": [str(p) for p in (draft_path, stage_path, report_path) if p.is_file()],
            "verification_status": "unverified" if report["status"] == "staged" else "failed",
            "persistence_status": "local_artifacts_only"}
