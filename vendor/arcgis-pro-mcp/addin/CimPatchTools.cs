using System.Globalization;
using System.Text.Json;
using System.Text.Json.Nodes;
using System.Text.RegularExpressions;
using ArcGIS.Core.CIM;
using ArcGIS.Desktop.Core;
using ArcGIS.Desktop.Layouts;
using ArcGIS.Desktop.Mapping;

namespace ProConnector;

internal static partial class ProTools
{
    private static object PatchCim(JsonElement request)
    {
        Confirm(request);
        var layerUri = Optional(request, "layerUri");
        var mapUri = Optional(request, "mapUri");
        var layoutUri = Optional(request, "layoutUri");
        if (new[] { layerUri, mapUri, layoutUri }.Count(uri => !string.IsNullOrWhiteSpace(uri)) != 1)
            throw new ArgumentException("INVALID_REQUEST: Supply exactly one layerUri, mapUri or layoutUri");
        if (mapUri != null) {
            var map = Project.Current.GetItems<MapProjectItem>().Select(item => item.GetMap()).SingleOrDefault(m => m.URI == mapUri)
                ?? throw new ArgumentException("INVALID_REQUEST: Map URI not found");
            return ApplyCimPatch(request, "mapUri", mapUri, map.GetDefinition, map.SetDefinition);
        }
        if (layoutUri != null) {
            var layout = Project.Current.GetItems<LayoutProjectItem>().SingleOrDefault(item => item.Path == layoutUri)?.GetLayout()
                ?? throw new ArgumentException("INVALID_REQUEST: Layout URI not found");
            return ApplyCimPatch(request, "layoutUri", layoutUri, layout.GetDefinition, layout.SetDefinition);
        }
        var layer = Layer(request);
        return ApplyCimPatch(request, "layerUri", layer.URI, layer.GetDefinition, layer.SetDefinition, layer.Map?.URI);
    }

    private static object ApplyCimPatch<T>(JsonElement request, string uriKey, string uri, Func<T> get, Action<T> set,
        string? ownerMap = null) where T : CIMObject
    {
        var original = get();
        var before = original.ToJson();
        var beforeDigest = Hash(before);
        if (Optional(request, "expectedDigest") is string digest && !beforeDigest.Equals(digest, StringComparison.OrdinalIgnoreCase))
            throw CimConflict(request, uri, "", "CIM digest changed");
        var document = JsonNode.Parse(before) ?? throw new InvalidOperationException("CIM definition is empty");
        if (request.TryGetProperty("expectedValues", out var expected)) foreach (var pair in expected.EnumerateObject()) {
            if (!TryResolve(document, PointerSegments(pair.Name), out var actual) || !JsonNode.DeepEquals(actual, JsonNode.Parse(pair.Value.GetRawText())))
                throw CimConflict(request, uri, pair.Name, "Expected CIM value changed");
        }

        var operations = request.GetProperty("operations").EnumerateArray().ToArray();
        if (operations.Length is < 1 or > 128) throw new ArgumentException("INVALID_REQUEST: Supply 1..128 CIM operations");
        var inverse = new List<JsonObject>();
        foreach (var operation in operations) {
            var op = S(operation, "op");
            // The empty pointer denotes the document root.
            var pointer = operation.GetProperty("path").GetString() ?? throw new ArgumentException("INVALID_REQUEST: Expected a JSON Pointer");
            var value = op == "remove" ? null : JsonNode.Parse(operation.GetProperty("value").GetRawText());
            inverse.Add(ApplyCimOperation(ref document, op, pointer, value));
        }
        if (document is not JsonObject || CIMObject.FromJson(document.ToJsonString()) is not T updated || updated.GetType() != original.GetType())
            throw new ArgumentException("INVALID_REQUEST: A patch must preserve the target CIM definition type");
        AgentCompanionState.ThrowIfPaused();
        set(updated);
        WorldStateTracker.MarkChanged([uri, ownerMap]);
        var after = get().ToJson();
        var matched = JsonNode.DeepEquals(JsonNode.Parse(after), document);
        inverse.Reverse();
        return new Dictionary<string, object> {
            [uriKey] = uri, ["beforeDigest"] = beforeDigest, ["afterDigest"] = Hash(after), ["inverseOperations"] = inverse,
            ["appliedCount"] = operations.Length, ["saved"] = false, ["readbackMatches"] = matched,
            ["verification_status"] = matched ? "passed" : "failed"
        };
    }

