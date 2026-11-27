using System.Diagnostics;
using System.Globalization;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using ArcGIS.Core.CIM;
using ArcGIS.Core.Data;
using ArcGIS.Core.Geometry;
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
    internal sealed record ContextObservation(string Fingerprint, object State, DateTimeOffset ObservedAtUtc,
        long ProjectGen, IReadOnlyDictionary<string, string> Revisions, string Freshness, bool Stale);
    internal static bool IncludeCimDigests(JsonElement r) => !r.TryGetProperty("includeCimDigests", out var enabled) || enabled.GetBoolean();

    private static ContextObservation Context(JsonElement r)
    {
        var world = WorldStateTracker.Snapshot;
        var includeCim = IncludeCimDigests(r);
        var purpose = Optional(r, "contextPurpose");
        var view = MapView.Active;
        var map = view?.Map;
        var layers = map?.GetLayersAsFlattenedList().ToList() ?? new List<Layer>();
        var selectedLayers = view?.GetSelectedLayers().Select(layer => layer.URI).ToHashSet(StringComparer.Ordinal);
        var targetUris = new HashSet<string>();
        if (purpose != "layout_add_table_frame" && Optional(r, "layerUri") is string layerUri) targetUris.Add(layerUri);
        foreach (var key in new[] { "inputLayerUris", "targetLayerUris" })
            if (r.TryGetProperty(key, out var uris)) foreach (var uri in uris.EnumerateArray()) targetUris.Add(uri.GetString()!);
        var ids = Optional(r, "contextPurpose") == "edit_feature_batch" && r.TryGetProperty("updates", out var edits)
            ? edits.EnumerateArray().Select(e => long.Parse(S(e, "objectId"))).Distinct().ToArray() : Ids(r);
        var targetData = new List<object>();
        var targetTables = r.TryGetProperty("targetTableUris", out var tableUris) ? tableUris.EnumerateArray().Select(t => t.GetString()).ToHashSet() : new HashSet<string?>();
        var standaloneTables = new List<object>();
        foreach (var item in map?.GetStandaloneTablesAsFlattenedList() ?? []) {
            using var table = item.GetTable(); using var def = table.GetDefinition();
            var columns = def.GetFields().Where(f => f.FieldType is not (FieldType.Geometry or FieldType.Blob or FieldType.Raster)).Select(f => f.Name).ToArray();
            var rows = new List<object>();
            if (targetTables.Contains(item.URI) && B(r, "snapshotAllRows")) {
                using var cursor = item.Search(new QueryFilter { SubFields = string.Join(",", columns) });
                while (cursor.MoveNext()) {
                    using var row = cursor.Current;
                    rows.Add(columns.ToDictionary(c => c, c => Value(row[c])));
                    if (rows.Count > 1000) throw new InvalidOperationException("Freeze large table inputs to a task-owned snapshot; at most 1000 exact rows");
                }
            }
            standaloneTables.Add(new { uri = item.URI, name = item.Name, count = table.GetCount(), fields = columns, trackedRows = rows.Count, rowDigest = rows.Count > 0 ? Hash(JsonSerializer.Serialize(rows)) : null });
        }
        var editingRelevant = purpose == null || purpose is "update_attributes" or "create_feature" or "edit_feature_batch" or "edit_geometry" or "save_edits" or "set_editing_enabled";
        var pendingRelevant = purpose == null || purpose is "save_edits" or "save_project";
        var cameraRelevant = purpose == null || purpose is "set_camera" or "zoom_to" or "export_map";
        foreach (var uri in targetUris.Order()) {
            var target = layers.SingleOrDefault(l => l.URI == uri) ?? throw new ArgumentException("Target layer not found in active map");
            if (purpose == "patch_cim" || target is not FeatureLayer fl) {
                if(ids.Length>0||B(r,"snapshotAllRows"))throw new ArgumentException("INVALID_REQUEST: row snapshots require a feature layer");
                targetData.Add(new { uri, source = SourceInfo(target),
                    definitionDigest = includeCim ? Hash(target.GetDefinition().ToJson()) : WorldStateTracker.LayerDigest(target, world),
                    rowCoverage = purpose == "patch_cim" ? "layer identity and definition; no row snapshot" : "non-feature layer identity and definition; no row snapshot" });
                continue;
            }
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
            projectObjects = ProjectObjectTools.Actions.Contains(purpose??"") ? ProjectObjectTools.Snapshot() : null,
            projectPath = Project.Current.Path, hasEdits = pendingRelevant ? (bool?)Project.Current.HasEdits : null, editingEnabled = editingRelevant ? (bool?)Project.Current.IsEditingEnabled : null,
            map = map == null ? null : new { uri = map.URI, name = map.Name, type = map.MapType.ToString(), wkid = map.SpatialReference?.Wkid },
            camera = cameraRelevant && MapView.Active?.Camera is { } camera ? CameraInfo(camera) : null,
            layers = layers.Select(l => new { identity = LayerInfo(l, selectedLayers), source = includeCim || targetUris.Contains(l.URI) ? SourceInfo(l) : null,
                definitionDigest = includeCim ? Hash(l.GetDefinition().ToJson()) : targetUris.Contains(l.URI) ? WorldStateTracker.LayerDigest(l, world) : null,
                selectionCount = l is FeatureLayer fl ? fl.SelectionCount : 0 }).ToArray(),
            layouts = Project.Current.GetItems<ArcGIS.Desktop.Layouts.LayoutProjectItem>().Select(i => new { name = i.Name, uri = i.Path,
                digest = includeCim ? Hash(i.GetLayout().GetDefinition().ToJson()) : null }).ToArray(), targets = targetData, tables = standaloneTables,
            targetMaps = includeCim && Optional(r,"mapUri") is string targetMap ? Project.Current.GetItems<MapProjectItem>().Select(i=>i.GetMap()).Where(m=>m.URI==targetMap).Select(m=>new{uri=m.URI,digest=Hash(m.GetDefinition().ToJson())}).ToArray() : []
        };
        return new ContextObservation(Hash(JsonSerializer.Serialize(state)), state, DateTimeOffset.UtcNow, world.ProjectGen,
            world.Revisions, world.Stale ? "stale" : "current", world.Stale);
    }

    private static ContextObservation InspectContext(JsonElement r)
    {
        GuardProject(r);
        var world = WorldStateTracker.Snapshot;
        WorldStateTracker.CheckEtags(r, world);
        var context = Context(r);
        VerifyFingerprint(r, context.Fingerprint);
        WorldStateTracker.Remember(r, world, context);
        return context;
    }

    private static void VerifyFingerprint(JsonElement r, string actual)
    {
        if (Optional(r, "expectedFingerprint") is string expected && expected != actual)
            throw new InvalidOperationException("STALE_CONTEXT: map, target rows, selection, display, layout or edits changed; prepare again");
    }

    private static void GuardIdentity(JsonElement r, string? projectPath)
    {
        if (Optional(r, "requestDeadlineUtc") is string deadline && DateTimeOffset.UtcNow > DateTimeOffset.Parse(deadline)) throw new InvalidOperationException("EXPIRED_REQUEST: queued request cannot execute after its deadline");
        if (Optional(r, "expectedInstance") is string instance && instance != InstanceHandle) throw new InvalidOperationException("STALE_INSTANCE: Pro was restarted");
        if (Optional(r, "expectedProject") is string project && !string.Equals(project, projectPath, StringComparison.OrdinalIgnoreCase) &&
            (string.IsNullOrEmpty(projectPath) || string.IsNullOrEmpty(project) || !System.IO.Path.GetFullPath(project).Equals(System.IO.Path.GetFullPath(projectPath), StringComparison.OrdinalIgnoreCase)))
            throw new InvalidOperationException("STALE_PROJECT: current project changed");
    }

    internal static void GuardObservedProject(JsonElement r, WorldSnapshot? world = null) => GuardIdentity(r, (world ?? WorldStateTracker.Snapshot).ProjectPath);

    internal static void GuardProject(JsonElement r)
    {
        GuardHandshake(r);
        GuardIdentity(r, Project.Current?.Path);
        if (Optional(r, "action") is string action && ConnectorModule.Lane(action) is 'E' or 'G')
            AgentCompanionState.ThrowIfPaused();
    }

    internal static void Guard(JsonElement r)
    {
        GuardProject(r);
        WorldStateTracker.CheckEtags(r);
        if (Optional(r, "expectedFingerprint") is not null) {
            string current;
            try { current = Context(r).Fingerprint; }
            catch (Exception ex) { throw new InvalidOperationException("STALE_CONTEXT: target cannot be read before execution: " + ex.Message); }
            VerifyFingerprint(r, current);
        }
        if (Optional(r, "action") is string action && ConnectorModule.Lane(action) is 'E' or 'G')
            AgentCompanionState.ThrowIfPaused();
    }
    private static object Cim(JsonElement r, string action)
    {
        if(Optional(r,"mapUri") is string mapUri) {
            var map=Project.Current.GetItems<MapProjectItem>().Select(i=>i.GetMap()).SingleOrDefault(m=>m.URI==mapUri)
                ??throw new ArgumentException("INVALID_REQUEST: Map URI not found");
            var original=map.GetDefinition().ToJson();
            if(action=="get_cim")return new {mapUri,cimJson=original,digest=Hash(original)};
            Confirm(r);
            map.SetDefinition(CIMObject.FromJson(S(r,"cimJson")) as CIMMap??throw new ArgumentException("INVALID_REQUEST: Expected a CIM map definition"));
            return new {mapUri,beforeDigest=Hash(original),beforeCimJson=original,afterDigest=Hash(map.GetDefinition().ToJson()),saved=false};
        }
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
    internal static Task<object> RunGpAsync(JsonElement request, string action, SemaphoreSlim writers, CancellationToken stop) =>
        action == "run_gp_generic" ? RunGenericGp(request, writers, stop) : RunGeoprocessing(request, writers, stop);

    private static async Task<T> PrepareGp<T>(JsonElement request, SemaphoreSlim writers, CancellationToken stop, Func<T> prepare)
    {
        await writers.WaitAsync(stop);
        try {
            AgentCompanionState.ThrowIfPaused();
            return await QueuedTask.Run(() => {
                if (Project.Current == null) throw new InvalidOperationException("PROJECT_NOT_READY: wait for the project to finish loading");
                Guard(request);
                return prepare();
            });
        } finally { writers.Release(); }
    }

    private static async Task<object> RunGenericGp(JsonElement r, SemaphoreSlim writers, CancellationToken stop)
    {
        if (S(r, "toolName").Equals("management.Project", StringComparison.OrdinalIgnoreCase) || S(r, "toolName").Equals("Project_management", StringComparison.OrdinalIgnoreCase)) throw new InvalidOperationException("USE_CHECKED_REPROJECT: freeze intended selection/query scope, then use worker.reproject with explicit coordinate and transformation metadata");
        Confirm(r); var key = S(r, "operationKey"); var toolName = S(r, "toolName");
        using var cancel = CancellationTokenSource.CreateLinkedTokenSource(stop);
        if (!Cancellations.TryAdd(key, cancel)) throw new InvalidOperationException("Operation is already running");
        PruneOldGpOperations();
        var opState = new GpOperationState { OperationKey = key, ToolName = toolName, StartedUtc = DateTimeOffset.UtcNow.ToString("O"), IsRunning = true, ExecutionStatus = "running" };
        using var activity = AgentCompanionState.Track(r, "G", key, toolName);
        GpOperations[key] = opState;
        opState.AddEvent("Started", "initialized", $"Started tool {opState.ToolName}");
        try {
            var (prepared, historyBefore) = await PrepareGp(r, writers, cancel.Token, () => {
                object? ConvertParameter(JsonElement e) {
                    if (e.ValueKind == JsonValueKind.Object) {
                        if (e.TryGetProperty("layerUri", out var uri)) {
                            var layer = View().Map.GetLayersAsFlattenedList().SingleOrDefault(l => l.URI == uri.GetString()) ?? throw new ArgumentException("GP layer URI not found");
                            if (layer is FeatureLayer fl) {
                                using var fc = fl.GetFeatureClass(); using var fd = fc.GetDefinition();
                                if (fd.GetSpatialReference() is not { } sr || sr.Name is "Unknown" or "未知") throw new InvalidOperationException("UNKNOWN_CRS: identify the real CRS first");
                                if (B(r, "requireSelection") && fl.SelectionCount == 0) throw new InvalidOperationException("EMPTY_SELECTION: full-layer fallback is forbidden");
                            }
                            if (layer is ParcelLayer or UtilityNetworkLayer) {
                                if (B(r,"requireSelection")) throw new InvalidOperationException("EMPTY_SELECTION: dataset-layer path conversion cannot preserve a feature selection; bind explicit selected feature layers instead");
                                var source=layer.GetPath()??throw new ArgumentException("INVALID_REQUEST: native dataset layer has no source path");
                                return source.IsFile ? source.LocalPath : source.AbsoluteUri;
                            }
                            return layer;
                        }
                        if (e.TryGetProperty("tableUri", out var tUri)) {
                            return View().Map.GetStandaloneTablesAsFlattenedList().SingleOrDefault(t => t.URI == tUri.GetString()) ?? throw new ArgumentException("GP table URI not found in active map");
                        }
                        if (e.TryGetProperty("geometryJson", out var gJson)) {
                            var jsonStr = gJson.GetString();
                            if (string.IsNullOrWhiteSpace(jsonStr)) throw new ArgumentException("geometryJson cannot be empty");
                            var geom = GeometryEngine.Instance.ImportFromJson(JsonImportFlags.JsonImportDefaults, jsonStr);
                            if (geom == null || geom.IsEmpty) throw new ArgumentException("Invalid or empty geometryJson");
                            if (geom.SpatialReference is not { } gSr || gSr.Wkid <= 0 || gSr.Name is "Unknown" or "未知")
                                throw new InvalidOperationException("UNKNOWN_CRS: geometry must have a valid known spatial reference");
                            return geom;
                        }
                        if (e.TryGetProperty("extent", out var extObj)) {
                            var xmin = D(extObj, "xmin"); var ymin = D(extObj, "ymin");
                            var xmax = D(extObj, "xmax"); var ymax = D(extObj, "ymax");
                            if (xmin > xmax || ymin > ymax) throw new ArgumentException("Extent min coordinates must be <= max");
                            var wkid = I(extObj, "wkid");
                            if (wkid <= 0) throw new ArgumentException("Extent wkid must be positive");
                            var sr = SpatialReferenceBuilder.CreateSpatialReference(wkid);
                            if (sr == null || sr.Name is "Unknown" or "未知") throw new InvalidOperationException("UNKNOWN_CRS: invalid extent wkid");
                            return EnvelopeBuilderEx.CreateEnvelope(new Coordinate2D(xmin, ymin), new Coordinate2D(xmax, ymax), sr);
                        }
                        if (e.TryGetProperty("spatialReference", out var srObj)) {
                            var wkid = I(srObj, "wkid");
                            if (wkid <= 0) throw new ArgumentException("spatialReference wkid must be positive");
                            var sr = SpatialReferenceBuilder.CreateSpatialReference(wkid);
                            if (sr == null || sr.Name is "Unknown" or "未知") throw new InvalidOperationException("UNKNOWN_CRS: invalid spatialReference wkid");
                            return sr;
                        }
                        throw new ArgumentException("Unsupported GP parameter object; supported typed objects are layerUri, tableUri, geometryJson, extent, spatialReference");
                    }
                    return e.ValueKind switch { JsonValueKind.Null => null, JsonValueKind.String => e.GetString(), JsonValueKind.Number => e.TryGetInt64(out var n) ? (object)n : e.GetDouble(), JsonValueKind.True => true, JsonValueKind.False => false,
                        JsonValueKind.Array => string.Join(";", e.EnumerateArray().Select(x => x.ToString())), _ => throw new ArgumentException("Unsupported GP parameter") };
                }
                var history = Project.Current.GetItems<Item>().OfType<IGPHistoryItem>().OfType<Item>().Select(h => h.ID).ToHashSet();
                return (Geoprocessing.MakeValueArray(r.GetProperty("parameters").EnumerateArray().Select(ConvertParameter).ToArray()), history);
            });
            var env = new List<KeyValuePair<string, string>> { new("overwriteoutput", "False") };
            if (r.TryGetProperty("environment", out var settings)) foreach (var e in settings.EnumerateObject()) {
                if (e.Name.Equals("overwriteoutput", StringComparison.OrdinalIgnoreCase)) throw new ArgumentException("Overwrite is disabled; stage a new output");
                env.Add(new(e.Name, e.Value.ToString()));
            }
            GPToolExecuteEventHandler callback = (eventName, data) => {
                switch (eventName) {
                    case "OnValidate":
                        opState.AddEvent("OnValidate", "validating", data?.ToString());
                        break;
                    case "OnBeginExecute":
                        opState.AddEvent("OnBeginExecute", "executing", "Tool execution started");
                        break;
                    case "OnProgressPos":
                        double pos = 0;
                        if (data is double d) pos = d;
                        else if (data is int i) pos = i;
                        else if (data is float f) pos = f;
                        else if (data != null && double.TryParse(data.ToString(), NumberStyles.Float, CultureInfo.InvariantCulture, out var parsed)) pos = parsed;
                        opState.AddEvent("OnProgressPos", "executing", progressPos: pos);
                        break;
                    case "OnProgressMessage":
                        opState.AddEvent("OnProgressMessage", "executing", message: data?.ToString());
                        break;
                    case "OnMessage":
                        if (data is IGPMessage msg) opState.AddEvent("OnMessage", "executing", message: msg.Text, messageType: msg.Type.ToString(), errorCode: msg.ErrorCode);
                        else if (data != null) opState.AddEvent("OnMessage", "executing", message: data.ToString());
                        break;
                    case "OnEndExecute":
                        if (data is IGPResult endResult) {
                            var status = endResult.IsCanceled ? "cancelled" : endResult.IsFailed ? "failed" : "succeeded";
                            opState.AddEvent("OnEndExecute", "completed", message: $"Execution finished with status {status}", errorCode: endResult.ErrorCode);
                        } else opState.AddEvent("OnEndExecute", "completed", message: "Execution finished");
                        break;
                    default:
                        opState.AddEvent(eventName, "executing", data?.ToString());
                        break;
                }
            };
            var completions = new System.Collections.Concurrent.ConcurrentQueue<(string Id, IGPResult Result)>();
            var historySubscription = ArcGIS.Desktop.Core.Events.GPExecuteToolEvent.Subscribe(e => {
                if (!e.IsStarting && e.GPResult != null) completions.Enqueue((e.ID, e.GPResult));
            });
            IGPResult result;
            try {
                AgentCompanionState.ThrowIfPaused();
                result = await Geoprocessing.ExecuteToolAsync(toolName, prepared, env, cancel.Token, callback, GPExecuteToolFlags.GPThread | GPExecuteToolFlags.AddToHistory | GPExecuteToolFlags.RefreshProjectItems);
            } finally { ArcGIS.Desktop.Core.Events.GPExecuteToolEvent.Unsubscribe(historySubscription); }
            opState.IsRunning = false;
            opState.CompletedUtc = DateTimeOffset.UtcNow.ToString("O");
            opState.ExecutionStatus = result.IsCanceled ? "cancelled" : result.IsFailed ? "failed" : "succeeded";
            opState.ErrorCode = result.ErrorCode;
            opState.ReturnValue = result.ReturnValue;
            string? executionEventId = null;
            var exact = completions.Where(e => ReferenceEquals(e.Result, result)).ToArray();
            if (exact.Length == 1) executionEventId = exact[0].Id;
            else if (Optional(r, "outputPath") is string expectedOutput && string.Equals(result.ReturnValue, expectedOutput, StringComparison.OrdinalIgnoreCase)) {
                var matching = completions.Where(e => string.Equals(e.Result.ReturnValue, expectedOutput, StringComparison.OrdinalIgnoreCase)).ToArray();
                if (matching.Length == 1) executionEventId = matching[0].Id;
            }
            // Background execution events use IDs such as Background#1:..., while
            // persisted Item.ID is a GUID on Pro 3.7. Never label one as the other.
            string? historyId = null;
            var correlation = "unavailable";
            if (Optional(r, "outputPath") is string output && string.Equals(result.ReturnValue, output, StringComparison.OrdinalIgnoreCase)) {
                for (var attempt = 0; attempt < 10 && historyId == null; attempt++) {
                    historyId = await QueuedTask.Run(() => {
                        var matches = Project.Current.GetItems<Item>().OfType<IGPHistoryItem>()
                            .Where(h => h is Item item && !historyBefore.Contains(item.ID) &&
                                string.Equals(h.GPResult?.ReturnValue, output, StringComparison.OrdinalIgnoreCase))
                            .OfType<Item>().ToArray();
                        return matches.Length == 1 ? matches[0].ID : null;
                    });
                    if (historyId == null) await Task.Delay(100);
                }
                if (historyId != null) correlation = "new_history_item_with_unique_new_output";
            }
            opState.HistoryId = historyId;
            opState.ExecutionEventId = executionEventId;
            activity.Complete(opState.ExecutionStatus);
            ScheduleHistoryRefresh();
            return new {
                operationKey = key,
                executionStatus = opState.ExecutionStatus,
                errorCode = result.ErrorCode,
                returnValue = result.ReturnValue,
                historyId = historyId, executionEventId, historyCorrelation = correlation,
                messages = result.Messages.Select(m => new { type = m.Type.ToString(), text = m.Text }).ToArray(),
                warningCount = result.Messages.Count(m => m.Type.ToString().Contains("Warning")),
                verificationStatus = "unverified",
                persistenceStatus = "inspect outputs"
            };
        } catch (Exception ex) {
            opState.IsRunning = false; opState.CompletedUtc = DateTimeOffset.UtcNow.ToString("O");
            opState.ExecutionStatus = "failed"; opState.AddEvent("Exception", "failed", ex.Message); throw;
        } finally { Cancellations.TryRemove(key, out _); }
    }
}
