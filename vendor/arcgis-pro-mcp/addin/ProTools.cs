using System.Globalization;
using System.IO;
using System.Text.Json;
using System.Windows;
using ArcGIS.Core.CIM;
using ArcGIS.Core.Data;
using ArcGIS.Desktop.Core;
using ArcGIS.Desktop.Core.Geoprocessing;
using ArcGIS.Desktop.Framework;
using ArcGIS.Desktop.Framework.Threading.Tasks;
using ArcGIS.Desktop.Mapping;
using ArcGIS.Desktop.Layouts;

namespace ProConnector;

internal static partial class ProTools
{
    internal const string AgentVersion = "2.0.0";
    internal const string LegacyVersion = "0.4.2";
    internal const string AgentProtocol = "arcgis-pro-agent/v2";
    internal const string LegacyProtocol = "arcgis-pro-agent/v1";
#if ARCGIS_PRO_NET8
    private const string TargetFramework = "net8.0-windows";
#else
    private const string TargetFramework = "net10.0-windows";
#endif
    private static readonly string[] Features = [
        "gp_events", "typed_gp_args", "gp_history", "arcade", "atomic_feature_batch", "map_cim", "native_geometry",
        "layout_authoring", "ui_gp_history_binding", "native_sketch", "project_objects", "presentation_page_comparison",
        "task_file_preflight", "native_operation_status", "four_lane_concurrency", "resource_etag_events",
        "world_snapshot_cache", "predicate_spatial_query", "keyset_pagination", "batch_cursor_edit",
        "chained_edit_operation", "patch_cim_rfc6902", "diagnose_locks", "layout_extended_authoring",
        "export_extended_formats", "companion_dockpane"
    ];
    internal static readonly System.Collections.Concurrent.ConcurrentDictionary<string, object> UiResults = new();
    internal static void GuardHandshake(JsonElement r)
    {
        if (Optional(r, "expectedSoftware") is string software && software != "ArcGISPro")
            throw new InvalidOperationException($"INCOMPATIBLE_HANDSHAKE: expectedSoftware requires {software}; actual ArcGISPro");
        if (Optional(r, "expectedProtocol") is string protocol && protocol is not (AgentProtocol or LegacyProtocol))
            throw new InvalidOperationException($"INCOMPATIBLE_HANDSHAKE: expectedProtocol requires {protocol}; actual {AgentProtocol}");
        if (Optional(r, "expectedAddinVersion") is string version && version is not (AgentVersion or LegacyVersion))
            throw new InvalidOperationException($"INCOMPATIBLE_HANDSHAKE: expectedAddinVersion requires {version}; actual {AgentVersion}");
    }
    internal static string RequestProtocol(JsonElement r) => Optional(r, "expectedProtocol") ??
        (Optional(r, "expectedAddinVersion") == LegacyVersion ? LegacyProtocol : AgentProtocol);
    internal static readonly string[] Actions = [
        "ping", "open_project", "get_map", "get_fields", "get_selection", "set_visibility", "rename_layer",
        "query_features", "get_layer_source", "select_features", "clear_selection", "zoom_to",
        "get_renderer", "set_simple_renderer", "set_graduated_renderer", "restore_renderer", "set_transparency",
        "add_layer", "remove_layer", "create_group", "move_layer", "list_maps", "activate_map", "select_layers",
        "get_raster_info", "get_camera", "set_camera", "set_layer_elevation", "set_vertical_exaggeration",
        "list_layouts", "export_map", "export_layout", "list_geoprocessing_tools", "run_geoprocessing",
        "update_attributes", "create_feature", "get_project_state", "save_edits", "save_project",
        "inspect_context", "run_gp_generic", "set_editing_enabled", "invoke_command", "get_cim", "set_cim", "save_project_as", "open_gp_tool", "get_ui_result",
        "get_operation_events", "get_gp_history", "cancel_operation", "get_world_snapshot", "dockpane_status", "dockpane_control",
        "diagnose_locks", "patch_cim", "evaluate_arcade", "edit_feature_batch", "add_table", "list_tables",
        "edit_geometry", "query_geometry", "get_snapping", "set_snapping", "get_sketch", "set_sketch", "begin_sketch", .. LayoutAuthoringTools.Actions, .. ProjectObjectTools.Actions, .. KnowledgeTools.Actions, .. ExplorationTools.Actions, .. AnimationTools.Actions, .. VoxelTools.Actions, .. ParcelTools.Actions
    ];

