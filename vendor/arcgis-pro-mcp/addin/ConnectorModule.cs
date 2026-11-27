using System.IO;
using System.IO.Pipes;
using System.Text;
using System.Text.Json;
using ArcGIS.Desktop.Framework.Contracts;

namespace ProConnector;

internal class ConnectorModule : Module
{
    private readonly CancellationTokenSource stop = new();
    private readonly SemaphoreSlim writers = new(1, 1);
    private static readonly JsonSerializerOptions WireJson = new() { PropertyNamingPolicy = JsonNamingPolicy.CamelCase };
    internal static char Lane(string action) => action switch {
        "ping" or "cancel_operation" or "get_operation_events" or "get_gp_history" or "get_ui_result" or
        "get_world_snapshot" or "dockpane_status" or "dockpane_control" => 'C',
        "inspect_context" or "get_map" or "list_maps" or "list_layouts" or "list_tables" or "list_layout_elements" or
        "get_fields" or "get_selection" or "get_layer_source" or "get_raster_info" or "get_camera" or "get_cim" or
        "get_renderer" or "get_project_state" or "query_features" or "query_geometry" or "diagnose_locks" or
        "get_snapping" or "get_sketch" or "evaluate_arcade" or "list_geoprocessing_tools" or "parcel_read" or
        "animation_read" or "knowledge_read" or "knowledge_query" or "exploration_list" or "surface_line_of_sight" or
        "voxel_read" => 'R',
        "run_gp_generic" or "run_geoprocessing" => 'G',
        _ => 'E'
    };
    protected override bool Initialize()
    {
        WorldStateTracker.Start();
        _ = Task.Run(Serve);
        return true;
    }
    protected override void Uninitialize()
    {
        stop.Cancel();
        WorldStateTracker.Stop();
    }

    private async Task Serve()
    {
        while (!stop.IsCancellationRequested)
        {
            try
            {
                var pipe = new NamedPipeServerStream($"CodexArcGISPro-{Environment.ProcessId}",
                    PipeDirection.InOut, NamedPipeServerStream.MaxAllowedServerInstances, PipeTransmissionMode.Byte,
                    PipeOptions.Asynchronous | PipeOptions.CurrentUserOnly);
                try { await pipe.WaitForConnectionAsync(stop.Token); }
                catch { pipe.Dispose(); throw; }
                _ = Handle(pipe);
            }
            catch (OperationCanceledException) when (stop.IsCancellationRequested) { break; }
            catch (Exception ex) { System.Diagnostics.Trace.WriteLine($"ProConnector: {ex.Message}"); }
        }
    }

    private async Task Handle(NamedPipeServerStream pipe)
    {
        using (pipe) try {
                using var reader = new StreamReader(pipe, new UTF8Encoding(false), false, 4096, true);
                using var writer = new StreamWriter(pipe, new UTF8Encoding(false), 4096, true) { AutoFlush = true };
                using var deadline = CancellationTokenSource.CreateLinkedTokenSource(stop.Token);
                deadline.CancelAfter(TimeSpan.FromSeconds(10));
                // One bounded request per connection; no arbitrary script execution.
                var line = new StringBuilder();
                var character = new char[1];
                while (true)
                {
                    if (await reader.ReadAsync(character.AsMemory(), deadline.Token) == 0) throw new IOException("Incomplete request");
                    if (character[0] == '\n') break;
                    line.Append(character[0]);
                    if (line.Length > 1048576) throw new IOException("Request too large");
                }
                object response;
                try
                {
                    using var request = JsonDocument.Parse(line.ToString());
                    var root = request.RootElement.Clone();
                    var action = ProTools.S(root, "action");
                    ProTools.GuardHandshake(root);
                    var lane = Lane(action);
                    if (lane == 'C') response = ProTools.ExecuteControl(root, action);
                    else if (lane == 'R') response = await ProTools.ExecuteAsync(root);
                    else if (lane == 'G') response = await ProTools.RunGpAsync(root, action, writers, stop.Token);
                    else {
                        await writers.WaitAsync(stop.Token);
                        try {
                            AgentCompanionState.ThrowIfPaused();
                            using var activity = AgentCompanionState.Track(root, "E");
                            response = await ProTools.ExecuteAsync(root);
                            activity.Complete();
                        } finally { writers.Release(); }
                    }
                    var result = JsonSerializer.SerializeToNode(response, WireJson)!.AsObject();
                    result["_bridge"] = new System.Text.Json.Nodes.JsonObject { ["protocol"] = ProTools.RequestProtocol(root), ["instanceHandle"] = ProTools.InstanceHandle,
                        ["requestId"] = root.TryGetProperty("requestId", out var id) ? id.GetString() : null };
                    response = result;
                }
                catch (Exception ex) {
                    var prefix = ex.Message.Split(':', 2)[0];
                    var code = prefix.Length is > 2 and < 64 && prefix.All(ch => ch is >= 'A' and <= 'Z' or '_') ? prefix : null;
                    response = new { error = ex.Message, code };
                }
                await writer.WriteLineAsync(JsonSerializer.Serialize(response));
        } catch (Exception ex) { System.Diagnostics.Trace.WriteLine($"ProConnector: {ex.Message}"); }
    }

}
