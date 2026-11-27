using System.Collections;
using System.Globalization;
using System.Text.Json;
using ArcGIS.Core.Arcade;
using ArcGIS.Core.CIM;
using ArcGIS.Core.Data;
using ArcGIS.Core.Geometry;
using ArcGIS.Desktop.Core;
using ArcGIS.Desktop.Editing;
using ArcGIS.Desktop.Mapping;

namespace ProConnector;

internal static partial class ProTools
{
    private static object? ArcadeJson(JsonElement value) => value.ValueKind switch {
        JsonValueKind.Null => null,
        JsonValueKind.True => true,
        JsonValueKind.False => false,
        JsonValueKind.String => value.GetString(),
        JsonValueKind.Number => value.TryGetInt64(out var integer) ? integer : value.GetDouble(),
        JsonValueKind.Object => value.EnumerateObject().ToDictionary(p => p.Name, p => ArcadeJson(p.Value)),
        _ => throw new ArgumentException("Arcade bindings support JSON scalars and dictionaries; arrays require an explicit Arcade expression")
    };

    private static object? ArcadeResultValue(object? value, int depth = 0)
    {
        if (depth > 20) throw new InvalidOperationException("Arcade result nesting exceeds response limit");
        if (value is null or DBNull) return null;
        if (value is string or bool or int or short) return value;
        if (value is long integer) return Math.Abs((double)integer) > 9007199254740991 ? integer.ToString(CultureInfo.InvariantCulture) : integer;
        if (value is double number) return double.IsFinite(number) ? number : null;
        if (value is float single) return float.IsFinite(single) ? single : null;
        if (value is DateTime date) return date.ToString("O");
        if (value is Geometry geometry) return new { geometryJson = geometry.ToJson() };
        if (value is IDictionary dictionary) {
            var result = new Dictionary<string, object?>();
            foreach (DictionaryEntry pair in dictionary) result[Convert.ToString(pair.Key, CultureInfo.InvariantCulture)!] = ArcadeResultValue(pair.Value, depth + 1);
            return result;
        }
        if (value is IEnumerable sequence) return sequence.Cast<object?>().Select(v => ArcadeResultValue(v, depth + 1)).Take(10001).ToArray() is var items && items.Length <= 10000 ? items : throw new InvalidOperationException("Arcade result exceeds item limit");
        throw new InvalidOperationException("Unsupported Arcade result type: " + value.GetType().FullName);
    }

    private static object EvaluateArcade(JsonElement request)
    {
        Guard(request);
        var expression = S(request, "expression");
        if (expression.Length > 65536) throw new ArgumentException("Expression exceeds 65536 characters");
        var profileName = Optional(request, "profile") ?? "restricted";
        var profile = profileName switch { "restricted" => ArcadeProfile.Restricted,
            "unrestricted" => ArcadeProfile.Unrestricted, _ => throw new ArgumentException("Unknown Arcade profile") };
        var info = new CIMExpressionInfo { Name = "Agent expression", Title = "Agent expression", Expression = expression };
        var engine = ArcadeScriptEngine.Instance;
        using var evaluator = engine.CreateEvaluator(info, profile);
        var variables = new List<KeyValuePair<string, object>>();
        if (request.TryGetProperty("variables", out var bindings)) foreach (var binding in bindings.EnumerateObject())
            variables.Add(new KeyValuePair<string, object>(binding.Name, ArcadeJson(binding.Value)!));
        using var result = evaluator.Evaluate(variables);
        var value = ArcadeResultValue(result.GetResult());
        if (JsonSerializer.Serialize(value).Length > 1024 * 1024) throw new InvalidOperationException("Arcade result exceeds response limit");
        return new { value, engineVersion = engine.GetVersion(), requiredVersion = engine.GetRequiredVersion(info, profile),
            profile = profileName, profileVariables = evaluator.ProfileVariablesUsed, saved = false };
    }

