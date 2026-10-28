using System.IO;
using System.IO.Pipes;
using System.Text;
using System.Text.Json;
using ArcGIS.Desktop.Framework.Contracts;
using ArcGIS.Desktop.Framework.Threading.Tasks;
using ArcGIS.Desktop.Mapping;

namespace ProConnector;

internal class ConnectorModule : Module
{
    private readonly CancellationTokenSource stop = new();
    private readonly SemaphoreSlim writers = new(1, 1);
    protected override bool Initialize()
    {
        _ = Task.Run(Serve);
        return true;
    }
    protected override void Uninitialize() => stop.Cancel();

    private async Task Serve()
    {
        while (!stop.IsCancellationRequested)
        {
            try
            {
                var pipe = new NamedPipeServerStream($"CodexArcGISPro-{Environment.ProcessId}",
                    PipeDirection.InOut, NamedPipeServerStream.MaxAllowedServerInstances, PipeTransmissionMode.Byte,
                    PipeOptions.Asynchronous | PipeOptions.CurrentUserOnly);
                await pipe.WaitForConnectionAsync(stop.Token);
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
                    if (action == "cancel_operation") {
                        var requested = ProTools.Cancellations.TryGetValue(ProTools.S(root, "operationKey"), out var cancellation);
                        if (requested) cancellation!.Cancel();
                        response = new { cancelRequested = requested, cancelled = false };
                    } else if (action is "ping" or "get_operation_events" or "get_gp_history" or "get_ui_result") response = await ProTools.ExecuteAsync(root);
                    else {
                        await writers.WaitAsync(stop.Token);
                        try { response = await ProTools.ExecuteAsync(root); } finally { writers.Release(); }
                    }
                    var result = System.Text.Json.Nodes.JsonNode.Parse(JsonSerializer.Serialize(response))!.AsObject();
                    result["_bridge"] = new System.Text.Json.Nodes.JsonObject { ["protocol"] = "arcgis-pro-agent/v1", ["instanceHandle"] = ProTools.InstanceHandle,
                        ["requestId"] = root.TryGetProperty("requestId", out var id) ? id.GetString() : null };
                    response = result;
                }
                catch (Exception ex) { response = new { error = ex.Message }; }
                await writer.WriteLineAsync(JsonSerializer.Serialize(response));
        } catch (Exception ex) { System.Diagnostics.Trace.WriteLine($"ProConnector: {ex.Message}"); }
    }

}
