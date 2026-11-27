using System.Globalization;
using System.Text.Json;
using System.Text.RegularExpressions;
using ArcGIS.Core.Data;
using ArcGIS.Core.Geometry;
using ArcGIS.Desktop.Mapping;

namespace ProConnector;

internal static partial class ProTools
{
    private static string QuoteField(SQLSyntax sql, string field)
    {
        var prefix = sql.GetSpecialCharacter(SQLSpecialCharacter.DelimitedIdentifierPrefix);
        var suffix = sql.GetSpecialCharacter(SQLSpecialCharacter.DelimitedIdentifierSuffix);
        if (string.IsNullOrEmpty(prefix) || string.IsNullOrEmpty(suffix)) {
            if (Regex.IsMatch(field, @"\A[\p{L}_][\p{L}\p{Nd}_]*(\.[\p{L}_][\p{L}\p{Nd}_]*)*\z")) return field;
            throw new ArgumentException("INVALID_REQUEST: Data source requires a simple field name");
        }
        return string.Join(".", field.Split('.').Select(part => prefix + part.Replace(suffix, suffix + suffix) + suffix));
    }

    private static string PredicateSql(JsonElement root, TableDefinition definition, SQLSyntax syntax)
    {
        int budget = 256;
        return Visit(root, 0);

        string Visit(JsonElement node, int depth)
        {
            if (--budget < 0 || depth > 16) throw new ArgumentException("INVALID_REQUEST: Predicate exceeds nesting or size limit");
            var op = S(node, "op");
            if (op is "and" or "or") {
                var children = node.GetProperty("children").EnumerateArray().ToArray();
                if (children.Length is < 1 or > 32) throw new ArgumentException("INVALID_REQUEST: and/or require 1..32 children");
                return "(" + string.Join(op == "and" ? " AND " : " OR ", children.Select(child => Visit(child, depth + 1))) + ")";
            }
            if (op == "not") return "(NOT (" + Visit(node.GetProperty("child"), depth + 1) + "))";
            var field = FindField(definition, S(node, "field"));
            var name = QuoteField(syntax, field.Name);
            if (op == "is_null") return name + " IS NULL";
            if (op == "not_null") return name + " IS NOT NULL";
            if (op == "in") {
                var values = node.GetProperty("values").EnumerateArray().ToArray();
                if (values.Length is < 1 or > 100) throw new ArgumentException("INVALID_REQUEST: in requires 1..100 values");
                return name + " IN (" + string.Join(", ", values.Select(value => Literal(syntax, field, value))) + ")";
            }
            var compare = op switch {
                "eq" => "=", "ne" => "<>", "gt" => ">", "ge" => ">=", "lt" => "<", "le" => "<=",
                "like" when field.FieldType == FieldType.String => "LIKE",
                _ => throw new ArgumentException("INVALID_REQUEST: Unsupported operator for field " + field.Name)
            };
            return $"{name} {compare} {Literal(syntax, field, node.GetProperty("value"))}";
        }
    }

    private static string Literal(SQLSyntax syntax, Field field, JsonElement value)
    {
        var text = value.ValueKind == JsonValueKind.String ? value.GetString() : null;
        switch (field.FieldType) {
            case FieldType.String when text is { Length: <= 8192 } && !text.Any(char.IsControl):
                return "'" + text.Replace("'", "''") + "'";
            case FieldType.OID or FieldType.Integer or FieldType.SmallInteger or FieldType.BigInteger:
                if (long.TryParse(text ?? value.GetRawText(), NumberStyles.AllowLeadingSign, CultureInfo.InvariantCulture, out var integer))
                    return integer.ToString(CultureInfo.InvariantCulture);
                break;
            case FieldType.Single or FieldType.Double when value.ValueKind == JsonValueKind.Number && double.IsFinite(value.GetDouble()):
                return value.GetDouble().ToString("R", CultureInfo.InvariantCulture);
            case FieldType.Date when text is not null && value.TryGetDateTime(out var date):
                return syntax.Format(date, SQLDateTimeType.Timestamp);
            case FieldType.DateOnly when DateOnly.TryParseExact(text, "yyyy-MM-dd", CultureInfo.InvariantCulture, DateTimeStyles.None, out var dateOnly):
                return syntax.Format(dateOnly, SQLDateTimeType.Date);
            case FieldType.TimeOnly when TimeOnly.TryParseExact(text, ["HH:mm:ss", "HH:mm:ss.FFFFFFF"], CultureInfo.InvariantCulture, DateTimeStyles.None, out var time):
                return syntax.Format(time, SQLDateTimeType.Time);
            case FieldType.TimestampOffset when text is not null && value.TryGetDateTimeOffset(out var dateOffset):
                return syntax.Format(dateOffset, SQLDateTimeType.Timestamp);
        }
        throw new ArgumentException($"INVALID_REQUEST: Incompatible predicate value for {field.Name} ({field.FieldType})");
    }