    internal static object ExecuteControl(JsonElement r, string action)
    {
        if (action == "ping") {
            var protocol = RequestProtocol(r);
            return new { connected = true, software = "ArcGISPro", protocol, instanceHandle = InstanceHandle,
                processId = Environment.ProcessId, version = protocol == LegacyProtocol ? LegacyVersion : AgentVersion, connectorBuild = AgentVersion,
                legacyProtocol = LegacyProtocol, legacyVersion = LegacyVersion, targetFramework = TargetFramework, features = Features,
                sdkVersion = typeof(Map).Assembly.GetName().Version?.ToString(), actions = Actions,
                activeOperationKeys = AgentCompanionState.Snapshot.ActiveOperations.Values.Where(operation => operation.Lane == "G")
                    .Select(operation => operation.OperationKey).ToArray() };
        }
        GuardObservedProject(r);
        return action switch {
            "cancel_operation" => new { cancelRequested = RequestCancellation(S(r, "operationKey")), cancelled = false },
            "get_operation_events" => GetOperationEvents(r),
            "get_gp_history" => GetGpHistory(r),
            "get_ui_result" => UiToolResult(r),
            "get_world_snapshot" => WorldStateTracker.Describe(r),
            "dockpane_status" => AgentCompanionState.Status(),
            "dockpane_control" => AgentCompanionState.Control(r),
            _ => throw new ArgumentException("Unknown control action")
        };
    }

    internal static bool RequestCancellation(string key)
    {
        if (!Cancellations.TryGetValue(key, out var source)) return false;
        try {
            _ = source.CancelAsync().ContinueWith(task => System.Diagnostics.Trace.WriteLine(task.Exception),
                TaskContinuationOptions.OnlyOnFaulted | TaskContinuationOptions.ExecuteSynchronously);
            return true;
        } catch (ObjectDisposedException) { return false; }
    }

