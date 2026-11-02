"""Typed and recursive ArcPy parameter validation, safe query allowlists, and materialization."""
import math
from pathlib import Path
import re

QUERY_TOOL_ALLOWLIST = {
    'getcount',
    'getcount_management',
    'getrasterproperties',
    'getrasterproperties_management',
    'getcellvalue',
    'getcellvalue_management',
}

TAGGED_TYPES = {'spatial_reference', 'value_table', 'field_mappings', 'geometry'}


def check_staged_path(root, item_str):
    """Validate that item_str, if it represents a path, does not escape root (resolving junctions)."""
    if isinstance(item_str, Path):
        item_str = str(item_str)
    if not isinstance(item_str, str):
        return
    root = Path(root).resolve()
    s = item_str.strip(' "\'')
    if not s or s == '#':
        return

    p = Path(s)
    is_absolute = p.is_absolute() or bool(re.search(r'^[A-Za-z]:[\\/]|^\\\\', s))
    has_traversal = '..' in p.parts or '..' in s.replace('\\', '/').split('/')

    if is_absolute:
        target = p
    elif has_traversal or '/' in s or '\\' in s or p.suffix != '':
        target = root / p
    else:
        if not (root / p).exists():
            return
        target = root / p

    try:
        resolved = target.resolve()
        if not resolved.is_relative_to(root):
            raise ValueError(f"GP path resolves outside this project: {s}")
    except (ValueError, OSError):
        raise ValueError(f"GP path resolves outside this project: {s}")


