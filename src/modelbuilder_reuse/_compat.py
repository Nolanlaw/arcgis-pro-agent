"""Datatype helpers reused from the pinned upstream toolbox.py; project registration is disabled."""
import keyword
import re
DATATYPES: dict[str, str] = {
    "feature_class": "DEFeatureClass",
    "feature_layer": "GPFeatureLayer",
    "raster": "DERasterDataset",
    "raster_layer": "GPRasterLayer",
    "table": "DETable",
    "table_view": "GPTableView",
    "dataset": "DEDatasetType",
    "workspace": "DEWorkspace",
    "folder": "DEFolder",
    "file": "DEFile",
    "field": "Field",
    "sql_expression": "GPSQLExpression",
    "string": "GPString",
    "long": "GPLong",
    "double": "GPDouble",
    "boolean": "GPBoolean",
    "date": "GPDate",
    "linear_unit": "GPLinearUnit",
    "spatial_reference": "GPSpatialReference",
    "extent": "GPExtent",
    "point": "GPPoint",
    "value_table": "GPValueTable",
    "coded_value_domain": "GPCodedValueDomain",
    "multivalue_string": "GPString",
    "layer": "GPLayer",
    "map": "GPMap",
    "cell_size": "analysis_cell_size",
    "composite": "GPComposite",
}


_IDENT = re.compile(r"[^0-9a-zA-Z_]")


def _identifier(text: str, fallback: str = "Tool") -> str:
    """Turn any label into a safe Python class/parameter identifier."""
    cleaned = _IDENT.sub("_", str(text or "").strip())
    cleaned = re.sub(r"_+", "_", cleaned).strip("_")
    if not cleaned or cleaned[0].isdigit():
        cleaned = f"{fallback}_{cleaned}" if cleaned else fallback
    if keyword.iskeyword(cleaned):
        cleaned = f"{cleaned}_"
    return cleaned


def _resolve_datatype(raw: str) -> str | None:
    """Accept either a friendly alias ('feature_class') or a raw GP type."""
    if not raw:
        return None
    key = str(raw).strip()
    if key in DATATYPES:
        return DATATYPES[key]
    lowered = key.lower()
    if lowered in DATATYPES:
        return DATATYPES[lowered]
    # A raw GP datatype the caller knows is valid (DEFeatureClass, GPString…).
    if re.fullmatch(r"(DE|GP)[A-Za-z]+|Field|analysis_cell_size", key):
        return key
    return None


class register:
    @staticmethod
    def attach(result, path, enabled):
        if enabled:
            raise ValueError("Project registration is handled by the existing native connector")
        return result
