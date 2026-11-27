using System.Collections.Concurrent;
using System.IO;
using System.Text.Json;
using ArcGIS.Desktop.Core;
using ArcGIS.Desktop.Core.Geoprocessing;

namespace ProConnector;

internal static partial class ProTools {
    private sealed record UiToolBinding(long ProjectGen,string Project,string Output,DateTimeOffset Opened,HashSet<string> PreviousHistoryIds);
    private static readonly ConcurrentDictionary<string,UiToolBinding> UiToolBindings=new();
    private static void BindUiTool(JsonElement r) {
        if(Optional(r,"expectedOutputPath") is not string output)return;
        if(File.Exists(output)||Directory.Exists(output))throw new ArgumentException("INVALID_REQUEST: UI output already exists");
        var existing=Project.Current.GetItems<Item>().OfType<IGPHistoryItem>().Select(h=>(h as Item)?.ID??"").ToHashSet();
        UiToolBindings[S(r,"operationKey")]=new UiToolBinding(WorldStateTracker.Snapshot.ProjectGen,Project.Current.Path,Path.GetFullPath(output),DateTimeOffset.UtcNow,existing);
    }
    private static object UiToolResult(JsonElement r) {
        var key=S(r,"uiOperationKey");
        var observed=UiResults.TryGetValue(key,out var current)?current:new{state="not_found"};
        if(!UiToolBindings.TryGetValue(key,out var binding))return observed;
        var state=JsonSerializer.SerializeToElement(observed);
        if(state.TryGetProperty("state",out var value)&&value.GetString()=="completed")return observed;
        var world = WorldStateTracker.Snapshot;
        if(world.ProjectGen!=binding.ProjectGen||!string.Equals(world.ProjectPath,binding.Project,StringComparison.OrdinalIgnoreCase))
            return new{state="context_changed",executionStatus="unknown",note="Original UI project is no longer open"};
        var gp = Volatile.Read(ref history);
        if(gp.ProjectGen!=binding.ProjectGen||!string.Equals(gp.ProjectPath,binding.Project,StringComparison.OrdinalIgnoreCase))return observed;
        var candidates=gp.Items.Where(h=>!binding.PreviousHistoryIds.Contains(h.Id??"")&&!h.IsFailed&&!h.IsCanceled&&
            string.Equals(h.ReturnValue,binding.Output,StringComparison.OrdinalIgnoreCase)).ToArray();
        if(candidates.Length!=1)return observed;
        var match=candidates[0];
        var result=new{state="completed",executionStatus="succeeded",source="project_gp_history",historyId=match.Id,
            returnValue=match.ReturnValue,toolPath=match.ToolPath,timestamp=match.Timestamp,openedUtc=binding.Opened.ToString("O"),
            messages=match.Messages,resultVerified=false,note="A new native history result matches the explicitly declared new output. Independently inspect its data."};
        return UiResults.TryUpdate(key,result,observed)?result:UiResults.GetValueOrDefault(key,observed);
    }
}
