using System.Diagnostics;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using ArcGIS.Core.CIM;
using ArcGIS.Core.Data;
using ArcGIS.Desktop.Core;
using ArcGIS.Desktop.Core.Geoprocessing;
using ArcGIS.Desktop.Framework.Threading.Tasks;
using ArcGIS.Desktop.Mapping;

namespace ProConnector;

// Context hashes are observations, not database transaction versions.
internal static partial class ProTools
{
    internal static readonly string InstanceHandle = $"{Environment.ProcessId}:{Process.GetCurrentProcess().StartTime.ToUniversalTime().Ticks}";
    internal static readonly System.Collections.Concurrent.ConcurrentDictionary<string, CancellationTokenSource> Cancellations = new();
    internal static string Hash(string value) => Convert.ToHexString(SHA256.HashData(Encoding.UTF8.GetBytes(value))).ToLowerInvariant();
    private static object Context(JsonElement r)
    {
        var map = MapView.Active?.Map;
        var layers = map?.GetLayersAsFlattenedList().ToList() ?? new List<Layer>();
        var targetUris = new HashSet<string>();
        if (Optional(r, "layerUri") is string layerUri) targetUris.Add(layerUri);
        foreach (var key in new[] { "inputLayerUris", "targetLayerUris" })
            if (r.TryGetProperty(key, out var uris)) foreach (var uri in uris.EnumerateArray()) targetUris.Add(uri.GetString()!);
        var ids = Ids(r); var targetData = new List<object>();
        var purpose = Optional(r, "contextPurpose");
        var editingRelevant = purpose == null || purpose is "update_attributes" or "create_feature" or "save_edits" or "set_editing_enabled";
        var pendingRelevant = purpose == null || purpose is "save_edits" or "save_project";
        var cameraRelevant = purpose == null || purpose is "set_camera" or "zoom_to" or "export_map";
        foreach (var uri in targetUris.Order()) {
            var fl = layers.SingleOrDefault(l => l.URI == uri) as FeatureLayer ?? throw new ArgumentException("Target feature layer not found in active map");
            using var table = fl.GetTable(); using var def = table.GetDefinition(); using var sel = fl.GetSelection();
            var selected = sel.GetObjectIDs().Order().ToArray(); var trackedIds = ids.Length > 0 ? ids : selected;
            if (B(r, "snapshotAllRows")) {
                var allIds = new List<long>();
                using var all = fl.Search(new QueryFilter { SubFields = def.GetObjectIDField() });
                while (all.MoveNext()) { using var row = all.Current; allIds.Add(row.GetObjectID());
                    if (allIds.Count > 1000) throw new InvalidOperationException("Freeze this large full input to a task-owned snapshot; native content comparison is limited to 1000 rows"); }
                trackedIds = allIds.Order().ToArray();
            }
            if (trackedIds.Length > 1000) throw new InvalidOperationException("Freeze large selected inputs before preparing; at most 1000 exact target rows");
            var rows = new List<object>();
            if (trackedIds.Length > 0) {
                using var cur = fl.Search(new QueryFilter { ObjectIDs = trackedIds });
                while (cur.MoveNext()) {
                    using var row = cur.Current;
                    rows.Add(new { oid = row.GetObjectID(), attributes = def.GetFields().Where(f => f.FieldType is not (FieldType.Geometry or FieldType.Blob or FieldType.Raster)).ToDictionary(f => f.Name, f => Value(row[f.Name])),
                        geometry = row is Feature feature ? feature.GetShape()?.ToJson() : null });
                }
            }
            targetData.Add(new { uri, source = SourceInfo(fl), count = table.GetCount(), selected, rowDigest = Hash(JsonSerializer.Serialize(rows)),
                trackedRows = rows.Count, rowCoverage = B(r, "snapshotAllRows") ? "all rows satisfying definition query; explicit snapshotAllRows" : trackedIds.Length > 0 ? "explicit object IDs or selection" : "identity/schema/count only; external full-table changes are not completely detected" });
        }
        var state = new {
            software = "ArcGISPro", protocol = "arcgis-pro-agent/v1", instanceHandle = InstanceHandle, processId = Environment.ProcessId,
            contextPurpose = purpose ?? "inspection",
            projectPath = Project.Current.Path, hasEdits = pendingRelevant ? (bool?)Project.Current.HasEdits : null, editingEnabled = editingRelevant ? (bool?)Project.Current.IsEditingEnabled : null,
            map = map == null ? null : new { uri = map.URI, name = map.Name, type = map.MapType.ToString(), wkid = map.SpatialReference?.Wkid },
            camera = cameraRelevant && MapView.Active?.Camera is { } camera ? CameraInfo(camera) : null,
            layers = layers.Select(l => new { identity = LayerInfo(l), source = SourceInfo(l), definitionDigest = Hash(l.GetDefinition().ToJson()), selectionCount = l is FeatureLayer fl ? fl.SelectionCount : 0 }).ToArray(),
            layouts = Project.Current.GetItems<ArcGIS.Desktop.Layouts.LayoutProjectItem>().Select(i => new { name = i.Name, uri = i.Path, digest = Hash(i.GetLayout().GetDefinition().ToJson()) }).ToArray(), targets = targetData
        };
        return new { fingerprint = Hash(JsonSerializer.Serialize(state)), state };
    }
    internal static void GuardProject(JsonElement r)
    {
        GuardHandshake(r);
        if (Optional(r, "requestDeadlineUtc") is string deadline && DateTimeOffset.UtcNow > DateTimeOffset.Parse(deadline)) throw new InvalidOperationException("EXPIRED_REQUEST: queued request cannot execute after its deadline");
        if (Optional(r, "expectedInstance") is string instance && instance != InstanceHandle) throw new InvalidOperationException("STALE_INSTANCE: Pro was restarted");
        if (Optional(r, "expectedProject") is string project && !System.IO.Path.GetFullPath(project).Equals(System.IO.Path.GetFullPath(Project.Current.Path), StringComparison.OrdinalIgnoreCase)) throw new InvalidOperationException("STALE_PROJECT: current project changed");
    }
    internal static void Guard(JsonElement r)
    {
        GuardProject(r);
        if (Optional(r, "expectedFingerprint") is string expected) {
            string? current;
            try { current = JsonSerializer.SerializeToElement(Context(r)).GetProperty("fingerprint").GetString(); }
            catch (Exception ex) { throw new InvalidOperationException("STALE_CONTEXT: target cannot be read before execution: " + ex.Message); }
            if (current != expected) throw new InvalidOperationException("STALE_CONTEXT: map, target rows, selection, display, layout or edits changed; prepare again");
        }
    }
    private static object Cim(JsonElement r, string action)
    {
        if (Optional(r, "layoutUri") is string layoutUri) {
            var item = Project.Current.GetItems<ArcGIS.Desktop.Layouts.LayoutProjectItem>().SingleOrDefault(i => i.Path == layoutUri) ?? throw new ArgumentException("Layout URI not found");
            var layout = item.GetLayout(); var original = layout.GetDefinition().ToJson();
            if (action == "get_cim") return new { layoutUri, cimJson = original, digest = Hash(original) };
            Confirm(r);
            layout.SetDefinition(CIMObject.FromJson(S(r, "cimJson")) as CIMLayout ?? throw new ArgumentException("Expected a CIM layout definition"));
            return new { layoutUri, beforeDigest = Hash(original), beforeCimJson = original, afterDigest = Hash(layout.GetDefinition().ToJson()), saved = false };
        }
        var layer = Layer(r); var before = layer.GetDefinition().ToJson();
        if (action == "get_cim") return new { layerUri = layer.URI, cimJson = before, digest = Hash(before) };
        Confirm(r);
        var value = CIMObject.FromJson(S(r, "cimJson")) as CIMBaseLayer ?? throw new ArgumentException("Expected a CIM layer definition");
        layer.SetDefinition(value);
        return new { layerUri = layer.URI, beforeDigest = Hash(before), beforeCimJson = before, afterDigest = Hash(layer.GetDefinition().ToJson()), saved = false };
    }
    private static async Task<object> RunGenericGp(JsonElement r)
    {
        if (S(r, "toolName").Equals("management.Project", StringComparison.OrdinalIgnoreCase) || S(r, "toolName").Equals("Project_management", StringComparison.OrdinalIgnoreCase)) throw new InvalidOperationException("USE_CHECKED_REPROJECT: freeze intended selection/query scope, then use worker.reproject with explicit coordinate and transformation metadata");
        Confirm(r); var key = S(r, "operationKey"); using var cancel = new CancellationTokenSource();
        if (!Cancellations.TryAdd(key, cancel)) throw new InvalidOperationException("Operation is already running");
        try {
            var prepared = await QueuedTask.Run(() => {
                Guard(r);
                object? ConvertParameter(JsonElement e) {
                    if (e.ValueKind == JsonValueKind.Object && e.TryGetProperty("layerUri", out var uri)) {
                        var layer = View().Map.GetLayersAsFlattenedList().SingleOrDefault(l => l.URI == uri.GetString()) ?? throw new ArgumentException("GP layer URI not found");
                        if (layer is FeatureLayer fl) {
                            using var fc = fl.GetFeatureClass(); using var fd = fc.GetDefinition();
                            if (fd.GetSpatialReference() is not { } sr || sr.Name is "Unknown" or "未知") throw new InvalidOperationException("UNKNOWN_CRS: identify the real CRS first");
                            if (B(r, "requireSelection") && fl.SelectionCount == 0) throw new InvalidOperationException("EMPTY_SELECTION: full-layer fallback is forbidden");
                        }
                        return layer;
                    }
                    return e.ValueKind switch { JsonValueKind.Null => null, JsonValueKind.String => e.GetString(), JsonValueKind.Number => e.GetDouble(), JsonValueKind.True => true, JsonValueKind.False => false,
                        JsonValueKind.Array => string.Join(";", e.EnumerateArray().Select(x => x.ToString())), _ => throw new ArgumentException("Unsupported GP parameter") };
                }
                return Geoprocessing.MakeValueArray(r.GetProperty("parameters").EnumerateArray().Select(ConvertParameter).ToArray());
            });
            var env = new List<KeyValuePair<string, string>> { new("overwriteoutput", "False") };
            if (r.TryGetProperty("environment", out var settings)) foreach (var e in settings.EnumerateObject()) {
                if (e.Name.Equals("overwriteoutput", StringComparison.OrdinalIgnoreCase)) throw new ArgumentException("Overwrite is disabled; stage a new output");
                env.Add(new(e.Name, e.Value.ToString()));
            }
            var result = await Geoprocessing.ExecuteToolAsync(S(r, "toolName"), prepared, env, cancel.Token, null, GPExecuteToolFlags.GPThread | GPExecuteToolFlags.AddToHistory | GPExecuteToolFlags.RefreshProjectItems);
            return new { executionStatus = result.IsCanceled ? "cancelled" : result.IsFailed ? "failed" : "succeeded", errorCode = result.ErrorCode, returnValue = result.ReturnValue,
                messages = result.Messages.Select(m => new { type = m.Type.ToString(), text = m.Text }).ToArray(), warningCount = result.Messages.Count(m => m.Type.ToString().Contains("Warning")), verificationStatus = "unverified", persistenceStatus = "inspect outputs" };
        } finally { Cancellations.TryRemove(key, out _); }
    }
}