    internal static async Task<object> ExecuteAsync(JsonElement r)
    {
        var action = S(r, "action");
        if (!Actions.Contains(action)) throw new ArgumentException("Unknown action");
        if (action == "inspect_context" && Optional(r,"contextPurpose")=="open_project")
            return await UI(()=>Task.FromResult(StartupContext()));
        if (action == "inspect_context" && Optional(r, "mode") == "cached" && WorldStateTracker.Cached(r) is { } cached) {
            VerifyFingerprint(r, cached.Fingerprint);
            return cached;
        }
        if (action == "open_project") return await OpenProjectAsync(r);
        if (Project.Current == null) throw new InvalidOperationException("PROJECT_NOT_READY: wait for the project to finish loading");
        if (VoxelTools.Actions.Contains(action)) return await VoxelTools.DispatchAsync(action,r);
        if (ParcelTools.Actions.Contains(action)) {
            if(action=="parcel_read")return await ParcelTools.DispatchAsync(action,r);
            var key=S(r,"operationKey");UiResults[key]=new {state="running",executionStatus="running",action};
            try {var result=await ParcelTools.DispatchAsync(action,r);UiResults[key]=new {state="completed",executionStatus="succeeded",action,result};return result;}
            catch(Exception ex){UiResults[key]=new {state="failed",executionStatus="failed",action,error=ex.Message};throw;}
        }
        if (AnimationTools.Actions.Contains(action)) {
            if(action=="animation_read")return await AnimationTools.DispatchAsync(action,r);
            var key=S(r,"operationKey");UiResults[key]=new {state="running",executionStatus="running",action};
            try {var result=await AnimationTools.DispatchAsync(action,r);UiResults[key]=new {state="completed",executionStatus="succeeded",action,result};return result;}
            catch(Exception ex){UiResults[key]=new {state="failed",executionStatus="failed",action,error=ex.Message};throw;}
        }
        if (ExplorationTools.Actions.Contains(action)) {
            if(action is "exploration_list" or "surface_line_of_sight")return await ExplorationTools.DispatchAsync(action,r);
            var key=S(r,"operationKey");UiResults[key]=new {state="running",executionStatus="running",action};
            try {var result=await ExplorationTools.DispatchAsync(action,r);UiResults[key]=new {state="completed",executionStatus="succeeded",action,result};return result;}
            catch(Exception ex){UiResults[key]=new {state="failed",executionStatus="failed",action,error=ex.Message};throw;}
        }
        if (KnowledgeTools.Actions.Contains(action)) {
            if(action is "knowledge_read" or "knowledge_query")return await KnowledgeTools.DispatchAsync(action,r);
            var key=S(r,"operationKey");UiResults[key]=new {state="running",executionStatus="running",action};
            try {var result=await KnowledgeTools.DispatchAsync(action,r);UiResults[key]=new {state="completed",executionStatus="succeeded",action,result};return result;}
            catch(Exception ex){UiResults[key]=new {state="failed",executionStatus="failed",action,error=ex.Message};throw;}
        }
        if (ProjectObjectTools.Actions.Contains(action)) {
            if(action is not ("task_import" or "task_export" or "presentation_export")) return await ProjectObjectTools.DispatchAsync(action,r);
            var key=S(r,"operationKey");
            UiResults[key]=new {state="running",executionStatus="running",action};
            try {
                var result=await ProjectObjectTools.DispatchAsync(action,r);
                UiResults[key]=new {state="completed",executionStatus="succeeded",action,result};
                return result;
            } catch(Exception ex) {
                UiResults[key]=new {state="failed",executionStatus="failed",action,error=ex.Message};throw;
            }
        }
        if (LayoutAuthoringTools.Actions.Contains(action)) return await LayoutAuthoringTools.DispatchAsync(action,r);
        if (action == "diagnose_locks") return await DiagnoseLocks(r);
        if (action == "evaluate_arcade") return await QueuedTask.Run(() => EvaluateArcade(r));
        if (action == "edit_feature_batch") return await QueuedTask.Run(() => EditFeatureBatch(r));
        if (action == "edit_geometry") return await QueuedTask.Run(() => EditGeometry(r));
        if (action == "query_geometry") return await QueuedTask.Run(()=>QueryGeometry(r));
        if (action is "get_sketch" or "set_sketch") return await SketchAsync(r,action=="set_sketch");
        if (action == "begin_sketch") return await BeginSketchAsync(r);
        if (action is "get_snapping" or "set_snapping") {
            await QueuedTask.Run(()=>{if(action=="set_snapping")Guard(r);else GuardProject(r);});
            return await UI(()=>{GuardProject(r);return Task.FromResult(action=="set_snapping"?SetSnapping(r):SnappingState());});
        }
        if (action == "list_tables") return await QueuedTask.Run(() => {
            GuardProject(r);
            return (object)new { tables = View().Map.GetStandaloneTablesAsFlattenedList().Select(t => new { name = t.Name, uri = t.URI }).ToArray() };
        });
        if (action == "add_table") return await QueuedTask.Run(() => {
            Guard(r); Confirm(r);
            var source = new Uri(S(r, "path"));
            if (!source.IsFile) throw new ArgumentException("Use an explicit staged local table path");
            var table = StandaloneTableFactory.Instance.CreateStandaloneTable(source, View().Map);
            return (object)new { name = table.Name, uri = table.URI, saved = false };
        });
        if (action == "open_gp_tool") {
            var values = await QueuedTask.Run(() => {
                Guard(r);
                BindUiTool(r);
                return Geoprocessing.MakeValueArray(r.GetProperty("parameters").EnumerateArray().Select(e => e.ValueKind == JsonValueKind.Object && e.TryGetProperty("layerUri", out var uri)
                    ? (object)(View().Map.GetLayersAsFlattenedList().Single(l => l.URI == uri.GetString())) : e.ValueKind == JsonValueKind.Null ? null : (object)e.ToString()).ToArray());
            });
            return await UI(() => {
                GuardProject(r);
                var key = S(r, "operationKey");
                UiResults[key] = new { state = "opened", executionStatus = "not_started" };
                Geoprocessing.OpenToolDialog(S(r, "toolName"), values, null, true, (eventName, data) => {
                    if (eventName == "OnEndExecute" && data is IGPResult result) UiResults[key] = new { state = "completed", executionStatus = result.IsCanceled ? "cancelled" : result.IsFailed ? "failed" : "succeeded", returnValue = result.ReturnValue,
                        messages = result.Messages.Select(m => new { type = m.Type.ToString(), text = m.Text }).ToArray(), warningCount = result.Messages.Count(m => m.Type.ToString().Contains("Warning")) };
                    else if (eventName == "OnBeginExecute") UiResults[key] = new { state = "running", executionStatus = "running" };
                });
                return Task.FromResult<object>(new { uiOperationKey = key, state = "opened", resultVerified = false, note = "Run through the actual UI, then read get_ui_result and independently verify the output" });
            });
        }
        if (action == "set_editing_enabled") {
            await QueuedTask.Run(() => Guard(r));
            return await UI(async () => {
                GuardProject(r);
                if (!await Project.Current.SetIsEditingEnabledAsync(B(r, "enabled"))) throw new InvalidOperationException("Changing editing mode failed; pending user edits are preserved");
                return new { editingEnabled = Project.Current.IsEditingEnabled };
            });
        }
        if (action == "select_layers") {
            var targets=await QueuedTask.Run(()=>{
                Guard(r);Confirm(r);
                var view=View();
                var ids=r.GetProperty("targetLayerUris").EnumerateArray().Select(v=>v.GetString()??"").ToArray();
                if(ids.Length<1||ids.Length>64||ids.Distinct(StringComparer.Ordinal).Count()!=ids.Length)
                    throw new ArgumentException("Supply 1..64 unique layer URIs");
                var layers=ids.Select(id=>view.Map.GetLayersAsFlattenedList().SingleOrDefault(l=>l.URI==id)
                    ??throw new ArgumentException("Layer URI not found in the active map")).ToArray();
                return (view,ids,layers);
            });
            return await UI(()=>{
                GuardProject(r);
                if(MapView.Active!=targets.view)throw new InvalidOperationException("STALE_CONTEXT: active view changed");
                var before=targets.view.GetSelectedLayers().Select(l=>l.URI).ToArray();
                targets.view.SelectLayers(targets.layers);
                var selected=targets.view.GetSelectedLayers().Select(l=>l.URI).ToArray();
                if(!selected.ToHashSet(StringComparer.Ordinal).SetEquals(targets.ids))
                    throw new InvalidOperationException("SELECTION_NOT_APPLIED: inspect actual Contents selection before invoking a command");
                return Task.FromResult<object>(new {before,selected,featureSelectionChanged=false,saved=false});
            });
        }
        if (action == "invoke_command") {
            await QueuedTask.Run(() => Guard(r));
            return await UI(() => {
                GuardProject(r);
                var command = FrameworkApplication.GetPlugInWrapper(S(r, "commandId")) as System.Windows.Input.ICommand;
                if (command == null || !command.CanExecute(null)) throw new InvalidOperationException("Native command is unavailable in the current context");
                command.Execute(null);
                return Task.FromResult<object>(new { invoked = true, resultVerified = false, note = "Command invocation is not task completion; inspect its actual result" });
            });
        }
        if (action == "activate_map") {
            await QueuedTask.Run(() => Guard(r));
            var map = await QueuedTask.Run(() => Project.Current.GetItems<MapProjectItem>().Select(i => i.GetMap()).SingleOrDefault(m => m.URI == S(r, "mapUri"))
                ?? throw new ArgumentException("Map URI not found"));
            var activated = await UI(async () => {
                var existing = FrameworkApplication.Panes.OfType<ArcGIS.Desktop.Framework.Contracts.Pane>().FirstOrDefault(p => p is IMapPane mp && mp.MapView?.Map?.URI == map.URI);
                if (existing != null) existing.Activate();
                else await FrameworkApplication.Panes.CreateMapPaneAsync(map);
                return new { mapUri = map.URI, name = map.Name };
            });
            for (var attempt = 0; attempt < 200; attempt++) {
                if (await QueuedTask.Run(() => MapView.Active?.Map?.URI == map.URI)) return activated;
                await Task.Delay(100);
            }
            throw new InvalidOperationException("Map pane was activated but is not ready yet; wait and call get_map before the next map operation.");
        }
        if (action == "save_edits") {
            Confirm(r, "confirmAllPendingEdits");
            await QueuedTask.Run(() => Guard(r));
            return await UI(async () => {
                GuardProject(r);
                if (!await Project.Current.SaveEditsAsync()) throw new InvalidOperationException("Saving edits failed");
                return new { saved = true, scope = "all pending data edits", hasEdits = Project.Current.HasEdits };
            });
        }
        if (action == "save_project") {
            Confirm(r, "confirmEntireProject");
            await QueuedTask.Run(() => Guard(r));
            return await UI(async () => {
                GuardProject(r);
                if (string.IsNullOrWhiteSpace(Project.Current.Path) || !File.Exists(Project.Current.Path)) throw new InvalidOperationException("Save the new project to an APRX in Pro first; this tool only saves an existing project.");
                if (Project.Current.ReadOnly || (File.GetAttributes(Project.Current.Path) & FileAttributes.ReadOnly) != 0) throw new InvalidOperationException("SAVE_PROJECT_FAILED: read-only project; in-memory changes retained, original APRX not saved; use save_project_as with a new path");
                try {
                    if (!await Project.Current.SaveAsync()) throw new InvalidOperationException("SaveAsync returned false");
                } catch (Exception ex) { throw new InvalidOperationException("SAVE_PROJECT_FAILED: in-memory changes retained; data edits are separate; retry only saving after correcting the file condition. " + ex.Message); }
                return new { saved = true, path = Project.Current.Path, dataEditsSaved = false };
            });
        }
        if (action == "save_project_as") {
            Confirm(r, "confirmEntireProject");
            await QueuedTask.Run(() => Guard(r));
            var target = NewOutput(S(r, "outputPath"), ".aprx");
            return await UI(async () => {
                GuardProject(r);
                var beforePath = Project.Current.Path;
                try { if (!await Project.Current.SaveAsAsync(target, false)) throw new InvalidOperationException("SaveAsAsync returned false"); }
                catch (Exception ex) { throw new InvalidOperationException("SAVE_PROJECT_FAILED: save-as failed; inspect current project path and preserve the existing in-memory changes. " + ex.Message); }
                return new { saved = true, beforePath, path = Project.Current.Path, outputPath = target, dataEditsSaved = false, note = "Only APRX copied; source data are still referenced, not duplicated" };
            });
        }
        return await QueuedTask.Run(() => Dispatch(r, action));
    }