    private static object EditFeatureBatch(JsonElement request)
    {
        Confirm(request); Guard(request);
        if (!Project.Current.IsEditingEnabled) throw new InvalidOperationException("Enable editing in Pro first");
        var layer = Layer(request) as FeatureLayer ?? throw new ArgumentException("Target must be a feature layer");
        using var table = layer.GetTable();
        using var definition = table.GetDefinition();
        var updates = request.GetProperty("updates").EnumerateArray().ToArray();
        var creates = request.TryGetProperty("creates", out var added) ? added.EnumerateArray().ToArray() : [];
        if (updates.Length + creates.Length is < 1 or > 100) throw new ArgumentException("Provide 1..100 edits in one batch");
        var pending = new Dictionary<long, (Dictionary<string, object> Changes, JsonElement Expected)>();
        foreach (var update in updates) {
            var oid = long.Parse(S(update, "objectId"), CultureInfo.InvariantCulture);
            var changes = EditValues(update.GetProperty("values"), definition);
            var expected = update.GetProperty("expectedValues");
            foreach (var field in changes.Keys) if (!expected.TryGetProperty(field, out _)) throw new ArgumentException("Each changed field requires an expected value: " + field);
            if (oid < 0 || !pending.TryAdd(oid, (changes, expected))) throw new ArgumentException("Object IDs must be unique nonnegative Int64 strings");
        }
        var before = new Dictionary<long, Dictionary<string, object?>>();
        if (pending.Count > 0) {
            using var cursor = layer.Search(new QueryFilter { ObjectIDs = pending.Keys.ToArray() });
            while (cursor.MoveNext()) {
                using var row = cursor.Current;
                var oid = row.GetObjectID();
                var update = pending[oid];
                foreach (var value in update.Expected.EnumerateObject()) {
                    var field = FindField(definition, value.Name);
                    if (!Matches(row[field.Name], value.Value)) {
                        var detail = "Concurrent change or expected value mismatch: " + oid + "/" + field.Name;
                        AgentCompanionState.RecordConflict(detail, layer.URI, null, Optional(request, "operationKey"));
                        throw new InvalidOperationException(detail);
                    }
                }
                before.Add(oid, update.Changes.Keys.ToDictionary(k => k, k => Value(row[k])));
            }
            if (before.Count != pending.Count) throw new ArgumentException("INVALID_REQUEST: Object ID not found in target layer: " +
                pending.Keys.First(oid => !before.ContainsKey(oid)));
        }
        var newFeatures = new List<(Geometry Geometry, Dictionary<string, object> Values)>();
        using var featureClass = layer.GetFeatureClass();
        using var featureDefinition = featureClass.GetDefinition();
        foreach (var create in creates) {
            var values = EditValues(create.GetProperty("values"), definition, true);
            var geometry = GeometryEngine.Instance.ImportFromJson(JsonImportFlags.JsonImportDefaults, S(create, "geometryJson"));
            if (geometry is null || geometry.IsEmpty || geometry.SpatialReference is null ||
                geometry.GeometryType != featureDefinition.GetShapeType() || !geometry.SpatialReference.IsEqual(featureDefinition.GetSpatialReference()))
                throw new ArgumentException("Create geometry must be nonempty and match target shape type and CRS");
            newFeatures.Add((geometry, values));
        }
        var operation = NewEditOperation(request, "Agent: atomic feature batch");
        foreach (var row in pending) operation.Modify(layer, row.Key, row.Value.Changes);
        var tokens = newFeatures.Select(row => operation.Create(layer, row.Geometry, row.Values)).ToArray();
        ExecuteEditOperation(request, operation, layer);
        var expectedRows = pending.ToDictionary(row => row.Key, row => row.Value.Changes);
        for (var i = 0; i < tokens.Length; i++)
            if (tokens[i].ObjectID is long oid) expectedRows[oid] = newFeatures[i].Values;
        var readback = new Dictionary<long, Dictionary<string, object?>>();
        var matched = expectedRows.Count == pending.Count + tokens.Length;
        if (expectedRows.Count > 0) {
            using var cursor = layer.Search(new QueryFilter { ObjectIDs = expectedRows.Keys.ToArray() });
            while (cursor.MoveNext()) {
                using var actual = cursor.Current;
                var oid = actual.GetObjectID();
                var changes = expectedRows[oid];
                var values = changes.Keys.ToDictionary(k => k, k => Value(actual[k]));
                if (JsonSerializer.Serialize(values) != JsonSerializer.Serialize(changes.ToDictionary(p => p.Key, p => Value(p.Value)))) matched = false;
                readback.Add(oid, values);
            }
        }
        matched &= readback.Count == expectedRows.Count;
        var rows = pending.Keys.Where(readback.ContainsKey).Select(oid => new { objectId = oid.ToString(CultureInfo.InvariantCulture),
            before = before[oid], after = readback[oid] }).ToArray();
        return new { modified = pending.Count, created = tokens.Select(t => t.ObjectID?.ToString(CultureInfo.InvariantCulture)).ToArray(),
            saved = false, rows, readbackMatches = matched, verification_status = matched ? "passed" : "failed",
            operation = operation.Name, note = "One atomic edit; no other pending edits were saved or discarded. Use Pro Undo before explicitly saving." };
    }
}
