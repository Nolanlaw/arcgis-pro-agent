"""Offline DuckDB predicates and Arrow GeoParquet transfer for the Pro worker."""

from contextlib import ExitStack
import csv
from datetime import date, datetime, time
from decimal import Decimal
import hashlib
import json
import math
from pathlib import Path
from time import perf_counter

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq


BOUNDS = ("xmin", "ymin", "xmax", "ymax")
COMPARISONS = {"eq": "=", "ne": "<>", "lt": "<", "lte": "<=", "gt": ">", "gte": ">="}


def _elapsed(start):
    return round((perf_counter() - start) * 1000, 3)


def _ident(value):
    return '"' + value.replace('"', '""') + '"'


def _json_value(value):
    if isinstance(value, (list, tuple)):
        return [_json_value(item) for item in value]
    if isinstance(value, dict):
        return {key: _json_value(item) for key, item in value.items()}
    if isinstance(value, (bytes, bytearray, memoryview)):
        return bytes(value).hex()
    if isinstance(value, Decimal) or type(value) is int and abs(value) > (1 << 53) - 1:
        return str(value)
    if isinstance(value, (date, time, datetime)):
        return value.isoformat()
    if isinstance(value, float) and not math.isfinite(value):
        return str(value)
    return value


def _geometry_metadata(schema):
    raw = (schema.metadata or {}).get(b"geo")
    if raw is None:
        return None
    geo = json.loads(raw)
    if geo.get("version") not in ("1.0.0", "1.1.0"):
        raise ValueError("This offline path supports GeoParquet 1.0 and 1.1")
    columns = geo.get("columns", {})
    if geo.get("primary_column") not in columns or any(name not in schema.names for name in columns):
        raise ValueError("GeoParquet metadata references missing geometry columns")
    return geo


def _source_path(acl, value):
    source = acl.check(value)
    if source.suffix.lower() not in (".parquet", ".geoparquet", ".pq") or not source.is_file():
        raise ValueError("Supply an explicit readable local Parquet file")
    return source


def _columns(schema, columns):
    if not columns or len(set(columns)) != len(columns) or any(name not in schema.names for name in columns):
        raise ValueError("Select distinct, existing Parquet columns")
    return columns


def _extension(connection):
    installed, loaded = connection.execute(
        "SELECT installed, loaded FROM duckdb_extensions() WHERE extension_name = 'spatial'"
    ).fetchone()
    if installed and not loaded:
        try:
            connection.execute("LOAD spatial")
            loaded = True
        except duckdb.Error:
            loaded = False
    return loaded


def _bbox_fields(schema, geometry, explicit):
    coverage = explicit or geometry.get("covering", {}).get("bbox")
    if not coverage:
        if "bbox" in schema.names and pa.types.is_struct(schema.field("bbox").type):
            coverage = {key: ["bbox", key] for key in BOUNDS}
        elif all(key in schema.names for key in BOUNDS):
            coverage = {key: [key] for key in BOUNDS}
        else:
            return None
    expressions = []
    for key in BOUNDS:
        path = coverage[key]
        if not isinstance(path, list) or not path:
            raise ValueError("Bounding box coverage paths must be nonempty arrays")
        field = schema.field(path[0])
        for name in path[1:]:
            if not pa.types.is_struct(field.type):
                raise ValueError(f"Invalid bounding box path for {key}")
            field = field.type.field(name)
        if not (pa.types.is_floating(field.type) or pa.types.is_integer(field.type)):
            raise ValueError(f"Bounding box field must be numeric: {key}")
        # DuckDB recognizes this form as a Parquet struct projection.
        expressions.append("source." + ".".join(map(_ident, path)))
    return expressions