    internal static async Task<object> UI(Func<Task<object>> action) => await Application.Current.Dispatcher.InvokeAsync(action).Task.Unwrap();
    internal static MapView View() => MapView.Active ?? throw new InvalidOperationException("Open and activate a map or scene first.");
    internal static Layer Layer(JsonElement r) => View().Map.GetLayersAsFlattenedList().SingleOrDefault(l => l.URI == S(r, "layerUri"))
        ?? throw new ArgumentException("Layer URI not found in active map; call get_map again.");
    internal static FeatureLayer Feature(JsonElement r) => Layer(r) as FeatureLayer ?? throw new ArgumentException("Requires a feature layer.");
    internal static string S(JsonElement r, string key) => r.GetProperty(key).GetString() is { Length: > 0 } s ? s : throw new ArgumentException($"{key} cannot be empty");
    internal static string? Optional(JsonElement r, string key) => r.TryGetProperty(key, out var p) && p.ValueKind != JsonValueKind.Null ? p.GetString() : null;
    internal static int I(JsonElement r, string key, int fallback = 0) => r.TryGetProperty(key, out var p) ? p.GetInt32() : fallback;
    internal static double D(JsonElement r, string key, double fallback = 0) {
        if (!r.TryGetProperty(key, out var p)) return fallback;
        var value = p.GetDouble();
        return double.IsFinite(value) ? value : throw new ArgumentException($"{key} must be finite");
    }
    internal static bool B(JsonElement r, string key) => r.TryGetProperty(key, out var p) && p.GetBoolean();
    internal static void Confirm(JsonElement r, string key = "confirm") { if (!B(r, key)) throw new ArgumentException($"{key}=true is required"); }
    internal static void Range(double value, double min, double max, string label) { if (!double.IsFinite(value) || value < min || value > max) throw new ArgumentOutOfRangeException(label); }
    internal static object? Value(object? value) => value is null or DBNull ? null : value switch {
        long n => n.ToString(CultureInfo.InvariantCulture), DateTime date => date.ToString("O"),
        byte[] bytes => new { byteCount = bytes.Length },
        double n when !double.IsFinite(n) => n.ToString(CultureInfo.InvariantCulture),
        float n when !float.IsFinite(n) => n.ToString(CultureInfo.InvariantCulture), _ => value
    };
    internal static object? Cell(JsonElement e) => e.ValueKind switch {
        JsonValueKind.Null => null, JsonValueKind.String => e.GetString(), JsonValueKind.True => true,
        JsonValueKind.False => false, JsonValueKind.Number => e.TryGetInt64(out var n) ? (object)n : e.GetDouble(),
        _ => throw new ArgumentException("Attribute values must be scalar")
    };
    internal static long[] Ids(JsonElement r, string key = "objectIds") {
        if (!r.TryGetProperty(key, out var p)) return [];
        return p.EnumerateArray().Select(e => long.Parse(e.GetString()!, CultureInfo.InvariantCulture)).Distinct().ToArray();
    }
    internal static string NewOutput(string path, string? extension = null) {
        if (!Path.IsPathFullyQualified(path) || path.StartsWith("\\\\")) throw new ArgumentException("Output must be an absolute local path.");
        path = Path.GetFullPath(path);
        if (File.Exists(path) || Directory.Exists(path)) throw new IOException("Output already exists; choose a new path.");
        if (extension != null && !Path.GetExtension(path).Equals(extension, StringComparison.OrdinalIgnoreCase)) throw new ArgumentException($"Output extension must be {extension}");
        if (!Directory.Exists(Path.GetDirectoryName(path))) throw new DirectoryNotFoundException("Output parent folder must already exist.");
        return path;
    }
    internal static object LayerInfo(Layer l, IReadOnlySet<string>? selection = null) => new { uri = l.URI, name = l.Name, type = l.GetType().Name, visible = l.IsVisible, transparency = l.Transparency,
        parentUri = l.Parent is GroupLayer group ? group.URI : null, selected = selection?.Contains(l.URI) ?? View().GetSelectedLayers().Any(s => s.URI == l.URI) };