    private static long? AfterObjectId(JsonElement value)
    {
        if (value.ValueKind == JsonValueKind.Null) return null;
        if (long.TryParse(value.ValueKind == JsonValueKind.String ? value.GetString() : value.GetRawText(),
            NumberStyles.None, CultureInfo.InvariantCulture, out var oid)) return oid;
        throw new ArgumentException("INVALID_REQUEST: afterObjectId must be a nonnegative Int64 or null for the first page");
    }

    private static SpatialQueryFilter SpatialFeatureFilter(JsonElement value, FeatureLayer layer)
    {
        var hasEnvelope = value.TryGetProperty("envelope", out var env);
        if (hasEnvelope == value.TryGetProperty("geometryJson", out _))
            throw new ArgumentException("INVALID_REQUEST: Supply exactly one envelope or geometryJson");
        Geometry? geometry;
        if (hasEnvelope) {
            var wkid = env.GetProperty("wkid").GetInt32();
            var xmin = env.GetProperty("xmin").GetDouble(); var ymin = env.GetProperty("ymin").GetDouble();
            var xmax = env.GetProperty("xmax").GetDouble(); var ymax = env.GetProperty("ymax").GetDouble();
            if (!double.IsFinite(xmin) || !double.IsFinite(ymin) || !double.IsFinite(xmax) || !double.IsFinite(ymax) ||
                xmin >= xmax || ymin >= ymax || wkid <= 0) throw new ArgumentException("INVALID_REQUEST: Supply a finite, nonempty envelope and positive WKID");
            geometry = EnvelopeBuilderEx.CreateEnvelope(xmin, ymin, xmax, ymax, SpatialReferenceBuilder.CreateSpatialReference(wkid));
        } else {
            geometry = GeometryEngine.Instance.ImportFromJson(JsonImportFlags.JsonImportDefaults, S(value, "geometryJson"));
        }
        using var featureClass = layer.GetFeatureClass();
        using var definition = featureClass.GetDefinition();
        var targetCrs = definition.GetSpatialReference();
        if (geometry is null || geometry.IsEmpty || geometry.SpatialReference is not { } sourceCrs ||
            targetCrs == null || sourceCrs.Name is "Unknown" or "未知" || targetCrs.Name is "Unknown" or "未知")
            throw new ArgumentException("INVALID_REQUEST: Spatial filter and target must have known coordinate reference systems");
        if (!sourceCrs.IsEqual(targetCrs)) throw new ArgumentException("INVALID_REQUEST: Project the spatial filter to the feature class CRS first");
        return new SpatialQueryFilter { FilterGeometry = geometry, SpatialRelationship = (Optional(value, "spatialRelationship") ?? "intersects") switch {
            "intersects" => SpatialRelationship.Intersects, "contains" => SpatialRelationship.Contains,
            "within" => SpatialRelationship.Within, "touches" => SpatialRelationship.Touches, "overlaps" => SpatialRelationship.Overlaps,
            _ => throw new ArgumentException("INVALID_REQUEST: Unsupported spatial relationship")
        } };
    }
}