def _bbox_predicate(schema, geo, bbox, explicit, spatial):
    if len(bbox) != 4 or not all(math.isfinite(x) for x in bbox) or bbox[1] > bbox[3]:
        raise ValueError("Invalid XY bounding box")
    primary = geo["primary_column"] if geo else None
    geometry = geo["columns"][primary] if geo else {}
    fields = _bbox_fields(schema, geometry, explicit)
    if fields:
        path = "parquet_bbox_covering"
    elif spatial and geometry.get("encoding") == "WKB" and geometry.get("edges", "planar") == "planar":
        fields = [f"ST_{key[0].upper()}{key[1:].capitalize()}(ST_GeomFromWKB(source.{_ident(primary)}))" for key in BOUNDS]
        path = "duckdb_spatial_wkb_envelope"
    else:
        raise ValueError("BBox filtering requires covering columns or a locally loadable spatial extension for planar WKB")
    xmin, ymin, xmax, ymax = fields
    x0, y0, x1, y1 = bbox
    # RFC 7946 permits a wrapped longitude interval. Preserve both halves.
    # A missing bound is an unknown candidate, so the prefilter does not discard it.
    if x0 <= x1:
        x_overlap = f"(CASE WHEN {xmin} <= {xmax} THEN ({xmin} <= ? AND {xmax} >= ?) ELSE ({xmin} <= ? OR {xmax} >= ?) END)"
        x_parameters = [x1, x0, x1, x0]
    else:
        x_overlap = f"({xmin} > {xmax} OR {xmin} <= ? OR {xmax} >= ?)"
        x_parameters = [x1, x0]
    y_overlap = f"{ymin} <= ? AND {ymax} >= ?"
    return f"COALESCE(({x_overlap} AND {y_overlap}), TRUE)", x_parameters + [y1, y0], path


def _predicates(schema, geo, request, spatial):
    clauses, parameters = [], []
    path = "duckdb_parquet"
    for item in request.get("filters", []):
        column = _ident(_columns(schema, [item["column"]])[0])
        op, value = item["op"], item.get("value")
        if op in COMPARISONS and value is not None and not isinstance(value, (list, dict)):
            clauses.append(f"{column} {COMPARISONS[op]} ?")
            parameters.append(value)
        elif op in ("isNull", "notNull") and "value" not in item:
            clauses.append(f"{column} IS {'NOT ' if op == 'notNull' else ''}NULL")
        elif op == "in" and isinstance(value, list) and value and all(
                val is not None and not isinstance(val, (list, dict)) for val in value):
            clauses.append(f"{column} IN ({', '.join('?' for _ in value)})")
            parameters.extend(value)
        else:
            raise ValueError(f"Invalid attribute filter for {item['column']}")
    if "bbox" in request:
        expression, values, path = _bbox_predicate(schema, geo, request["bbox"], request.get("bboxColumns"), spatial)
        clauses.append(expression)
        parameters.extend(values)
    return (" WHERE " + " AND ".join(clauses) if clauses else ""), parameters, path


def _projection(connection, source, schema, columns, request, where, values):
    groups = request.get("groupBy", [])
    aggregates = request.get("aggregates", [])
    if groups and not aggregates:
        raise ValueError("Grouping requires at least one aggregate")
    if aggregates and request.get("columns") is not None:
        raise ValueError("Use groupBy to project columns in an aggregate query")
    relation = " FROM read_parquet(?) AS source" + where
    count = connection.execute("SELECT count(*)" + relation, [str(source), *values]).fetchone()[0]
    parameters = [str(source), *values, request.get("limit", 100) + 1]
    if not aggregates:
        result = connection.execute("SELECT " + ", ".join(map(_ident, columns)) + relation + " LIMIT ?", parameters)
    else:
        groups = _columns(schema, groups) if groups else []
        output_names = {group.lower() for group in groups}
        expressions = list(map(_ident, groups))
        for item in aggregates:
            function, alias = item["op"], item["as"]
            if function not in ("count", "min", "max", "sum", "avg") or alias.lower() in output_names:
                raise ValueError("Aggregate expressions require an admitted operation and distinct aliases")
            column = item.get("column")
            operand = _ident(_columns(schema, [column])[0]) if column else "*"
            if operand == "*" and function != "count":
                raise ValueError("Only count can omit its input column")
            output_names.add(alias.lower())
            expressions.append(f"{function}({operand}) AS {_ident(alias)}")
        group_sql = ", ".join(map(_ident, groups))
        group_clause = " GROUP BY " + group_sql + " ORDER BY " + group_sql if groups else ""
        result = connection.execute("SELECT " + ", ".join(expressions) + relation + group_clause + " LIMIT ?", parameters)
    names = [column[0] for column in result.description]
    rows = result.fetchall()
    limit = parameters[-1] - 1
    return {"columns": names, "rows": [_json_value(dict(zip(names, row))) for row in rows[:limit]],
            "rowCountMatched": count, "rowsTruncated": len(rows) > limit}