    private static object Dispatch(JsonElement r, string action)
    {
        if (action == "inspect_context") return InspectContext(r);
        Guard(r);
        if (action is "get_cim" or "set_cim") return Cim(r, action);
        if (action == "patch_cim") return PatchCim(r);
        if (action == "list_maps") return new { maps = Project.Current.GetItems<MapProjectItem>().Select(i => { var m = i.GetMap(); return new { name = m.Name, uri = m.URI, type = m.MapType.ToString() }; }).ToArray() };
        if (action == "list_layouts") return new { layouts = Project.Current.GetItems<LayoutProjectItem>().Select(i => new { name = i.Name, uri = i.Path }).ToArray() };
        if (action == "list_geoprocessing_tools") return GpCatalog();
        if (action == "get_project_state") return new { path = Project.Current.Path, hasEdits = Project.Current.HasEdits, editingEnabled = Project.Current.IsEditingEnabled, readOnly = Project.Current.ReadOnly, projectDirty = Project.Current.IsDirty };
        if (action == "get_map") {
            var view = View();
            var map = view.Map;
            var selected = view.GetSelectedLayers().Select(layer => layer.URI).ToHashSet(StringComparer.Ordinal);
            return new { name = map.Name, uri = map.URI, type = map.MapType.ToString(), spatialReference = map.SpatialReference?.Wkid,
                layers = map.GetLayersAsFlattenedList().Select(layer => LayerInfo(layer, selected)).ToArray(),
                elevationSurfaces = map.GetElevationSurfaceLayers().Select(s => new { uri = s.URI, name = s.Name, verticalExaggeration = s.VerticalExaggeration }).ToArray() };
        }
        if (action is "get_camera" or "set_camera" or "zoom_to" or "set_vertical_exaggeration" or "export_map" or "export_layout") return ViewTool(r, action);
        if (action is "add_layer" or "remove_layer" or "create_group" or "move_layer" or "set_visibility" or "rename_layer" or "set_transparency" or "get_renderer" or "set_simple_renderer" or "set_graduated_renderer" or "restore_renderer" or "set_layer_elevation") return LayerTool(r, action);
        return DataTool(r, action);
    }
}
