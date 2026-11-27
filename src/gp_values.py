"""Typed and recursive ArcPy parameter validation, safe query allowlists, and materialization."""
import math
from pathlib import Path
import re
from core.mount_acl import MountACL, dataset_container

QUERY_TOOL_ALLOWLIST = {
    'getcount',
    'getcount_management',
    'getrasterproperties',
    'getrasterproperties_management',
    'getcellvalue',
    'getcellvalue_management',
}

TAGGED_TYPES = {'spatial_reference', 'value_table', 'field_mappings', 'geometry'}


def check_staged_path(root, item_str, *, acl=None, directory=False):
    """Return the guarded path for path-like scalars, leaving ordinary GP strings alone."""
    if isinstance(item_str, Path):
        item_str = str(item_str)
    if not isinstance(item_str, str):
        return
    acl = acl if acl is not None else MountACL(root)
    s = item_str.strip(' "\'')
    if not s or s == '#':
        return

    p = Path(s)
    if p.is_absolute() or bool(re.search(r'^[A-Za-z]:|[\\/]', s)) or p.suffix or (acl.root / p).exists():
        return acl.check(s, directory=directory)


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


def validate_tagged_parameter(root, obj, *, acl=None):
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
                        check_staged_path(root, part, acl=acl)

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
                check_staged_path(root, part, acl=acl)

    elif tag_type == 'geometry':
        allowed_keys |= {'json'}
        extra = set(obj) - allowed_keys
        if extra:
            raise ValueError(f"Unknown keys for geometry: {extra}")
        geom_json = obj.get('json')
        if not isinstance(geom_json, dict) or not geom_json:
            raise ValueError("geometry 'json' must be a non-empty dictionary representing Esri geometry JSON")


def validate_parameter(root, value, *, acl=None, directory=False):
    """Validate a single parameter (primitive, recursive list, or tagged object)."""
    if value is None or isinstance(value, bool):
        return
    elif isinstance(value, (int, float)):
        if isinstance(value, float) and not math.isfinite(value):
            raise ValueError("Parameter numbers must be finite")
        return
    elif isinstance(value, Path):
        check_staged_path(root, str(value), acl=acl, directory=directory)
    elif isinstance(value, str):
        for part in value.split(';'):
            check_staged_path(root, part, acl=acl, directory=directory)
    elif isinstance(value, (list, tuple)):
        for item in value:
            validate_parameter(root, item, acl=acl)
    elif isinstance(value, dict):
        validate_tagged_parameter(root, value, acl=acl)
    else:
        raise ValueError(f"Unsupported parameter type: {type(value).__name__}")


def bind_scalar_path(root, value, acl):
    """Bind physical input spellings before ArcPy applies its own workspace."""
    if root is None or not isinstance(value, (str, Path)):
        return str(value) if isinstance(value, Path) else value

    def bind(part):
        unquoted = part.strip(' "\'')
        token = Path(unquoted)
        if not unquoted or not (token.is_absolute() or token.suffix or re.search(r"[\\/]", unquoted)):
            return part
        resolved = check_staged_path(root, part, acl=acl)
        if resolved is None or not dataset_container(resolved).exists():
            return part
        quote = part.strip()[:1]
        return quote + str(resolved) + quote if quote in ('"', "'") else str(resolved)

    return ";".join(bind(part) for part in str(value).split(";"))


def materialize_parameter(arcpy, value, root=None, *, acl=None):
    """Use the installed, documented ArcPy constructors once; fail visibly."""
    if isinstance(value, (list, tuple)):
        return [materialize_parameter(arcpy, item, root, acl=acl) for item in value]
    if not isinstance(value, dict):
        return bind_scalar_path(root, value, acl)
    tag = value['type']
    if tag == 'spatial_reference':
        return arcpy.SpatialReference(value['wkid']) if 'wkid' in value else arcpy.SpatialReference(text=value['wkt'])
    if tag == 'value_table':
        # ArcPy 3.7 ValueTable takes a column COUNT. Native tool metadata
        # determines column datatypes; preserve scalar cells and row boundaries.
        table = arcpy.ValueTable(len(value['columns']))
        for row in value['rows']:
            table.addRow([bind_scalar_path(root, cell, acl) for cell in row])
        return table
    if tag == 'field_mappings':
        mapping = arcpy.FieldMappings()
        mapping.loadFromString(value['value'])
        if root is not None:
            acl = acl if acl is not None else MountACL(root)
            declared = {str(acl.check(p)).casefold() for p in value['inputs']}
            for i in range(mapping.fieldCount):
                field = mapping.getFieldMap(i)
                for j in range(field.inputFieldCount):
                    source = field.getInputTableName(j)
                    if str(acl.check(source)).casefold() not in declared:
                        raise ValueError('FieldMappings source is not in its frozen inputs: ' + source)
        return mapping
    if tag == 'geometry':
        return arcpy.AsShape(value['json'], True)
    raise ValueError('Unsupported tagged parameter')