def _export_schema(schema, columns, geo, format_name):
    selected = pa.schema([schema.field(name) for name in columns])
    if not geo or format_name != "geoparquet":
        return selected
    primary = geo["primary_column"]
    if primary not in columns:
        raise ValueError("GeoParquet export must include the primary geometry column")
    metadata = {**geo, "columns": {}}
    for name, source_info in geo["columns"].items():
        if name not in columns:
            continue
        # Filtered files cannot reuse source extent or source-wide geometry types.
        info = {key: value for key, value in source_info.items() if key not in ("bbox", "geometry_types")}
        if any(path[0] not in columns for path in info.get("covering", {}).get("bbox", {}).values()):
            info.pop("covering")
        metadata["columns"][name] = {**info, "geometry_types": []}
    return selected.with_metadata({b"geo": json.dumps(metadata, ensure_ascii=False).encode("utf-8")})


def _check_exact_type(data_type):
    if pa.types.is_timestamp(data_type) and data_type.tz and data_type.unit == "ns":
        raise ValueError("DuckDB TIMESTAMPTZ cannot preserve nanosecond precision")
    if isinstance(data_type, pa.ExtensionType) or pa.types.is_map(data_type) or pa.types.is_union(data_type):
        raise ValueError(f"Unverified exact Parquet transfer for {data_type}")
    for index in range(data_type.num_fields):
        _check_exact_type(data_type.field(index).type)


def _wkb_type(value):
    if len(value) < 5 or value[0] not in (0, 1):
        raise ValueError("Invalid WKB header")
    return int.from_bytes(value[1:5], "little" if value[0] else "big")


def _wkb_dimensions(value):
    code = _wkb_type(value)
    iso_offset = (code & 0x0FFFFFFF) // 1000
    return bool(code & 0x80000000) or iso_offset in (1, 3), bool(code & 0x40000000) or iso_offset in (2, 3)


def _append_dimensions(batch, geo, observed):
    for name, info in (geo or {}).get("columns", {}).items():
        if name not in batch.schema.names or info["encoding"] != "WKB":
            continue
        for scalar in batch.column(name):
            if scalar.is_valid:
                observed[name].add(_wkb_dimensions(scalar.as_buffer()))


def _dimensions(geo, columns, observed):
    if not geo:
        return {}
    result = {}
    for name, info in geo["columns"].items():
        if name not in columns:
            continue
        types = info.get("geometry_types", [])
        dims = observed.get(name) or {(typ.endswith((" Z", " ZM")), typ.endswith((" M", " ZM"))) for typ in types}
        z = any(z for z, _ in dims) if dims else None
        m = any(m for _, m in dims) if dims else None
        result[name] = {"zDimension": z, "mDimension": m}
    return result


def _write_parquet(stream, target, schema, partitions, geo):
    seen = {name: set() for name in (geo or {}).get("columns", {})}
    paths, partition_info, wrote = [], [], 0
    with ExitStack() as stack:
        writers = {}

        def add_writer(key, partition_values):
            if len(writers) >= 128:
                raise ValueError("Partition export exceeds 128 distinct groups")
            filename = target / f"part-{len(writers) + 1:05}.parquet" if partitions else target
            file = stack.enter_context(filename.open("xb"))
            paths.append(filename)
            writers[key] = stack.enter_context(pq.ParquetWriter(file, schema, compression="zstd"))
            if partitions:
                partition_info.append({"file": filename.name, "values": dict(zip(partitions, partition_values))})
            return writers[key]

        if not partitions:
            add_writer(None, [])
        for raw in stream:
            batch = pa.Table.from_batches([raw]).cast(schema, safe=True)
            # GeoParquet 1.x cannot represent M values. Keep the source untouched.
            _append_dimensions(batch, geo, seen)
            if any(m for variants in seen.values() for _, m in variants):
                raise ValueError("GeoParquet 1.x cannot carry measured (M) geometries")
            if partitions:
                buckets = {}
                for index, values in enumerate(zip(*(batch.column(name).to_pylist() for name in partitions))):
                    key = tuple(json.dumps(_json_value(value), ensure_ascii=False, sort_keys=True) for value in values)
                    buckets.setdefault(key, []).append(index)
                for key, indices in buckets.items():
                    writer = writers.get(key) or add_writer(key, [json.loads(value) for value in key])
                    writer.write_table(batch.take(pa.array(indices)))
            else:
                writers[None].write_table(batch)
            wrote += batch.num_rows
        if not writers:
            add_writer((), [None] * len(partitions))
    reopened_count = 0
    for filename in paths:
        with pq.ParquetFile(filename) as saved:
            if not saved.schema_arrow.equals(schema, check_metadata=True):
                raise ValueError("Parquet schema did not survive readback")
            reopened_count += saved.metadata.num_rows
    if reopened_count != wrote:
        raise ValueError("Parquet row count did not survive readback")
    return paths, partition_info, reopened_count, seen