def extract_param_paths(value, out=None):
    """Extract all leaf path strings from primitive values, nested lists, and tagged objects."""
    if out is None:
        out = []
    if isinstance(value, (str, Path)):
        for part in str(value).split(';'):
            item = part.strip(' "\'')
            if item and item != '#':
                out.append(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            extract_param_paths(item, out)
    elif isinstance(value, dict):
        tag_type = value.get('type')
        if tag_type == 'value_table':
            for row in value.get('rows', []):
                for cell in row:
                    if isinstance(cell, str):
                        for part in cell.split(';'):
                            item = part.strip(' "\'')
                            if item and item != '#':
                                out.append(item)
        elif tag_type == 'field_mappings':
            for inp in value.get('inputs', []):
                if isinstance(inp, str):
                    for part in inp.split(';'):
                        item = part.strip(' "\'')
                        if item and item != '#':
                            out.append(item)
    return out


def validate_tagged_parameter(root, obj):
    """Validate a tagged parameter dictionary against the frozen contract."""
    if not isinstance(obj, dict):
        raise ValueError("Tagged parameter must be a dictionary")
    tag_type = obj.get('type')
    if tag_type not in TAGGED_TYPES:
        raise ValueError(f"Unsupported tagged parameter type: {tag_type!r}. Allowed: {sorted(TAGGED_TYPES)}")

    allowed_keys = {'type'}
    if tag_type == 'spatial_reference':
        allowed_keys |= {'wkid', 'wkt'}
        extra = set(obj) - allowed_keys
        if extra:
            raise ValueError(f"Unknown keys for spatial_reference: {extra}")
        has_wkid = 'wkid' in obj
        has_wkt = 'wkt' in obj
        if not (has_wkid ^ has_wkt):
            raise ValueError("spatial_reference tagged object must specify exactly one of 'wkid' or 'wkt'")
        if has_wkid:
            wkid = obj['wkid']
            if isinstance(wkid, bool) or not isinstance(wkid, int) or wkid <= 0:
                raise ValueError(f"spatial_reference wkid must be a positive integer, got {wkid!r}")
        if has_wkt:
            wkt = obj['wkt']
            if not isinstance(wkt, str) or not (1 <= len(wkt) <= 131072):
                raise ValueError("spatial_reference wkt must be a non-empty string up to 131072 characters")

    elif tag_type == 'value_table':
        allowed_keys |= {'columns', 'rows'}
        extra = set(obj) - allowed_keys
        if extra:
            raise ValueError(f"Unknown keys for value_table: {extra}")
        columns = obj.get('columns')
        rows = obj.get('rows')
        if not isinstance(columns, list) or len(columns) == 0 or len(columns) > 256:
            raise ValueError("value_table 'columns' must be a non-empty list of up to 256 strings")
        if not all(isinstance(c, str) and len(c) > 0 for c in columns):
            raise ValueError("All value_table columns must be non-empty strings")
        if not isinstance(rows, list) or len(rows) > 10000:
            raise ValueError("value_table 'rows' must be a list of up to 10000 rows")
        for row in rows:
            if not isinstance(row, list) or len(row) != len(columns):
                raise ValueError(f"ValueTable rows must match the declared columns length ({len(columns)})")
            for cell in row:
                if cell is not None and not isinstance(cell, (str, int, float, bool)):
                    raise ValueError(f"ValueTable cells must be primitive scalars, got {type(cell).__name__}")
                if isinstance(cell, float) and not math.isfinite(cell):
                    raise ValueError("ValueTable numeric cells must be finite numbers")
                if isinstance(cell, str):
                    for part in cell.split(';'):
                        check_staged_path(root, part)

    elif tag_type == 'field_mappings':
        allowed_keys |= {'value', 'inputs'}
        extra = set(obj) - allowed_keys
        if extra:
            raise ValueError(f"Unknown keys for field_mappings: {extra}")
        val = obj.get('value')
        inputs = obj.get('inputs')
        if not isinstance(val, str) or not (1 <= len(val) <= 1048576):
            raise ValueError("field_mappings 'value' must be a non-empty string up to 1048576 characters")
        if not isinstance(inputs, list) or len(inputs) == 0 or len(inputs) > 256:
            raise ValueError("field_mappings 'inputs' must be a non-empty list of up to 256 staged paths")
        if not all(isinstance(p, str) and len(p) > 0 for p in inputs):
            raise ValueError("All field_mappings inputs must be non-empty strings")
        for inp in inputs:
            for part in inp.split(';'):
                check_staged_path(root, part)

    elif tag_type == 'geometry':
        allowed_keys |= {'json'}
        extra = set(obj) - allowed_keys
        if extra:
            raise ValueError(f"Unknown keys for geometry: {extra}")
        geom_json = obj.get('json')
        if not isinstance(geom_json, dict) or not geom_json:
            raise ValueError("geometry 'json' must be a non-empty dictionary representing Esri geometry JSON")


def validate_parameter(root, value):
    """Validate a single parameter (primitive, recursive list, or tagged object)."""
    if value is None or isinstance(value, bool):
        return
    elif isinstance(value, (int, float)):
        if isinstance(value, float) and not math.isfinite(value):
            raise ValueError("Parameter numbers must be finite")
        return
    elif isinstance(value, Path):
        check_staged_path(root, str(value))
    elif isinstance(value, str):
        for part in value.split(';'):
            check_staged_path(root, part)
    elif isinstance(value, (list, tuple)):
        for item in value:
            validate_parameter(root, item)
    elif isinstance(value, dict):
        validate_tagged_parameter(root, value)
    else:
        raise ValueError(f"Unsupported parameter type: {type(value).__name__}")


def materialize_parameter(arcpy, value, root=None):
    """Use the installed, documented ArcPy constructors once; fail visibly."""
    if isinstance(value, (list, tuple)):
        return [materialize_parameter(arcpy, item, root) for item in value]
    if not isinstance(value, dict):
        return str(value) if isinstance(value, Path) else value
    tag = value['type']
    if tag == 'spatial_reference':
        return arcpy.SpatialReference(value['wkid']) if 'wkid' in value else arcpy.SpatialReference(text=value['wkt'])
    if tag == 'value_table':
        # ArcPy 3.7 ValueTable takes a column COUNT. Native tool metadata
        # determines column datatypes; preserve scalar cells and row boundaries.
        table = arcpy.ValueTable(len(value['columns']))
        for row in value['rows']:
            table.addRow(row)
        return table
    if tag == 'field_mappings':
        mapping = arcpy.FieldMappings()
        mapping.loadFromString(value['value'])
        if root is not None:
            declared = {str(Path(p).resolve()).casefold() for p in value['inputs']}
            for i in range(mapping.fieldCount):
                field = mapping.getFieldMap(i)
                for j in range(field.inputFieldCount):
                    source = field.getInputTableName(j)
                    check_staged_path(root, source)
                    if str(Path(source).resolve()).casefold() not in declared:
                        raise ValueError('FieldMappings source is not in its frozen inputs: ' + source)
        return mapping
    if tag == 'geometry':
        return arcpy.AsShape(value['json'], True)
    raise ValueError('Unsupported tagged parameter')
