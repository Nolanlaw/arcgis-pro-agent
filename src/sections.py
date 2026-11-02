"""Finite vertical-section projection of measured 3D polylines.

The baseline-frame and segment-clipping method adapts the user's existing
surpac-ab/src/surpac_bridge/section_annotations.py. It projects observed
polyline segments only; it does not reconstruct or extend a trajectory.
"""
import math
import json
from pathlib import Path


def _frame(start, end):
    if len(start) != 2 or len(end) != 2 or not all(math.isfinite(float(v)) for v in (*start, *end)):
        raise ValueError("Finite XY section endpoints required")
    start, end = tuple(map(float, start)), tuple(map(float, end))
    length = math.hypot(end[0] - start[0], end[1] - start[1])
    if length < 1e-6:
        raise ValueError("Section endpoints coincide")
    u = ((end[0] - start[0]) / length, (end[1] - start[1]) / length)
    return start, u, (-u[1], u[0]), length


def _clip(a, b, length, band):
    lo, hi = 0.0, 1.0
    for index, lower, upper in ((0, 0.0, length), (1, -band, band)):
        delta = b[index] - a[index]
        if abs(delta) < 1e-12:
            if not (lower - 1e-9 <= a[index] <= upper + 1e-9):
                return None
        else:
            first, last = sorted(((lower - a[index]) / delta, (upper - a[index]) / delta))
            lo, hi = max(lo, first), min(hi, last)
            if hi - lo <= 1e-10:
                return None
    return lo, hi


def project_corridor(points, start, end, half_width):
    """Return clipped world XY Z M, section station/elevation, and signed offsets."""
    start, u, n, length = _frame(start, end)
    band = float(half_width)
    if not math.isfinite(band) or band <= 0:
        raise ValueError("Positive finite section half-width required")
    if len(points) < 2 or any(len(p) != 4 or not all(math.isfinite(float(v)) for v in p) for p in points):
        raise ValueError("At least two finite XYZM points required")
    points = [tuple(map(float, p)) for p in points]
    if any(a[3] >= b[3] for a, b in zip(points, points[1:])):
        raise ValueError("Measured depths must strictly increase")

    def plane(p):
        dx, dy = p[0] - start[0], p[1] - start[1]
        return (dx * u[0] + dy * u[1], dx * n[0] + dy * n[1])

    pieces = []
    for a, b in zip(points, points[1:]):
        pa, pb = plane(a), plane(b)
        limits = _clip(pa, pb, length, band)
        if limits is None:
            continue
        world = [[a[j] + t * (b[j] - a[j]) for j in range(4)] for t in limits]
        section = [[pa[0] + t * (pb[0] - pa[0]), world[i][2]] for i, t in enumerate(limits)]
        offsets = [pa[1] + t * (pb[1] - pa[1]) for t in limits]
        pieces.append({"world": world, "section": section, "offset": offsets})
    return pieces