def _write_csv(stream, target, columns):
    count = 0
    with target.open("x", encoding="utf-8", newline="") as file:
        writer = csv.writer(file)
        writer.writerow(columns)
        for batch in stream:
            for raw in zip(*(column.to_pylist() for column in batch.columns)):
                values = [_json_value(value) for value in raw]
                writer.writerow([json.dumps(value, ensure_ascii=False) if isinstance(value, (list, dict)) else value for value in values])
                count += 1
    return count


def _gdb_field(data_type):
    if pa.types.is_boolean(data_type) or pa.types.is_int8(data_type) or pa.types.is_int16(data_type) or pa.types.is_uint8(data_type):
        return "SHORT"
    if pa.types.is_int32(data_type) or pa.types.is_uint16(data_type):
        return "LONG"
    if pa.types.is_integer(data_type):
        return "BIGINTEGER"
    if pa.types.is_float32(data_type):
        return "FLOAT"
    if pa.types.is_float64(data_type):
        return "DOUBLE"
    if pa.types.is_string(data_type) or pa.types.is_large_string(data_type):
        return "TEXT"
    if pa.types.is_binary(data_type) or pa.types.is_large_binary(data_type):
        return "BLOB"
    raise ValueError(f"No verified FileGDB mapping for Arrow {data_type}")


def _gdb_rows(parquet, names):
    for batch in parquet.iter_batches(batch_size=16384, columns=names):
        yield from zip(*(batch.column(batch.schema.get_field_index(name)).to_pylist() for name in names))


