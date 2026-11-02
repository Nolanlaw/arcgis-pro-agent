using System.Collections.Concurrent;
using System.Diagnostics;
using System.IO;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;
using ProConnector;

// A private stdio child of the companion. UIA providers run in Pro; the client
// lives outside Pro so a blocked provider cannot hold the SDK write semaphore.
Console.InputEncoding=new UTF8Encoding(false);Console.OutputEncoding=new UTF8Encoding(false);
if(args.Length==1&&args[0]=="--probe") {
    Console.WriteLine(JsonSerializer.Serialize(new{status="ready",version="0.8.0",features=new[]{"ui_capture","ui_window_action"},
        framework=System.Runtime.InteropServices.RuntimeInformation.FrameworkDescription,
        architecture=System.Runtime.InteropServices.RuntimeInformation.ProcessArchitecture.ToString()}));
    return;
}
var output=new SemaphoreSlim(1,1);
var requests=new List<Task>();
while(await Console.In.ReadLineAsync() is string line) {
    if(line.Length>1048576)break;
    requests.RemoveAll(t=>t.IsCompleted);
    if(requests.Count>=32)break;
    requests.Add(Handle(line));
}
await Task.WhenAny(Task.WhenAll(requests),Task.Delay(3000));

async Task Handle(string line) {
    string? id=null;object response;
    try {
        using var document=JsonDocument.Parse(line);var root=document.RootElement;
        id=root.GetProperty("id").GetString();var action=root.GetProperty("action").GetString();
        var request=root.GetProperty("arguments").Clone();
        ProTools.GuardProject(request);
        object result=action switch {
            "ui_snapshot"=>await UiControls.ReadAsync(request),
            "ui_action"=>await UiControls.ActAsync(request),
            "ui_capture"=>await WindowInteractions.CaptureAsync(request),
            "ui_window_action"=>await WindowInteractions.ActAsync(request),
            "get_ui_result"=>ProTools.UiResults.TryGetValue(ProTools.S(request,"uiOperationKey"),out var state)?state:new{state="not_found"},
            _=>throw new ArgumentException("Unsupported UIA helper action")};
        var value=JsonNode.Parse(JsonSerializer.Serialize(result))!.AsObject();
        value["_ui"]=new JsonObject{["instanceHandle"]=ProTools.S(request,"expectedInstance"),["processId"]=ProTools.I(request,"processId"),["source"]="out_of_process_UIA"};
        response=new{id,result=value};
    } catch(Exception ex){response=new{id,error=ex.Message};}
    await output.WaitAsync();
    try{await Console.Out.WriteLineAsync(JsonSerializer.Serialize(response));await Console.Out.FlushAsync();}
    finally{output.Release();}
}

namespace ProConnector {
    internal static class ProTools {
        internal static readonly ConcurrentDictionary<string,object> UiResults=new();
        internal static string S(JsonElement r,string key)=>r.GetProperty(key).GetString()??throw new ArgumentException(key+" is required");
        internal static string? Optional(JsonElement r,string key)=>r.TryGetProperty(key,out var value)&&value.ValueKind!=JsonValueKind.Null?value.GetString():null;
        internal static int I(JsonElement r,string key,int fallback=0)=>r.TryGetProperty(key,out var value)?value.GetInt32():fallback;
        internal static string Hash(string value)=>Convert.ToHexString(SHA256.HashData(Encoding.UTF8.GetBytes(value))).ToLowerInvariant();
        internal static void Confirm(JsonElement r){if(!r.TryGetProperty("confirm",out var value)||value.ValueKind!=JsonValueKind.True)throw new ArgumentException("Explicit confirm is required");}
        internal static void GuardProject(JsonElement r) {
            var pid=I(r,"processId");using var process=Process.GetProcessById(pid);
            if(!process.ProcessName.Equals("ArcGISPro",StringComparison.OrdinalIgnoreCase))throw new InvalidOperationException("UI_PROCESS_MISMATCH");
            var instance=$"{pid}:{process.StartTime.ToUniversalTime().Ticks}";
            if(instance!=S(r,"expectedInstance"))throw new InvalidOperationException("STALE_UI_INSTANCE: Pro restarted");
            if(string.IsNullOrWhiteSpace(Optional(r,"expectedProject")))throw new ArgumentException("SDK-bound expectedProject is required");
            if(Optional(r,"requestDeadlineUtc") is string deadline&&DateTimeOffset.UtcNow>DateTimeOffset.Parse(deadline))throw new InvalidOperationException("EXPIRED_REQUEST");
            if(Optional(r,"expectedExecutable") is string executable&&!Path.GetFullPath(process.MainModule!.FileName).Equals(Path.GetFullPath(executable),StringComparison.OrdinalIgnoreCase))throw new InvalidOperationException("UI_EXECUTABLE_MISMATCH");
        }
    }
}