def build_section(arcpy, root, request):
    """Create independent world and station/elevation GIS datasets from a staged manifest."""
    from drillholes import dataset_digest, sha, write_json
    from drillhole_reuse.intake import resolve_safe_path

    root = Path(root).resolve()
    manifest_path = resolve_safe_path(root, request["geometryPath"])
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    baseline, width = request.get('baseline'), request['halfWidth']
    if baseline is not None:
        from section_path import project_path_corridor
        if 'start' in request or 'end' in request:
            raise ValueError('Choose baseline or start/end, not both')
        # Validate the complete finite baseline before creating any output.
        project_path_corridor([(0, 0, 0, 0), (0, 0, 0, 1)], baseline, width)
        start, end = baseline[0], baseline[-1]
        project = lambda points: project_path_corridor(points, baseline, width)
    else:
        start, end = request['start'], request['end']
        _frame(start, end)
        project = lambda points: project_corridor(points, start, end, width)
    if not math.isfinite(width) or width <= 0:
        raise ValueError("Positive finite section half-width required")
    entries = []
    for name in ("traces", "lithology", "assay"):
        raw = manifest.get("datasets", {}).get(name)
        if not raw:
            continue
        dataset = Path(raw).resolve()
        if not dataset.is_relative_to(root) or not arcpy.Exists(str(dataset)):
            raise ValueError("Section source must be an existing staged dataset")
        d = arcpy.Describe(str(dataset))
        if not d.hasZ or not d.hasM or d.spatialReference.type != "Projected" or d.spatialReference.factoryCode != manifest["coordinateMetadata"]["wkid"]:
            raise ValueError("Section source must be projected XYZM and match its manifest CRS")
        if dataset_digest(arcpy, str(dataset)) != manifest.get("datasetDigests", {}).get(name):
            raise ValueError("SOURCE_DRIFT: staged geometry changed after its manifest")
        fields = [f.name for f in arcpy.ListFields(str(dataset)) if f.type not in ("OID", "Geometry")]
        entries.append((name, str(dataset), fields, d.spatialReference))
    if not entries or not any(name == "traces" for name, *_ in entries):
        raise ValueError("A staged trace dataset is required")

    def sections():
        for kind, dataset, fields, _ in entries:
            with arcpy.da.SearchCursor(dataset, ["SHAPE@", *fields]) as cursor:
                for row in cursor:
                    attrs = dict(zip(fields, row[1:]))
                    encoded = json.dumps(attrs, ensure_ascii=False, default=str)
                    if len(encoded) > 4000:
                        raise ValueError("Source attributes exceed section storage capacity")
                    for part in row[0]:
                        points = [(p.X, p.Y, p.Z, p.M) for p in part if p is not None]
                        if len(points) < 2:
                            continue
                        for piece in project(points):
                            yield kind, str(attrs.get("hole_id", "")), encoded, piece

    # Unknown/local coordinates otherwise inherit ArcGIS's very large default
    # false origin. A finer resolution alone can put ordinary section values
    # outside that integer grid. Bound the native grid to the actual projection.
    bounds = None
    for _, _, _, piece in sections():
        for x, y in piece['section']:
            bounds = [x, y, x, y] if bounds is None else [min(bounds[0], x), min(bounds[1], y), max(bounds[2], x), max(bounds[3], y)]
    bounds = bounds or [0, 0, 1, 1]
    domain = ' '.join(format(v + sign, '.17g') for v, sign in zip(bounds, (-1, -1, 1, 1)))
    output = resolve_safe_path(root, request["outputPath"], must_exist=False)
    output.mkdir(parents=True, exist_ok=False)
    arcpy.management.CreateFileGDB(str(output), "section.gdb")
    gdb = str(output / "section.gdb")
    specs = (("section_lines", "POLYLINE", None, False), ("section_points", "POINT", None, False),
             ("world_segments", "POLYLINE", entries[0][3], True))
    paths = {}
    for name, shape, sr, world in specs:
        if world:
            arcpy.management.CreateFeatureclass(gdb, name, shape, has_z='ENABLED', has_m='ENABLED', spatial_reference=sr)
        else:
            with arcpy.EnvManager(XYDomain=domain, XYResolution=0.000001, XYTolerance=0.00001):
                arcpy.management.CreateFeatureclass(gdb, name, shape)
        target = str(Path(gdb) / name)
        paths[name] = target
        for field, typ, size in (("piece_id", "LONG", None), ("kind", "TEXT", 20), ("hole_id", "TEXT", 512), ("source_json", "TEXT", 4000),
                                 ("depth_from", "DOUBLE", None), ("depth_to", "DOUBLE", None), ("offset_from", "DOUBLE", None), ("offset_to", "DOUBLE", None)):
            arcpy.management.AddField(target, field, typ, field_length=size)
        if baseline is not None:
            for field, typ in (('path_segment', 'LONG'), ('ambiguous', 'SHORT'), ('distance_from', 'DOUBLE'), ('distance_to', 'DOUBLE')):
                arcpy.management.AddField(target, field, typ)
    fields = ["SHAPE@", "piece_id", "kind", "hole_id", "source_json", "depth_from", "depth_to", "offset_from", "offset_to"]
    if baseline is not None:
        fields += ['path_segment', 'ambiguous', 'distance_from', 'distance_to']
    counts = {}
    for name, _, sr, world in specs:
        written = 0
        if not world:
            sr = arcpy.Describe(paths[name]).spatialReference
        with arcpy.da.InsertCursor(paths[name], fields) as cursor:
            for index, (kind, hole, encoded, piece) in enumerate(sections(), 1):
                a, b = piece["section"]
                degenerate = math.hypot(a[0] - b[0], a[1] - b[1]) < 1e-8
                if (name == "section_points") != degenerate and not world:
                    continue
                if world:
                    geom = arcpy.Polyline(arcpy.Array([arcpy.Point(*p) for p in piece["world"]]), sr, True, True)
                elif degenerate:
                    geom = arcpy.PointGeometry(arcpy.Point(*a), sr)
                else:
                    geom = arcpy.Polyline(arcpy.Array([arcpy.Point(*p) for p in piece["section"]]), sr)
                values = [geom, index, kind, hole, encoded, piece['world'][0][3], piece['world'][1][3], *piece['offset']]
                if baseline is not None:
                    values += [piece['segment_index'], int(piece['ambiguous']), *piece.get('distance', list(map(abs, piece['offset'])))]
                cursor.insertRow(values)
                written += 1
        counts[name] = int(arcpy.management.GetCount(paths[name])[0])
        if counts[name] != written:
            raise ValueError("Section readback count differs from written count")
    if counts["world_segments"] != counts["section_lines"] + counts["section_points"]:
        raise ValueError("Section/world feature counts differ")
    for name, dataset, _, _ in entries:
        if dataset_digest(arcpy, dataset) != manifest["datasetDigests"][name]:
            raise ValueError("SOURCE_DRIFT: staged geometry changed during projection")
    meta = {"method": "finite_corridor_piecewise_projection", "sourceGeometry": str(manifest_path), "sourceGeometrySha256": sha(manifest_path),
            "coordinateMetadata": manifest["coordinateMetadata"], "start": start, "end": end, "halfWidthMetres": width,
            "sectionAxes": {"x": "distance along baseline in metres", "y": "source elevation in metres", "spatialReference": "local section coordinates; not source CRS"},
            "datasets": paths, "counts": counts, "limits": manifest.get("limits", []) + ["Finite corridor projection; no trajectory or geological extrapolation."]}
    meta['sectionXYResolution'] = arcpy.Describe(paths['section_lines']).spatialReference.XYResolution
    if baseline is not None:
        meta.update(method='finite_polyline_nearest_segment_projection', baseline=baseline,
                    baselineLengthMetres=sum(math.dist(a, b) for a, b in zip(baseline, baseline[1:])),
                    segmentIndexBase=0, endpointCaps='round',
                    ambiguity='Equal-distance ties choose the earlier segment and are marked in each output feature. Do not join across path_segment changes; station may jump at a bend.')
        meta['sectionAxes']['x'] = 'cumulative distance along the finite XY baseline in metres'
    write_json(output / "section.json", meta)
    return {"section": meta, "outputs": [str(output / "section.json"), *paths.values()], "verification_status": "passed", "persistence_status": "gis_counts_readback_verified"}