def _row_digest(values):
    encoded = json.dumps(_json_value(values), ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    return int.from_bytes(hashlib.sha256(encoded.encode("utf-8")).digest(), "big")


def _convert_filegdb(arcpy, source, target, columns, schema, geo, rows, dimensions):
    primary = geo["primary_column"]
    info = geo["columns"][primary]
    if info["encoding"] != "WKB" or len(set(geo["columns"]).intersection(columns)) != 1:
        raise ValueError("FileGDB conversion requires a single WKB geometry column")
    if info.get("edges", "planar") != "planar" or info.get("epoch") is not None:
        raise ValueError("FileGDB transfer cannot preserve spherical edges or a declared coordinate epoch")
    crs = info.get("crs", {"id": {"authority": "EPSG", "code": 4326}})
    identity = crs.get("id", {}) if crs else {}
    if identity.get("authority") == "OGC" and identity.get("code") == "CRS84":
        wkid = 4326
    elif identity.get("authority") == "EPSG" and str(identity.get("code")).isdigit():
        wkid = int(identity["code"])
    else:
        raise ValueError("FileGDB transfer needs GeoParquet with an explicit known EPSG CRS or CRS84")
    reference = arcpy.SpatialReference(wkid)
    if reference.factoryCode != wkid or reference.name == "Unknown":
        raise ValueError("ArcGIS could not resolve the GeoParquet EPSG reference")
    attributes = [name for name in columns if name != primary]
    fields = {name: _gdb_field(schema.field(name).type) for name in attributes}
    sizes = {name: 1 for name, typ in fields.items() if typ == "TEXT"}
    types = {1: "POINT", 2: "POLYLINE", 3: "POLYGON", 4: "MULTIPOINT", 5: "POLYLINE", 6: "POLYGON"}
    shapes, flags = set(), set()
    names = [primary, *attributes]
    expected_digest = 0
    with pq.ParquetFile(source) as staged:
        for wkb, *values in _gdb_rows(staged, names):
            if wkb is not None:
                code = _wkb_type(wkb)
                shape = types.get((code & 0x0FFFFFFF) % 1000)
                if shape is None or code & 0xE0000000:
                    raise ValueError("FileGDB conversion requires standardized ISO WKB point, line or polygon geometry")
                shapes.add(shape)
                flags.add(_wkb_dimensions(wkb))
            for i, (name, value) in enumerate(zip(attributes, values)):
                if value is None:
                    continue
                if type(value) is bool:
                    values[i] = int(value)
                if fields[name] == "BIGINTEGER" and abs(value) > (1 << 53) - 1:
                    raise ValueError(f"FileGDB cannot store {name} outside its safe integer range")
                if isinstance(value, float) and not math.isfinite(value):
                    raise ValueError(f"FileGDB transfer cannot preserve nonfinite values in {name}")
                if name in sizes:
                    sizes[name] = max(sizes[name], len(value.encode("utf-16-le")) // 2)
            expected_digest += _row_digest(values)
        if len(shapes) != 1 or len(flags) != 1:
            raise ValueError("FileGDB conversion needs one observed feature type and consistent dimensions")
        has_z, has_m = next(iter(flags))
        feature_class = str(target / "features")
        with arcpy.EnvManager(overwriteOutput=False):
            arcpy.management.CreateFileGDB(str(target.parent), target.name)
            arcpy.management.CreateFeatureclass(str(target), "features", next(iter(shapes)),
                has_z="ENABLED" if has_z else "DISABLED", has_m="ENABLED" if has_m else "DISABLED",
                spatial_reference=reference)
            for name, field_type in fields.items():
                if arcpy.ValidateFieldName(name, str(target)) != name or name.lower() in ("objectid", "shape"):
                    raise ValueError(f"FileGDB would rename the selected field {name}")
                arguments = {"field_length": sizes[name]} if name in sizes else {}
                arcpy.management.AddField(feature_class, name, field_type, **arguments)
            with arcpy.da.InsertCursor(feature_class, ["SHAPE@", *attributes], explicit=True) as cursor:
                for wkb, *values in _gdb_rows(staged, names):
                    geometry = arcpy.FromWKB(bytearray(wkb), reference) if wkb is not None else None
                    cursor.insertRow([geometry, *(int(value) if type(value) is bool else value for value in values)])
    saved = arcpy.Describe(feature_class)
    count = int(arcpy.management.GetCount(feature_class)[0])
    if count != rows or saved.spatialReference.exportToString().split(";")[0] != reference.exportToString().split(";")[0]:
        raise ValueError("FileGDB row count or spatial reference differs from the staged GeoParquet")
    fields = {field.name: field.type for field in saved.fields if field.type not in ("OID", "Geometry")}
    missing = [name for name in attributes if name not in fields]
    if missing:
        raise ValueError("FileGDB dropped or renamed Parquet fields: " + ", ".join(missing))
    for axis, actual in (("zDimension", bool(saved.hasZ)), ("mDimension", bool(saved.hasM))):
        expected = dimensions.get(primary, {}).get(axis)
        if expected is not None and actual != expected:
            raise ValueError(f"FileGDB changed the {axis} of the GeoParquet geometries")
    if attributes:
        with arcpy.da.SearchCursor(feature_class, attributes) as cursor:
            if sum(_row_digest(row) for row in cursor) != expected_digest:
                raise ValueError("FileGDB changed or truncated selected attribute values")
    changes = [{"field": name, "from": str(schema.field(name).type), "to": fields[name]} for name in attributes]
    changes.append({"field": primary, "from": "GeoParquet geometry", "to": "FileGDB Shape"})
    return feature_class, changes, {"zDimension": bool(saved.hasZ), "mDimension": bool(saved.hasM)}


def run_open_geo(request, acl, *, arcpy=None, scratch=None):
    start = perf_counter()
    source = _source_path(acl, request["inputPath"])
    with pq.ParquetFile(source) as original:
        schema = original.schema_arrow
        row_count = original.metadata.num_rows
    if len({name.lower() for name in schema.names}) != len(schema.names):
        raise ValueError("DuckDB cannot distinguish case-colliding Parquet field names")
    geo = _geometry_metadata(schema)
    columns = _columns(schema, request.get("columns", schema.names))
    output = request.get("outputPath")
    format_name = request.get("format", "geoparquet" if geo else "parquet") if output else "query"
    partitions = request.get("partitionBy", [])
    if format_name not in ("query", "csv", "json", "parquet", "geoparquet", "filegdb"):
        raise ValueError("Unknown Open Geo export format")
    if partitions and (format_name not in ("parquet", "geoparquet") or any(name not in columns for name in partitions)):
        raise ValueError("Partition keys must be projected columns of a Parquet export")
    if format_name in ("geoparquet", "filegdb") and not geo:
        raise ValueError("The selected format requires source GeoParquet metadata")
    if format_name == "parquet" and geo and set(geo["columns"]).intersection(columns):
        raise ValueError("Use the geoparquet format to retain geometry metadata")
    timings = {"filterExportMs": 0, "proConvertMs": 0}
    changes, outputs, partition_info, dimensions = [], [], [], {}
    with duckdb.connect(config={"autoload_known_extensions": "false", "autoinstall_known_extensions": "false"}) as connection:
        spatial = _extension(connection)
        connection.execute("SET enable_geoparquet_conversion = false")
        where, values, path = _predicates(schema, geo, request, spatial)
        timings["scanMs"] = _elapsed(start)
        filtering = perf_counter()
        if format_name in ("query", "json"):
            result = _projection(connection, source, schema, columns, request, where, values)
            row_count_out = result["rowCountMatched"]
        else:
            if request.get("aggregates") or request.get("groupBy"):
                raise ValueError("Aggregate results may be queried or exported as a JSON summary")
            result = {"columns": columns}
            target = acl.check(output, write=True, directory=bool(partitions))
            if target.exists():
                raise ValueError("Provide a new destination")
            if not partitions:
                expected = {"csv": ".csv", "parquet": ".parquet", "geoparquet": ".parquet", "filegdb": ".gdb"}
                if target.suffix.lower() != expected[format_name]:
                    raise ValueError(f"Use a {expected[format_name]} destination")
            for name in columns:
                _check_exact_type(schema.field(name).type)
            sql = "SELECT " + ", ".join(map(_ident, columns)) + " FROM read_parquet(?) AS source" + where
            reader = connection.execute(sql, [str(source), *values]).fetch_record_batch(16384)
            target.parent.mkdir(parents=True, exist_ok=True)
            if format_name == "csv":
                row_count_out = _write_csv(reader, target, columns)
                changes = [{"field": name, "from": str(schema.field(name).type), "to": "CSV text"} for name in columns]
                outputs = [target]
            else:
                if partitions:
                    target.mkdir(exist_ok=False)
                parquet = Path(scratch) / "filegdb_input.parquet" if format_name == "filegdb" else target
                output_schema = _export_schema(schema, columns, geo, "geoparquet" if format_name == "filegdb" else format_name)
                outputs, partition_info, row_count_out, observed = _write_parquet(reader, parquet, output_schema, partitions, geo)
                dimensions = _dimensions(geo, columns, observed)
        timings["filterExportMs"] = _elapsed(filtering)
    if format_name == "filegdb":
        conversion = perf_counter()
        feature_class, changes, actual = _convert_filegdb(arcpy, outputs[0], target, columns, schema, geo, row_count_out, dimensions)
        dimensions[geo["primary_column"]] = actual
        outputs = [target, feature_class]
        timings["proConvertMs"] = _elapsed(conversion)
    primary = geo["primary_column"] if geo else None
    if not dimensions and format_name in ("query", "json", "csv"):
        dimensions = _dimensions(geo, result["columns"], {})
    fidelity = {"rowCountIn": row_count, "rowCountOut": row_count_out,
                "crsPreserved": (format_name in ("geoparquet", "filegdb")) if geo else None,
                "zDimension": dimensions.get(primary, {}).get("zDimension"),
                "mDimension": dimensions.get(primary, {}).get("mDimension"), "geometryDimensions": dimensions,
                "fieldTypeChanges": changes}
    result.update({"format": format_name, "executionPath": path, "spatialExtensionAvailable": spatial,
                   "timings": timings, "timingBasis": {"scanMs": "Parquet footer, schema and predicates",
                   "filterExportMs": "Fused DuckDB data scan, filtering and export; JSON adds summary write",
                   "proConvertMs": "ArcPy FileGDB conversion and readback"},
                   "fidelity": fidelity, "sourceGeometryMetadata": geo, "partitions": partition_info,
                   "bboxSemantics": "candidate_intersection_in_source_xy" if "bbox" in request else None,
                   "jsonEncoding": "Binary as hex, high-precision numbers as strings"})
    if format_name == "csv":
        result["formatLimitations"] = ["CSV carries text; geometry is WKB hex when selected. CRS is in this receipt.",
                                       "Null and empty string may be indistinguishable in CSV."]
    if format_name == "json":
        target = acl.check(output, write=True)
        if target.suffix.lower() != ".json":
            raise ValueError("Use a .json destination")
        target.parent.mkdir(parents=True, exist_ok=True)
        writing = perf_counter()
        with target.open("x", encoding="utf-8") as file:
            json.dump(result, file, ensure_ascii=False, allow_nan=False, indent=2)
        timings["filterExportMs"] += _elapsed(writing)
        outputs = [target]
    if partitions:
        manifest = target / "partitions.json"
        with manifest.open("x", encoding="utf-8") as file:
            json.dump(result, file, ensure_ascii=False, allow_nan=False, indent=2)
        outputs = [target, manifest, *outputs]
    return {"openGeo": result, "outputs": list(map(str, outputs))}