    private static InvalidOperationException CimConflict(JsonElement request, string uri, string pointer, string detail)
    {
        AgentCompanionState.RecordConflict(detail, uri, pointer, Optional(request, "operationKey"));
        return new InvalidOperationException("CIM_CONFLICT: " + (pointer.Length == 0 ? "<root>" : pointer));
    }

    private static string[] PointerSegments(string pointer)
    {
        if (pointer.Length == 0) return [];
        if (pointer.Length > 4096 || pointer[0] != '/' || Regex.IsMatch(pointer, "~(?![01])"))
            throw new ArgumentException("INVALID_REQUEST: Invalid CIM JSON Pointer: " + pointer);
        return pointer[1..].Split('/').Select(part => part.Replace("~1", "/").Replace("~0", "~")).ToArray();
    }

    private static int ArrayIndex(string token) =>
        token.Length > 0 && (token.Length == 1 || token[0] != '0') &&
        int.TryParse(token, NumberStyles.None, CultureInfo.InvariantCulture, out var index) ? index : -1;

    private static bool TryResolve(JsonNode? document, ReadOnlySpan<string> path, out JsonNode? value)
    {
        value = document;
        foreach (var part in path) {
            if (value is JsonObject obj && obj.TryGetPropertyValue(part, out var child)) value = child;
            else if (value is JsonArray array && ArrayIndex(part) is var index && index >= 0 && index < array.Count) value = array[index];
            else return false;
        }
        return true;
    }

    private static JsonObject ApplyCimOperation(ref JsonNode document, string op, string pointer, JsonNode? value)
    {
        if (op is not ("add" or "replace" or "remove")) throw new ArgumentException("INVALID_REQUEST: CIM patch supports add, replace and remove");
        var parts = PointerSegments(pointer);
        JsonObject Inverse(string action, string path, JsonNode? previous = null) {
            var result = new JsonObject { ["op"] = action, ["path"] = path };
            if (action != "remove") result["value"] = previous?.DeepClone();
            return result;
        }
        if (parts.Length == 0 && op != "remove" && value is JsonObject) {
            var undo = Inverse("replace", pointer, document);
            document = value;
            return undo;
        }
        if (parts.Length != 0 && TryResolve(document, parts.AsSpan(0, parts.Length - 1), out var parent)) {
            var key = parts[^1];
            if (parent is JsonObject obj) {
                var exists = obj.TryGetPropertyValue(key, out var previous);
                if (exists || op == "add") {
                    var undo = op == "remove" ? Inverse("add", pointer, previous) : exists
                        ? Inverse("replace", pointer, previous) : Inverse("remove", pointer);
                    if (op == "remove") obj.Remove(key); else obj[key] = value;
                    return undo;
                }
            }
            if (parent is JsonArray array) {
                var index = key == "-" && op == "add" ? array.Count : ArrayIndex(key);
                if (index >= 0 && op == "add" && index <= array.Count) {
                    array.Insert(index, value);
                    return Inverse("remove", pointer[..(pointer.LastIndexOf('/') + 1)] + index.ToString(CultureInfo.InvariantCulture));
                }
                if (index >= 0 && index < array.Count && op != "add") {
                    var undo = Inverse(op == "remove" ? "add" : "replace", pointer, array[index]);
                    if (op == "remove") array.RemoveAt(index); else array[index] = value;
                    return undo;
                }
            }
        }
        throw new ArgumentException("INVALID_REQUEST: Invalid CIM patch target: " + pointer);
    }
}
